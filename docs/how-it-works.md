# How WarpStream works

> This document describes the Linux implementation. Windows internals live in
> [`../windows/README.md`](../windows/README.md).

## The signal: MPRIS metadata

Spotify's Linux desktop client implements [MPRIS](https://specifications.freedesktop.org/mpris-spec/latest/),
the standard D-Bus interface for media players. Any user process can read what is
playing without touching Spotify's audio pipeline.

Normal track:

```
mpris:trackid   /com/spotify/track/4Cf79mYekC12YWNw13Va8r
xesam:url       https://open.spotify.com/track/4Cf79mYekC12YWNw13Va8r
xesam:title     Song title
xesam:artist    ["Artist"]
```

Advertisement:

```
mpris:trackid   /com/spotify/ad/5fd0e8157e2048188f93c6c8a41c915b
xesam:url       https://open.spotify.com/ad/5fd0e8157e2048188f93c6c8a41c915b
xesam:title     Advertisement
xesam:artist    ["Spotify"]
```

WarpStream matches the track id prefix and the URL marker. Either one is enough, so a
change to one field does not silently break detection. The optional heuristics
(artist/title/length) are off by default.

## Detection

The daemon subscribes to `PropertiesChanged` on
`org.mpris.MediaPlayer2.Player`. Spotify emits it when the metadata or playback status
changes, so detection normally happens within milliseconds. A one-second poll runs as
a safety net for missed signals.

Detection only fires when `PlaybackStatus == "Playing"`. A paused ad is left alone.

## The restart

Closing and reopening Spotify discards the current ad break; on relaunch, playback
resumes with the next track rather than replaying the ad. WarpStream automates that
sequence:

1. **Snapshot** the focused window, Spotify's window and workspace, and the current
   workspace.
2. **Quit** Spotify: MPRIS `Quit`, then `SIGTERM`, then `SIGKILL` if needed.
3. **Launch** Spotify with the configured command.
4. **Restore** the window: move it back to its original workspace and re-apply
   minimized/maximized/sticky state.
5. **Resume** with an explicit MPRIS `Play`. Focus is restored last, after playback
   is ready, so a still-starting Spotify window cannot steal it back.
6. **Verify** that the metadata is no longer an ad. If it is, apply the fallback
   policy (`Next`, wait, or log only). If Spotify resumed the song that was playing
   before the ad, WarpStream sends `Next` so it does not replay it.

The fixed `sleep 2` from early prototypes is gone. The daemon polls for the new window
and the MPRIS name owner, then for `PlaybackStatus`, so it adapts to slow snap cold
starts instead of guessing.

## Focus and workspace restoration

On GNOME Wayland, normal processes cannot focus arbitrary windows. WarpStream uses the
[Window Calls](https://github.com/ickyicky/window-calls) extension, which exposes
`List`, `Details`, `Activate`, and `MoveToWorkspace` over D-Bus. That covers native
Wayland windows as well as XWayland ones.

If the extension is missing, WarpStream falls back to `wmctrl`, which only sees
X11/XWayland windows, and finally to a no-op backend. Ads are still skipped in every
case; only the focus polish is lost.

The daemon deliberately **does not** switch your active workspace. `MoveToWorkspace`
moves Spotify without activating the target desktop. If you change workspaces during
the two-second restart, the daemon leaves your focus alone.

## Why this is not an ad blocker

WarpStream does not decrypt, download, filter, or modify audio. It reads metadata that
Spotify already publishes and restarts the application, exactly as a user could. See
[`../LEGAL.md`](../LEGAL.md) for the Terms of Service implications.
