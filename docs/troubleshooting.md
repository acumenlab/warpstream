# Troubleshooting

> This document describes the Linux implementation. Windows troubleshooting lives in
> [`../windows/README.md`](../windows/README.md).

## Start here

```bash
warpstream doctor
warpstream status
warpstream run --dry-run --verbose
```

Logs are written to `~/.local/state/warpstream/warpstream.log` by default.

## `doctor` says the MPRIS name is not running

Spotify is not running, or it is running in a different user session. Start Spotify and
run `doctor` again.

## `doctor` says the window backend is `noop`

No supported window manager was found.

- **GNOME Wayland:** install and enable the
  [Window Calls](https://github.com/ickyicky/window-calls) extension
  (`window-calls@domandoman.xyz`), then re-run `doctor`.
- **X11:** install `wmctrl` (and optionally `xdotool`).
- **Other Wayland compositors:** focus restoration is not available; ad skipping still
  works.

## Ads are detected but Spotify does not resume

Check the log for the `RESUME` state. Common causes:

- The launch command is wrong. Test it manually:
  `snap run spotify` / `flatpak run com.spotify.Client` / `spotify`.
- Spotify took longer than `spotify.startup_timeout_s` to start. Increase it in
  `config.toml`.
- MPRIS `Play` was sent before the player was ready. The daemon polls, but a very slow
  machine may need a larger timeout.

## The ad keeps playing after a restart

The fallback policy handles this. With the default `fallback = "next"`, WarpStream sends
MPRIS `Next` once. If that still does not clear the ad, it waits for the ad to finish
and logs the event.

If this happens every time, Spotify may have changed its behavior. Capture the raw
metadata (see below) and open an issue.

## Ads are not detected at all

Capture what Spotify is publishing during an ad:

```bash
# In one terminal
gdbus monitor --session --dest org.mpris.MediaPlayer2.spotify

# In another, when an ad starts
playerctl metadata --player=spotify
```

Look for `mpris:trackid` and `xesam:url`. If the format differs, add a pattern to
`config.toml`:

```toml
[detection]
ad_trackid_prefixes = ["/com/spotify/ad", "/your/new/prefix"]
ad_url_markers = ["/ad/", "/your-new-marker/"]
```

Enable `heuristics = true` only as a last resort; it can produce false positives.

## Focus is not restored

- Confirm the Window Calls extension is enabled and `doctor` reports `gnome`.
- If you changed workspace during the restart, WarpStream intentionally leaves focus
  alone.
- If the previously focused window was closed during the restart, there is nothing to
  focus.
- Check the log for `Workspace changed during restart` or `previous window is gone`.

## The daemon does not start on login

The default install uses a `systemd --user` service:

```bash
systemctl --user status warpstream.service
journalctl --user -u warpstream.service -n 100
```

If you installed the autostart fallback instead:

```bash
ls ~/.config/autostart/warpstream.desktop
cat ~/.local/state/warpstream/warpstream.log
```

## Spotify is restarted twice in a row

Two restarters are probably running. Stop the old prototype or a second copy:

```bash
pgrep -af 'warpstream|spotify-ad-monitor'
```

Only one daemon should watch a given Spotify instance.

## I want to test without real ads

```bash
# Terminal 1
warpstream simulate-ad --duration 5

# Terminal 2
warpstream run --dry-run --player-name org.mpris.MediaPlayer2.spotify.test
```

To test the real restart path without waiting for an ad, run Spotify, focus another
window, and use:

```bash
# Treat the current track as an ad: detection, restart, restore, Play, verify
warpstream test-ad

# Preview it without touching Spotify
warpstream test-ad --dry-run
```

`test-ad` starts playback if needed and exits non-zero if the restart or `Play` fails.
If you only want the restart sequence, use `warpstream run --force-restart --duration 30`.

## Reporting a bug

Include:

- `warpstream doctor` output
- the relevant log lines around the ad
- your distribution, desktop, and session type (`echo $XDG_SESSION_TYPE`)
- your Spotify install method and version
