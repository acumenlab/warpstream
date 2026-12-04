"""The WarpStream daemon: detect an ad, restart Spotify, restore state, resume."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
from enum import StrEnum

from . import audio
from .config import Config
from .detect import AdDetector, AdEvent, ad_identity
from .loopguard import LoopGuard
from .mpris import MprisWatcher
from .spotify import find_main_pid, launch_spotify, quit_spotify
from .state import (
    Snapshot,
    apply_window_state,
    capture,
    restore_focus,
)
from .wm import BackendManager, WindowManager
from .wm.base import Window

log = logging.getLogger(__name__)

GNOME_RETRY_WAIT_S = 1.5


def _is_wayland_session() -> bool:
    return (
        os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
        or bool(os.environ.get("WAYLAND_DISPLAY"))
    )


class State(StrEnum):
    IDLE = "idle"
    SNAPSHOT = "snapshot"
    QUIT = "quit"
    LAUNCH = "launch"
    RESTORE = "restore"
    RESUME = "resume"
    COOLDOWN = "cooldown"


class Daemon:
    def __init__(
        self,
        config: Config,
        *,
        dry_run: bool = False,
        player_name: str = "org.mpris.MediaPlayer2.spotify",
        wm: WindowManager | None = None,
    ) -> None:
        self.config = config
        self.dry_run = dry_run
        self.player_name = player_name
        self.detector = AdDetector(
            debounce_ms=config.detection.debounce_ms,
            trackid_prefixes=config.detection.ad_trackid_prefixes,
            url_markers=config.detection.ad_url_markers,
            heuristics=config.detection.heuristics,
            min_ad_length_s=config.detection.min_ad_length_s,
            max_ad_length_s=config.detection.max_ad_length_s,
        )
        self.loopguard = LoopGuard(
            max_per_break=config.restart.max_per_break,
            max_per_hour=config.restart.max_per_hour,
            cooldown_s=config.restart.cooldown_s,
        )
        self.watcher = MprisWatcher(
            player_name,
            poll_interval_s=config.detection.poll_interval_s,
        )
        self._wm = wm
        self._injected_wm = wm is not None
        self._backend: BackendManager | None = None
        self._state = State.IDLE
        self._restart_lock = asyncio.Lock()
        self._stop = asyncio.Event()
        self.last_ad: AdEvent | None = None
        self.last_track_identity: str | None = None
        self.last_play_sent = False
        self.restart_count = 0
        self._skip_next_track = False
        self._ad_test_done: asyncio.Event | None = None
        self._ad_test_result: bool | None = None

    @property
    def state(self) -> State:
        return self._state

    def _set_state(self, state: State) -> None:
        if state != self._state:
            log.info("state: %s -> %s", self._state.value, state.value)
            self._state = state

    async def _start(self) -> None:
        # Connect first so the window backend can share the bus, then create the
        # manager before attaching. The manager starts with the best backend it
        # can find and is free to upgrade to GNOME later.
        await self.watcher.connect()
        if not self._injected_wm:
            self._backend = BackendManager(
                self.config.restore.backend, self.watcher.bus
            )
            self._wm = await self._backend.get()
        self._log_backend()
        self.watcher.on_event(self._on_mpris_event)
        await self.watcher.start()

    def _log_backend(self) -> None:
        if self._wm is None:
            return
        log.info("Window backend: %s", self._wm.name)
        if (
            self.config.restore.enabled
            and self._wm.name in {"x11", "noop"}
            and _is_wayland_session()
        ):
            if self.config.restore.backend == "auto":
                log.warning(
                    "The %s backend cannot reliably restore focus for Wayland "
                    "windows; WarpStream will retry GNOME (Window Calls) on the "
                    "next restart",
                    self._wm.name,
                )
            else:
                log.warning(
                    "The configured %s backend cannot reliably restore focus for "
                    "Wayland windows",
                    self._wm.name,
                )

    async def run(self, duration: float = 0.0, force_restart: bool = False) -> None:
        await self._start()

        suffix = " (dry-run)" if self.dry_run else ""
        log.info("WarpStream is watching %s%s", self.player_name, suffix)

        try:
            if force_restart:
                await self._force_restart()
            if duration > 0:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._stop.wait(), duration)
            else:
                await self._stop.wait()
        finally:
            await self.shutdown()

    async def run_ad_test(self, timeout: float = 60.0) -> bool:
        """Treat the current Spotify track as an ad and run one full restart.

        This exercises the same detection and restart path as a real ad, including
        the post-restart MPRIS ``Play``. It returns ``True`` only when playback is
        running again and ``Play`` was actually delivered.
        """
        await self._start()
        try:
            metadata, status = await self.watcher.get_state()
            if metadata is None:
                log.error("Spotify is not publishing MPRIS metadata; start Spotify first")
                return False

            if status != "Playing":
                log.info("Starting playback before the ad test")
                await self.watcher.play()
                deadline = time.monotonic() + 10.0
                while time.monotonic() < deadline:
                    metadata, status = await self.watcher.get_state()
                    if metadata is not None and status == "Playing":
                        break
                    await asyncio.sleep(0.2)
                if status != "Playing":
                    log.error("Could not start playback; the ad test needs Spotify playing")
                    return False

            log.info("Treating the current track as an ad: %s", ad_identity(metadata))
            self._skip_next_track = True
            self._ad_test_done = asyncio.Event()
            self._ad_test_result = None
            self.detector.force_ad_once()
            self._on_mpris_event(metadata, status)

            try:
                await asyncio.wait_for(self._ad_test_done.wait(), timeout)
            except TimeoutError:
                log.error("The ad test timed out after %.1fs", timeout)
                return False
            finally:
                self._skip_next_track = False
                self._ad_test_done = None

            if self.dry_run:
                log.info("Ad test complete (dry-run): the restart sequence was exercised")
                return True
            if self._ad_test_result and self.last_play_sent:
                log.info(
                    "Ad test complete: Spotify restarted, Play was sent, "
                    "and playback resumed"
                )
                return True
            log.error(
                "Ad test failed: restart=%s play_sent=%s",
                self._ad_test_result,
                self.last_play_sent,
            )
            return False
        finally:
            await self.shutdown()

    async def shutdown(self) -> None:
        self._stop.set()
        await self.watcher.stop()
        if self._backend is not None:
            await self._backend.shutdown()
            self._backend = None
            self._wm = None
        elif self._wm is not None:
            await self._wm.shutdown()
            self._wm = None

    def stop(self) -> None:
        self._stop.set()

    def _on_mpris_event(self, metadata: dict, status: str) -> None:
        if self._restart_lock.locked():
            return

        if status == "Playing" and not self.detector.matches(metadata):
            self.last_track_identity = ad_identity(metadata)

        event = self.detector.feed(metadata, status)
        if event is None:
            return
        asyncio.create_task(self._handle_ad(event), name="warpstream-ad")

    async def _force_restart(self) -> None:
        """Run the restart sequence once, for manual validation."""
        event = AdEvent(
            identity="manual",
            metadata={},
            detected_at=time.monotonic(),
        )
        async with self._restart_lock:
            log.info("Manual restart requested")
            if self.dry_run:
                await self._dry_run_restart(event)
            else:
                await self._restart(event)

    async def _handle_ad(self, event: AdEvent) -> None:
        result = False
        try:
            async with self._restart_lock:
                self.last_ad = event
                log.info("Ad detected: %s", event.identity)
                log.debug("Ad metadata: %s", event.metadata)

                decision = self.loopguard.check(event.identity)
                if not decision.allowed:
                    log.warning("Restart skipped: %s", decision.reason)
                    if decision.fallback:
                        await self._fallback()
                    return

                self.loopguard.record(event.identity)
                self.restart_count += 1
                if self.dry_run:
                    await self._dry_run_restart(event)
                    result = True
                else:
                    result = await self._restart(
                        event, skip_next_track=self._skip_next_track
                    )
        except Exception:  # noqa: BLE001 - a failed restart must not kill the daemon
            log.exception("Restart failed for %s", event.identity)
            self._set_state(State.IDLE)
            result = False
        finally:
            if self._ad_test_done is not None:
                self._ad_test_result = result
                self._ad_test_done.set()

    async def _dry_run_restart(self, event: AdEvent) -> None:
        self._set_state(State.SNAPSHOT)
        log.info("[dry-run] snapshot focused window + Spotify workspace")
        self._set_state(State.QUIT)
        log.info("[dry-run] quit Spotify")
        self._set_state(State.LAUNCH)
        log.info("[dry-run] launch %s", " ".join(self.config.spotify.launch_command))
        self._set_state(State.RESTORE)
        log.info("[dry-run] restore workspace + focus")
        self._set_state(State.RESUME)
        log.info("[dry-run] send Play")
        self._set_state(State.COOLDOWN)
        await asyncio.sleep(1.0)
        self._set_state(State.IDLE)

    async def _ensure_backend(self) -> WindowManager | None:
        """Resolve the backend now, giving GNOME a short chance after login."""
        if self._injected_wm:
            return self._wm
        if self._backend is None:
            self._backend = BackendManager(
                self.config.restore.backend,
                getattr(self.watcher, "bus", None),
            )
        wait = 0.0
        if (
            self.config.restore.enabled
            and self.config.restore.backend == "auto"
            and _is_wayland_session()
        ):
            wait = GNOME_RETRY_WAIT_S
        self._wm = await self._backend.get(gnome_wait_s=wait)
        return self._wm

    async def _capture_snapshot(self, spotify_pid: int | None) -> Snapshot | None:
        wm = await self._ensure_backend()
        if wm is None:
            return None
        try:
            snapshot = await capture(wm, spotify_pid)
        except Exception as exc:  # noqa: BLE001 - restoration is best-effort
            log.warning("Window snapshot failed with the %s backend: %s", wm.name, exc)
            snapshot = None

        if (
            snapshot is None
            and not self._injected_wm
            and self._backend is not None
            and self.config.restore.backend == "auto"
        ):
            log.info("Retrying the window snapshot after refreshing the backend")
            try:
                wm = await self._backend.refresh()
            except Exception as exc:  # noqa: BLE001 - restoration is best-effort
                log.warning("Could not refresh the window backend: %s", exc)
                return None
            self._wm = wm
            try:
                snapshot = await capture(wm, spotify_pid)
            except Exception as exc:  # noqa: BLE001 - restoration is best-effort
                log.warning(
                    "Window snapshot retry failed with the %s backend: %s",
                    wm.name,
                    exc,
                )
                snapshot = None
        return snapshot

    async def _restart(
        self, event: AdEvent, *, skip_next_track: bool = False
    ) -> bool:
        self._set_state(State.SNAPSHOT)
        previous_track = self.last_track_identity
        self.last_play_sent = False
        spotify_pid = find_main_pid()
        snapshot: Snapshot | None = None
        if self.config.restore.enabled:
            snapshot = await self._capture_snapshot(spotify_pid)
            if snapshot is None:
                log.warning("Continuing without window restoration")

        muted = False
        if self.config.audio.mute_during_restart:
            muted = await asyncio.to_thread(audio.set_mute, True)

        ok = False
        try:
            self._set_state(State.QUIT)
            await quit_spotify(self.watcher, self.config.spotify.quit_timeout_s)
            self.watcher.force_detach()

            self._set_state(State.LAUNCH)
            process = await launch_spotify(self.config.spotify.launch_command)
            if process is None:
                return False

            new_window: Window | None = None
            if snapshot is not None:
                new_window = await self._wait_for_new_window(snapshot)
                if new_window is not None:
                    self._set_state(State.RESTORE)
                    # If Spotify grabbed focus on launch, hand it back before moving
                    # the window. Moving a focused window can follow it to another
                    # workspace on some window managers.
                    if not snapshot.spotify_was_focused:
                        await restore_focus(
                            self._wm,
                            snapshot,
                            new_window,
                            focus=self.config.restore.restore_focus,
                        )
                    await apply_window_state(
                        self._wm,
                        snapshot,
                        new_window,
                        restore_workspace=self.config.restore.restore_workspace,
                        restore_sticky=self.config.restore.restore_sticky,
                    )
                    # Restore focus immediately after moving Spotify, before the
                    # slower MPRIS attach/Play/playback verification work.
                    await restore_focus(
                        self._wm,
                        snapshot,
                        new_window,
                        focus=self.config.restore.restore_focus,
                    )
                else:
                    log.warning("New Spotify window not found; skipping restoration")

            self._set_state(State.RESUME)
            attached = await self.watcher.wait_until_attached(
                self.config.spotify.startup_timeout_s
            )
            if attached:
                played = await self.watcher.play()
                self.last_play_sent = played
                if not played:
                    log.warning("MPRIS Play was not delivered")
                if await self._wait_for_music():
                    ok = True
                    if previous_track is not None and not skip_next_track:
                        await self._ensure_next_track(previous_track)
                else:
                    log.warning("Playback did not resume to a non-ad track")
                    await self._fallback()
            else:
                log.error(
                    "Spotify MPRIS did not come back within %.1fs",
                    self.config.spotify.startup_timeout_s,
                )

            # Spotify's window can steal focus again while it finishes starting. Only
            # re-assert focus if it actually stole it, so a user who switched apps is
            # left alone.
            if snapshot is not None and new_window is not None:
                await restore_focus(
                    self._wm,
                    snapshot,
                    new_window,
                    focus=self.config.restore.restore_focus,
                    only_if_spotify_focused=True,
                )

            self._set_state(State.COOLDOWN)
            await asyncio.sleep(min(self.config.restart.cooldown_s, 5.0))
            return ok
        finally:
            if muted:
                await asyncio.to_thread(audio.set_mute, False)
            self._set_state(State.IDLE)

    async def _wait_for_new_window(self, snapshot: Snapshot) -> Window | None:
        if self._wm is None:
            return None
        deadline = time.monotonic() + self.config.spotify.startup_timeout_s
        old_id = snapshot.spotify_window.id
        refresh_attempted = False
        while time.monotonic() < deadline:
            try:
                windows = await self._wm.list_windows()
            except Exception as exc:  # noqa: BLE001 - the extension may be reloading
                log.warning(
                    "Could not list windows with the %s backend: %s",
                    self._wm.name,
                    exc,
                )
                if (
                    not refresh_attempted
                    and not self._injected_wm
                    and self._backend is not None
                ):
                    refresh_attempted = True
                    log.info("Refreshing the window backend after a failed window list")
                    try:
                        self._wm = await self._backend.refresh()
                    except Exception as refresh_exc:  # noqa: BLE001
                        log.warning(
                            "Could not refresh the window backend: %s", refresh_exc
                        )
                await asyncio.sleep(0.5)
                continue
            candidates = [
                window for window in windows if window.is_spotify and window.id != old_id
            ]
            if candidates:
                candidates.sort(
                    key=lambda window: (
                        window.workspace != snapshot.spotify_workspace,
                        -window.id,
                    )
                )
                return candidates[0]
            await asyncio.sleep(0.1)
        return None

    async def _wait_for_music(self, timeout: float = 8.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            metadata, status = await self.watcher.get_state()
            if (
                metadata is not None
                and not self.detector.matches(metadata)
                and status == "Playing"
            ):
                return True
            await asyncio.sleep(0.2)
        return False

    async def _resumed_previous_track(self, previous_track: str) -> bool:
        metadata, status = await self.watcher.get_state()
        if metadata is None or status != "Playing" or self.detector.matches(metadata):
            return False
        return ad_identity(metadata) == previous_track

    async def _ensure_next_track(self, previous_track: str) -> None:
        """Spotify sometimes resumes the last song instead of the next one."""
        if not await self._resumed_previous_track(previous_track):
            return
        log.info("Restart resumed the previous track; skipping to the next one")
        await self.watcher.next_track()
        if not await self._wait_for_music():
            log.warning("Next track did not start")

    async def _fallback(self) -> None:
        policy = self.config.restart.fallback
        if policy == "next":
            log.info("Fallback: sending MPRIS Next")
            await self.watcher.next_track()
        elif policy == "wait":
            log.info("Fallback: waiting for the ad to finish")
        else:
            log.info("Fallback: none")
