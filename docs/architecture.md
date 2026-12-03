# Architecture

> This document describes the Linux implementation. Windows internals live in
> [`../windows/README.md`](../windows/README.md).

## Components

| Module | Responsibility |
|---|---|
| `cli.py` | Argument parsing and command dispatch |
| `config.py` | TOML loading, defaults, validation |
| `mpris.py` | D-Bus connection, `PropertiesChanged`, name-owner tracking, poll fallback |
| `detect.py` | Ad heuristics, metadata normalization, debounce, ad identity |
| `daemon.py` | Async state machine, restart orchestration |
| `spotify.py` | Process discovery, quit escalation, launch, readiness |
| `state.py` | Window snapshot and restore rules |
| `loopguard.py` | Per-break and hourly rate limits, cooldown |
| `wm/` | Window backend abstraction (`gnome`, `x11`, `noop`) |
| `audio.py` | Optional per-app mute during the restart gap |
| `simulate.py` | Fake MPRIS player for tests and demos |
| `install.py` | systemd user service (default) and autostart fallback |

## Data flow

```
MPRIS PropertiesChanged
        │
        ▼
   MprisWatcher ──(metadata, status)──► AdDetector
        │                                   │
        │ NameOwnerChanged                  │ AdEvent
        ▼                                   ▼
   attach/detach                       Daemon._handle_ad
                                            │
                              ┌─────────────┼─────────────┐
                              ▼             ▼             ▼
                          LoopGuard      Snapshot       Restart
                                            │             │
                                            ▼             ▼
                                       WindowManager   spotify.py
```

## State machine

```
IDLE
 └─ ad + Playing ─► SNAPSHOT ─► QUIT ─► LAUNCH ─► RESTORE ─► RESUME ─► COOLDOWN ─► IDLE
```

- `SNAPSHOT` captures window state and checks the loop guard.
- `QUIT` escalates from MPRIS `Quit` to `SIGTERM` to `SIGKILL`.
- `LAUNCH` starts the configured command.
- `RESTORE` waits for the new window and applies the snapshot.
- `RESUME` waits for MPRIS, calls `Play`, and verifies non-ad metadata.
- `COOLDOWN` suppresses duplicate detections for a short period.

A single `asyncio.Lock` serializes the sequence; concurrent ad events are ignored while
a restart is in progress.

## Backend contract

```python
class WindowManager(Protocol):
    async def list_windows(self) -> list[Window]: ...
    async def details(self, window_id: int) -> Window | None: ...
    async def activate(self, window_id: int) -> None: ...
    async def move_to_workspace(self, window_id: int, workspace: int) -> None: ...
    async def set_sticky(self, window_id: int, sticky: bool) -> None: ...
    async def minimize(self, window_id: int) -> None: ...
    async def unminimize(self, window_id: int) -> None: ...
    async def maximize(self, window_id: int) -> None: ...
    async def unmaximize(self, window_id: int) -> None: ...
    async def shutdown(self) -> None: ...
```

`create_backend("auto")` tries GNOME, then X11, then no-op. A backend never raises out
of the restore path; failures are logged and the remaining steps continue.

## Testing seams

- `AdDetector` takes a clock, so debounce tests are deterministic.
- `AdDetector.force_ad_once()` makes the next playing track go through the real ad
  path. `warpstream test-ad` uses it to exercise detection, restart, and `Play`
  without waiting for an advertisement.
- `LoopGuard` takes a clock, so rate-limit tests do not sleep.
- `Daemon` accepts an injected `WindowManager`.
- `simulate.py` provides a real MPRIS service on a test bus name, so integration tests
  exercise the actual D-Bus path without Spotify.
