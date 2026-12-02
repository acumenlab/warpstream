# WarpStream for Linux

The Linux daemon. See the [project README](../README.md) for the overview and
[`../LEGAL.md`](../LEGAL.md) for the risk disclosure.

## Quick start

```bash
cd linux
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Check the environment
.venv/bin/warpstream doctor

# Watch without touching Spotify
.venv/bin/warpstream run --dry-run --verbose
```

## Install for daily use

```bash
./scripts/install.sh
```

This creates a virtual environment under `~/.local/share/warpstream/venv`, installs the
`warpstream` command into `~/.local/bin`, and adds an autostart entry.

Use `--systemd` with `warpstream install` if you prefer a `systemd --user` unit.

## Test without ads

```bash
# Terminal 1: fake MPRIS player
.venv/bin/warpstream simulate-ad --duration 5

# Terminal 2: daemon pointed at the simulator
.venv/bin/warpstream run --dry-run \
  --player-name org.mpris.MediaPlayer2.spotify.test
```

To exercise the real restart path (quit, relaunch, restore, resume) without waiting
for an ad, run Spotify, focus another window, and use:

```bash
# Treat the current track as an ad, including detection and MPRIS Play
.venv/bin/warpstream test-ad

# Preview the same sequence without touching Spotify
.venv/bin/warpstream test-ad --dry-run
```

`test-ad` starts playback if Spotify is paused, feeds the current track through the
real detector, performs the restart, sends `Play`, and exits non-zero if playback did
not resume. If you only want the restart sequence without the ad-detection path, use
`run --force-restart`.

## Requirements

- Python 3.11+
- `dbus-next` (installed automatically)
- Spotify desktop client (snap, flatpak, or native)
- GNOME Wayland: [Window Calls](https://github.com/ickyicky/window-calls)
  (`window-calls@domandoman.xyz`) for focus/workspace restoration
- X11: `wmctrl`, optionally `xdotool`

## How detection works

Spotify publishes MPRIS metadata on the session bus. During an ad:

```
mpris:trackid  -> /com/spotify/ad/<id>
xesam:url      -> https://open.spotify.com/ad/<hash>
```

WarpStream watches `PropertiesChanged` for near-instant detection, with a 1-second
poll fallback. On a match it restarts Spotify, restores your window state, and sends
`Play`. See [`../docs/how-it-works.md`](../docs/how-it-works.md).

## Development

```bash
.venv/bin/pytest
.venv/bin/ruff check src tests
```
