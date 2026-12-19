# WarpStream

> **The universe can wait. Your music can't.**

WarpStream makes Spotify audio ads feel like a short pause between songs. It watches the
metadata Spotify already publishes, detects an ad the moment it starts, restarts Spotify
(which bypasses the ad), restores your window and desktop, and resumes playback.

It does not block, decrypt, or modify anything. It reacts to local metadata and restarts
the app — the same thing you could do manually, just fast enough that you barely notice.

> **Status:** Linux is complete and paused. Windows is the active platform. Both live in
> this repository as sibling implementations with no shared runtime dependency.

| Platform | Folder | Backend | Status |
| -------- | ------ | ------- | ------ |
| Linux | [`linux/`](linux/) | D-Bus / MPRIS + GNOME or X11 | Complete, paused |
| Windows | [`windows/`](windows/) | Win32 window titles + SMTC | Active (alpha) |

## How it works

Every platform follows the same shape:

1. Read the local metadata Spotify publishes.
2. Detect the ad break.
3. Snapshot your focused window, Spotify's window, and its desktop/workspace.
4. Quit Spotify and relaunch it.
5. Restore Spotify's window, desktop/workspace, and your focus.
6. Send Play and verify that music — not the ad — is playing again.
7. Fall back to Next or mute if restarting is denied or does not clear the ad.

**Linux:** Spotify publishes MPRIS metadata on the session bus. During an ad
`mpris:trackid` becomes `/com/spotify/ad/<id>` and `xesam:url` becomes
`https://open.spotify.com/ad/<hash>`.

**Windows:** Spotify replaces the `Artist - Track` window title with an ad title such as
`Advertisement` or an ad creative like `Listen to music, ad-free.`, while Windows System
Media Transport Controls (SMTC) supplies playback state, track identity, and transport
controls. Both the classic installer and the Microsoft Store build are supported.

## Requirements

### Linux

- Linux with a D-Bus session bus
- Python 3.11+
- Spotify desktop (snap, flatpak, or native)
- **GNOME on Wayland (recommended):** the
  [Window Calls](https://github.com/ickyicky/window-calls) extension
  (`window-calls@domandoman.xyz`) for focus/workspace restoration.
  Without it, WarpStream still skips ads and falls back to `wmctrl` (X11/XWayland only).
- X11: `wmctrl` (and optionally `xdotool`)

### Windows

- Windows 10 1809+ or Windows 11
- Python 3.11+ (3.12 recommended)
- Spotify desktop, classic installer or Microsoft Store
- No administrator rights required

## Install

Clone once, then pick your platform.

```bash
git clone https://github.com/acumenlab/warpstream.git
cd warpstream
```

### Linux

```bash
cd linux
./scripts/install.sh
warpstream doctor
```

The installer creates a virtual environment, installs the `warpstream` command, and
enables a `systemd --user` service so the daemon starts with your desktop session and
restarts if it crashes.

### Windows

```powershell
cd windows
.\scripts\install.ps1
```

The installer checks for Python 3.11+, offers to install Python 3.12 with `winget` if it
is missing, creates `windows\.venv`, installs the package, and registers a per-user Task
Scheduler entry that starts at logon and restarts on failure. It also adds a `warpstream`
shim to your user PATH; pass `-NoPath` to skip that. It never requires administrator
rights.

Open a new terminal and verify:

```powershell
warpstream doctor
```

The installer prints the absolute path to `windows\warpstream.cmd` as a fallback, which
works from any directory even before the PATH change reaches your shell.

If PowerShell blocks local scripts:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\scripts\install.ps1
```

Windows details and the full option reference live in [`windows/README.md`](windows/README.md).

## Usage

The CLI is the same on both platforms.

```bash
# Run in the foreground (Ctrl+C to stop)
warpstream run

# Watch what would happen without touching Spotify
warpstream run --dry-run --verbose

# Treat the current Spotify track as an ad (full detection + restart + Play)
warpstream test-ad

# Preview the ad test
warpstream test-ad --dry-run

# Check the environment
warpstream doctor

# Show what Spotify is currently reporting
warpstream status
```

Linux extras:

```bash
# Run only the restart sequence, even without an ad
warpstream run --force-restart --duration 30

# Publish fake ad metadata to test the pipeline end-to-end
warpstream simulate-ad
```

Windows extras:

```powershell
# Print raw window-title/SMTC changes while reproducing an issue
warpstream probe
```

After installation, `warpstream` is on your user PATH and calls `windows\.venv` for you,
which also avoids enterprise policies that block generated console `.exe` files in virtual
environments. From another directory, the absolute wrapper path
`& "C:\path\to\warpstream\windows\warpstream.cmd"` works without the shim.

## Configuration

Each platform reads its own native config; no environment variables are shared.

| Platform | Config path |
| -------- | ----------- |
| Linux | `~/.config/warpstream/config.toml` |
| Windows | `%APPDATA%\warpstream\config.toml` |

Both ship an example file: [`linux/config.example.toml`](linux/config.example.toml) and
[`windows/config.example.toml`](windows/config.example.toml). Common options:

```toml
[restart]
max_per_break = 3
max_per_hour = 20
cooldown_s = 15
fallback = "next"        # "next" | "wait" | "none" | "mute"

[restore]
restore_focus = true
restore_window_state = true
restore_virtual_desktop = true   # Windows 11 24H2+: restore Spotify's original desktop

[audio]
mute_only = false                # Windows: never restart, just mute ads
```

## Limitations

- **Podcast ad breaks** that Spotify inserts server-side may not change the published
  metadata, so they cannot be detected this way.
- **Linux:** focus/workspace restoration on Wayland requires the Window Calls extension.
  Without it, WarpStream still skips ads but may not restore focus.
- **Windows:** focus/window restoration is best-effort because Windows restricts
  foreground changes. On Windows 11 24H2+ (build 26100+) WarpStream also returns Spotify
  to its original virtual desktop without switching the active desktop, using undocumented
  shell COM interfaces. Older builds skip the desktop move with a warning and still
  restore focus and window state.
- Spotify changes its metadata format occasionally. Detection patterns are configurable,
  and every detection is logged with the raw metadata (`warpstream probe` on Windows).
- Using WarpStream likely **violates Spotify's Terms of Service** for the ad-supported
  tier. Read [`LEGAL.md`](LEGAL.md) before using it.

## Project layout

```
warpstream/
├── linux/          # Linux daemon (complete, paused)
├── windows/        # Windows daemon (active)
├── docs/           # Linux internals: how it works, architecture, compatibility, troubleshooting
├── LEGAL.md        # Risk disclosure (read this)
└── plan.md         # Local planning artifact (gitignored)
```

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md). Bug reports and platform ports are welcome.

## License

[MIT](LICENSE). Not affiliated with Spotify AB, WarpStream Labs, or Confluent.
