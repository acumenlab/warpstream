# WarpStream for Windows

> **The universe can wait. Your music can't.**

This is the native Windows port of WarpStream. It watches Spotify's desktop window title
and Windows media session, detects an advertisement, restarts Spotify so the in-memory ad
break is discarded, restores your window, and resumes music.

It does not block, decrypt, proxy, or modify Spotify traffic. It reacts to local metadata
and restarts the app, the same thing you could do manually.

> **Status:** early Windows implementation. Linux lives in [`../linux/`](../linux/) and is
> complete/paused. Windows uses a different backend: Win32 + SMTC instead of D-Bus/MPRIS.

## Requirements

- Windows 10 1809+ or Windows 11
- Python 3.11+ (3.12 recommended)
- Spotify desktop, classic installer or Microsoft Store
- No administrator rights required

## Install

```powershell
git clone https://github.com/acumenlab/warpstream.git
cd warpstream\windows
.\scripts\install.ps1
```

The installer:

1. Checks for Python 3.11+.
2. Offers to install Python 3.12 with `winget` if it is missing.
3. Creates `windows\.venv`.
4. Installs the package and Windows dependencies.
5. Registers a per-user Task Scheduler entry that starts at logon and restarts on failure.
6. Adds a `warpstream` shim to your user PATH at `%LOCALAPPDATA%\warpstream\bin`.

Then open a new terminal and verify:

```powershell
warpstream doctor
```

The installer also prints the absolute path to `windows\warpstream.cmd`, which works from
any directory even if the PATH change has not reached your shell yet:

```powershell
& "C:\path\to\warpstream\windows\warpstream.cmd" doctor
```

Pass `-NoPath` to skip the shim and leave your PATH untouched:

```powershell
.\scripts\install.ps1 -NoPath
```

If PowerShell blocks local scripts:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\scripts\install.ps1
```

## Usage

After installation, `warpstream` is on your user PATH. Open a new terminal and run the
commands below. From `windows\`, `.\warpstream.cmd` is equivalent; from any other
directory, use the PATH shim or the wrapper's absolute path.

```powershell
# Run in the foreground (the background service is already running)
warpstream run

# Watch what would happen without touching Spotify
warpstream run --dry-run --verbose

# Treat the current track as an ad (full detection + restart + Play)
warpstream test-ad

# Preview the ad test
warpstream test-ad --dry-run

# Check the environment
warpstream doctor

# Show current Spotify title, SMTC state, and ad classification
warpstream status

# Print raw title/SMTC changes while you reproduce an issue
warpstream probe

# Remove autostart and stop the daemon
warpstream uninstall
```

The wrapper lives at `windows\warpstream.cmd` and calls the virtual environment for you.
If the `warpstream` command is not recognized yet, open a new terminal, or call the
wrapper directly from any directory:

```powershell
& "C:\path\to\warpstream\windows\warpstream.cmd" doctor
```

Without the shim or wrapper, activate the venv:

```powershell
.\.venv\Scripts\Activate.ps1
warpstream doctor
```

Some enterprise application-control policies block the generated console `.exe` in a
virtual environment. `python -m warpstream` and the wrapper avoid that.

## How it works

1. WarpStream watches Spotify's main window title and the Windows System Media Transport
   Controls (SMTC) session.
2. Spotify replaces the `Artist - Track` window title with either `Advertisement` (or a
   localized equivalent) or an ad creative such as `Listen to music, ad-free.`. SMTC
   supplies playback status, track identity, and transport controls, but can lag a few
   seconds behind the window title. WarpStream compares consecutive samples, so an ad
   window that is merely lagging behind the next song at the end of an ad is not
   mistaken for a new ad.
3. WarpStream snapshots the foreground window and Spotify's window state.
4. It closes Spotify, relaunches it, and waits for a real window and SMTC session.
   Microsoft Store builds are activated through their shell AUMID; classic installs run
   `Spotify.exe` directly.
5. It restores Spotify's window state and virtual desktop, then restores your focus.
6. It sends Play, verifies that a non-ad track is playing, and sends Next if Spotify
   resumed the previous track.
7. If skipping fails or the loop guard denies a restart, WarpStream can mute Spotify until
   the ad ends. Set `audio.mute_only = true` to skip restarts entirely.

## Configuration

The default config path is:

```text
%APPDATA%\warpstream\config.toml
```

Print the full example:

```powershell
warpstream config            # print the example config
warpstream config --path     # print the default path
warpstream config --write    # create %APPDATA%\warpstream\config.toml
```

Common options:

```toml
[spotify]
executable = ""         # empty = auto-detect classic or Microsoft Store
quit_timeout_s = 4.0
startup_timeout_s = 15.0

[detection]
poll_interval_s = 0.5
debounce_ms = 300
ad_titles = ["Advertisement", "Ad", "Advert"]
ad_artists = ["Spotify"]
title_pattern_heuristic = true   # catches ad copy that replaces "Artist - Track"

[restart]
max_per_break = 3
max_per_hour = 20
cooldown_s = 15
fallback = "next"       # "next" | "wait" | "none" | "mute"

[restore]
restore_focus = true
restore_window_state = true
restore_virtual_desktop = true

[audio]
mute_during_restart = false
mute_fallback = true    # mute if a restart fails or the loop guard says no
mute_only = false       # never restart; just mute ads

[install]
method = "task"         # "task" | "startup-folder"
```

Logs and runtime state:

```text
%LOCALAPPDATA%\warpstream\
```

## Focus restoration

The daemon runs as a background Task Scheduler process, and Windows normally blocks
background processes from changing focus. WarpStream therefore verifies every focus change
and escalates through the standard workarounds: it first tries `SetForegroundWindow`, then
joins the foreground thread's input queue with `AttachThreadInput`, then briefly unlocks the
foreground lock with a synthetic ALT press, and finally falls back to `SwitchToThisWindow`.

Restoration is best-effort:

- If Spotify was in front before the ad, the new Spotify window is focused.
- If another app was in front, WarpStream restores that HWND before moving Spotify, again
  immediately after moving it, and once more after playback resumes if Spotify stole focus.
- If you switched to a different app during the restart, WarpStream leaves it alone.
- Spotify is returned to the virtual desktop it was on before the restart without
  switching the active desktop. On Windows 11 24H2+ (build 26100+) this uses the
  shell's undocumented cross-process virtual desktop interfaces; older builds, or a
  future Windows update that changes those interfaces, skip the move with a warning
  while the rest of the restart still runs. `warpstream doctor` reports whether the
  desktop can be read and whether the cross-process move is available.

Focus results are logged, so a failed restore is visible in
`%LOCALAPPDATA%\warpstream\warpstream.log` instead of failing silently.

## Limitations

- Detection is primarily title-based. Spotify has used both the literal
  `Advertisement` title and ad creatives such as `Listen to music, ad-free.`.
  `warpstream probe` is the diagnostic tool when a new format appears.
- The shape heuristic (`title_pattern_heuristic`) treats a playing window title with no
  `Artist - Track` separator as an ad. Unusual local files or podcasts can look like ads;
  disable it or add explicit `ad_titles`/`ad_artists` if that happens.
- Localized ad titles need to be added to `detection.ad_titles`.
- Podcast host-read ads may not change the window title and are not detected.
- Focus/window restoration is best-effort and can be affected by Windows security rules.
- Virtual-desktop restoration requires Windows 11 24H2+ and relies on undocumented
  shell COM interfaces. If a future update changes them, WarpStream logs a warning and
  leaves Spotify on the current desktop instead of breaking the restart.
- Microsoft Store and classic Spotify installs are both supported, but test both after a
  Spotify update.
- There is no Web API dependency, account linking, or network ad blocking.

## Uninstall

```powershell
.\scripts\uninstall.ps1
```

This stops the daemon, removes the autostart task, deletes the PATH shim, and removes
the shim's directory from your user PATH. It keeps `windows\.venv` and your configuration.

To remove config, state, logs, and the virtual environment as well:

```powershell
.\scripts\uninstall.ps1 -Purge
```

`warpstream uninstall` stops the daemon and removes the autostart entry, but leaves the
PATH shim in place; use the script above for a full cleanup.

## License and risk

[MIT](../LICENSE). Not affiliated with Spotify AB, WarpStream Labs, or Confluent.

Using WarpStream likely **violates Spotify's Terms of Service** for the ad-supported tier.
Read [`../LEGAL.md`](../LEGAL.md) before using it.
