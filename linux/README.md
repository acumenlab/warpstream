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
`warpstream` command into `~/.local/bin`, and enables a `systemd --user` service.
The service starts with your desktop session and restarts the daemon if it crashes.

```bash
systemctl --user status warpstream.service
journalctl --user -u warpstream.service -n 50
```

On systems without `systemd`, the installer falls back to a desktop autostart entry.
You can also force that explicitly:

```bash
warpstream install --autostart
```

Uninstalling stops and disables the service before removing the unit:

```bash
./scripts/uninstall.sh
```

## Window backend at login

The default systemd service can start before GNOME Shell has finished loading the
Window Calls extension. In that case WarpStream keeps running with the X11 fallback and
retries GNOME (Window Calls) before each restart. Once the extension is ready, the
daemon upgrades automatically, so the next ad still restores Spotify's workspace and
returns focus to your previous window.

To see the backend the service is actually using:

```bash
journalctl --user -u warpstream.service | grep 'Window backend'
warpstream doctor   # checks the current shell, not the running service
```

If the backend never upgrades, verify that Window Calls is enabled and that `doctor`
reports `gnome`.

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
