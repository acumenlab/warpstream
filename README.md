# WarpStream

> **The universe can wait. Your music can't.**

WarpStream is a Linux desktop daemon that makes Spotify audio ads feel like a short
pause between songs. It watches the public metadata Spotify already publishes over
D-Bus, detects an ad the moment it starts, restarts Spotify (which bypasses the ad),
restores your window and workspace, and resumes playback with the next track.

It does not block, decrypt, or modify anything. It reacts to metadata and restarts the
app — the same thing you could do manually, just fast enough that you barely notice.

> **Status:** early development. The Linux solution lives in [`linux/`](linux/).
> Windows and browser extensions are planned as sibling folders.

## How it works

1. Spotify publishes MPRIS metadata on your session bus.
2. During an ad, the metadata changes:
   - `mpris:trackid` → `/com/spotify/ad/<id>`
   - `xesam:url` → `https://open.spotify.com/ad/<hash>`
3. WarpStream detects that change within milliseconds.
4. It snapshots your focused window, Spotify's workspace, and your current workspace.
5. It quits Spotify, relaunches it, and waits for playback to be ready.
6. It moves Spotify back to its original workspace and returns focus to whatever you
   were using.
7. It sends an explicit `Play`, and the next song starts — the ad break is gone.

## Requirements

- Linux with a D-Bus session bus
- Python 3.11+
- Spotify desktop (snap, flatpak, or native)
- **GNOME on Wayland (recommended):** the
  [Window Calls](https://github.com/ickyicky/window-calls) extension
  (`window-calls@domandoman.xyz`) for focus/workspace restoration.
  Without it, WarpStream still skips ads and falls back to `wmctrl` (X11/XWayland only).
- X11: `wmctrl` (and optionally `xdotool`)

## Install

```bash
git clone https://github.com/aryanacumen/WarpStream.git
cd WarpStream/linux
./scripts/install.sh
```

The installer creates a virtual environment, installs the `warpstream` command, and
enables a `systemd --user` service so the daemon starts with your desktop session and
restarts automatically if it crashes.

Then check everything:

```bash
warpstream doctor
```

## Usage

```bash
# Run in the foreground (Ctrl+C to stop)
warpstream run

# Watch what would happen without touching Spotify
warpstream run --dry-run --verbose

# Treat the current Spotify track as an ad (full detection + restart + Play)
warpstream test-ad

# Preview the ad test without touching Spotify
warpstream test-ad --dry-run

# Run only the restart sequence, even without an ad
warpstream run --force-restart --duration 30

# Check your environment
warpstream doctor

# See what Spotify is currently reporting
warpstream status

# Publish fake ad metadata to test the pipeline end-to-end
warpstream simulate-ad
```

In another terminal, point the daemon at the simulator:

```bash
warpstream run --dry-run --player-name org.mpris.MediaPlayer2.spotify.test
```

## Configuration

WarpStream reads `~/.config/warpstream/config.toml`. Every field is optional; see
[`linux/config.example.toml`](linux/config.example.toml) for the full set. Common
options:

```toml
[spotify]
launch_command = ["snap", "run", "spotify"]

[restart]
max_per_break = 3
max_per_hour = 20
cooldown_s = 15
fallback = "next"        # "next" | "wait" | "none"

[restore]
backend = "auto"         # "auto" | "gnome" | "x11" | "noop"
restore_focus = true
restore_workspace = true

[logging]
level = "info"
```

Flatpak users can set `launch_command = ["flatpak", "run", "com.spotify.Client"]`.

## Limitations

- **Podcast ad breaks** that Spotify inserts server-side may not change the MPRIS
  metadata, so they cannot be detected this way.
- Focus/workspace restoration on **Wayland** requires the Window Calls extension.
  Without it, WarpStream still skips ads but may not restore focus.
- Spotify changes its metadata format occasionally. Detection patterns are
  configurable, and every detection is logged with the raw metadata.
- Using WarpStream likely **violates Spotify's Terms of Service** for the ad-supported
  tier. Read [`LEGAL.md`](LEGAL.md) before using it.

## Project layout

```
WarpStream/
├── linux/          # Linux daemon (this release)
├── docs/           # How it works, architecture, compatibility, troubleshooting
├── LEGAL.md        # Risk disclosure (read this)
└── plan.md         # Local planning artifact (gitignored)
```

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md). Bug reports and platform ports are welcome.

## License

[MIT](LICENSE). Not affiliated with Spotify AB, WarpStream Labs, or Confluent.
