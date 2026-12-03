"""Command-line interface for WarpStream on Windows."""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

from . import __version__, doctor, install, spotify, windows_api
from .config import DEFAULT_CONFIG_PATH, EXAMPLE_CONFIG, Config, ConfigError, load_config
from .daemon import Daemon
from .detect import MediaState, is_ad
from .lock import AlreadyRunning, InstanceLock
from .log import setup_logging
from .smtc import SmtcClient


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="warpstream",
        description="Skip Spotify ads by restarting playback on Windows.",
    )
    parser.add_argument("--version", action="version", version=f"warpstream {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Run the ad-skipping daemon")
    run.add_argument("--dry-run", action="store_true", help="Log actions without doing them")
    run.add_argument("--config", type=Path, default=None, help="Path to config.toml")
    run.add_argument("--duration", type=float, default=0.0, help="Stop after N seconds")
    run.add_argument(
        "--force-restart",
        action="store_true",
        help="Run the restart sequence once on startup",
    )
    run.add_argument("--verbose", action="store_true", help="Enable debug logging")

    doctor_parser = sub.add_parser("doctor", help="Check the Windows environment")
    doctor_parser.add_argument("--config", type=Path, default=None, help="Path to config.toml")

    status = sub.add_parser("status", help="Show what Spotify is currently reporting")
    status.add_argument("--config", type=Path, default=None, help="Path to config.toml")

    probe = sub.add_parser("probe", help="Continuously print raw Spotify title/SMTC state")
    probe.add_argument("--config", type=Path, default=None, help="Path to config.toml")
    probe.add_argument("--interval", type=float, default=0.5, help="Polling interval in seconds")

    ad_test = sub.add_parser(
        "test-ad", help="Treat the current Spotify track as an ad and restart once"
    )
    ad_test.add_argument("--dry-run", action="store_true", help="Log actions without doing them")
    ad_test.add_argument("--config", type=Path, default=None, help="Path to config.toml")
    ad_test.add_argument("--verbose", action="store_true", help="Enable debug logging")

    install_parser = sub.add_parser("install", help="Install the per-user autostart task")
    install_parser.add_argument("--config", type=Path, default=None, help="Path to config.toml")
    install_parser.add_argument(
        "--startup-folder",
        action="store_true",
        help="Use a Startup-folder shortcut instead of Task Scheduler",
    )

    uninstall_parser = sub.add_parser("uninstall", help="Remove autostart and stop the daemon")
    uninstall_parser.add_argument(
        "--purge", action="store_true", help="Also remove config, state, and logs"
    )

    config_parser = sub.add_parser("config", help="Print or create the configuration file")
    config_parser.add_argument("--path", action="store_true", help="Print the default config path")
    config_parser.add_argument(
        "--write", action="store_true", help="Write the example config to the default path"
    )

    return parser


def _load(args) -> Config:
    try:
        return load_config(getattr(args, "config", None))
    except ConfigError as exc:
        print(f"warpstream: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc


def _cmd_run(args) -> int:
    config = _load(args)
    if args.verbose:
        config.logging.level = "debug"
    setup_logging(config.logging.level, config.logging.file)
    daemon = Daemon(config, dry_run=args.dry_run)
    lock = InstanceLock()
    try:
        lock.acquire()
    except AlreadyRunning as exc:
        print(f"warpstream: {exc}", file=sys.stderr)
        return 1
    try:
        asyncio.run(daemon.run(duration=args.duration, force_restart=args.force_restart))
    except KeyboardInterrupt:
        return 130
    finally:
        lock.release()
    return 0


def _cmd_doctor(args) -> int:
    config = _load(args)
    checks = doctor.run_checks(config)
    return doctor.print_checks(checks)


async def _read_status(config: Config):
    client = SmtcClient()
    try:
        await client.connect()
    except Exception as exc:  # noqa: BLE001
        print(f"SMTC unavailable: {exc}", file=sys.stderr)
        smtc_state = None
    else:
        smtc_state = await client.read()
    windows = spotify.find_windows()
    window = windows_api.choose_main_window(windows)
    return smtc_state, window


def _cmd_status(args) -> int:
    config = _load(args)
    smtc_state, window = asyncio.run(_read_status(config))
    window_title = window.title if window else ""
    media = MediaState(
        title=smtc_state.title if smtc_state else "",
        artist=smtc_state.artist if smtc_state else "",
        album=smtc_state.album if smtc_state else "",
        playback_status=smtc_state.playback_status if smtc_state else "UNKNOWN",
        source_app=smtc_state.source_app if smtc_state else "",
        window_title=window_title,
        window_pid=window.pid if window else None,
    )
    print(f"Status:      {media.playback_status}")
    print(f"Title:       {media.title}")
    print(f"Artist:      {media.artist}")
    print(f"Album:       {media.album}")
    print(f"Window:      {window_title}")
    print(f"Spotify PID: {window.pid if window else ''}")
    print(f"SMTC app:    {media.source_app}")
    ad = is_ad(
        media,
        ad_titles=config.detection.ad_titles,
        ad_artists=config.detection.ad_artists,
        title_pattern_heuristic=config.detection.title_pattern_heuristic,
    )
    print(f"Ad:          {'yes' if ad else 'no'}")
    return 0


def _cmd_probe(args) -> int:
    config = _load(args)
    interval = max(0.1, args.interval)
    print("Probing Spotify. Press Ctrl+C to stop.")
    try:
        asyncio.run(_probe_loop(config, interval))
    except KeyboardInterrupt:
        return 130
    return 0


async def _probe_loop(config: Config, interval: float) -> None:
    client = SmtcClient()
    try:
        await client.connect()
    except Exception as exc:  # noqa: BLE001 - title-only probing still works
        print(f"SMTC unavailable: {exc}", file=sys.stderr)
    while True:
        state = await client.read()
        window = windows_api.choose_main_window(spotify.find_windows())
        media = MediaState(
            title=state.title if state else "",
            artist=state.artist if state else "",
            album=state.album if state else "",
            playback_status=state.playback_status if state else "UNKNOWN",
            source_app=state.source_app if state else "",
            window_title=window.title if window else "",
            window_pid=window.pid if window else None,
        )
        ad = is_ad(
            media,
            ad_titles=config.detection.ad_titles,
            ad_artists=config.detection.ad_artists,
            title_pattern_heuristic=config.detection.title_pattern_heuristic,
        )
        print(
            time.strftime("%H:%M:%S"),
            f"win={media.window_title!r}",
            f"smtc={media.title!r}",
            f"artist={media.artist!r}",
            f"status={media.playback_status}",
            "AD" if ad else "",
            flush=True,
        )
        await asyncio.sleep(interval)


def _cmd_test_ad(args) -> int:
    config = _load(args)
    if args.verbose:
        config.logging.level = "debug"
    setup_logging(config.logging.level, config.logging.file)
    daemon = Daemon(config, dry_run=args.dry_run)
    try:
        ok = asyncio.run(daemon.run_ad_test())
    except KeyboardInterrupt:
        return 130
    return 0 if ok else 1


def _cmd_install(args) -> int:
    config = _load(args)
    setup_logging("info", None)
    method = "startup-folder" if args.startup_folder else config.install.method
    try:
        installed = install.install(method)
    except Exception as exc:  # noqa: BLE001
        print(f"warpstream: install failed: {exc}", file=sys.stderr)
        return 1
    print(f"Installed WarpStream using {installed}.")
    print("Run `warpstream doctor` to verify the setup.")
    return 0


def _cmd_uninstall(args) -> int:
    setup_logging("info", None)
    install.uninstall(purge=args.purge)
    print("Uninstalled WarpStream.")
    return 0


def _cmd_config(args) -> int:
    if args.write:
        if DEFAULT_CONFIG_PATH.exists():
            print(
                f"warpstream: {DEFAULT_CONFIG_PATH} already exists; not overwriting",
                file=sys.stderr,
            )
            return 1
        DEFAULT_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        DEFAULT_CONFIG_PATH.write_text(EXAMPLE_CONFIG, encoding="utf-8")
        print(DEFAULT_CONFIG_PATH)
        return 0
    if args.path:
        print(DEFAULT_CONFIG_PATH)
    else:
        print(EXAMPLE_CONFIG, end="")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {
        "run": _cmd_run,
        "doctor": _cmd_doctor,
        "status": _cmd_status,
        "probe": _cmd_probe,
        "test-ad": _cmd_test_ad,
        "install": _cmd_install,
        "uninstall": _cmd_uninstall,
        "config": _cmd_config,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
