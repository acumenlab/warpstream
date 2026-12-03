# Compatibility

> This document describes the Linux implementation. Windows requirements live in
> [`../windows/README.md`](../windows/README.md).

## Desktop environments

| Environment | Ad skipping | Focus/workspace restore | Notes |
|---|---|---|---|
| GNOME 45–50, Wayland | Yes | Yes, with Window Calls | Recommended setup |
| GNOME 45–50, X11 | Yes | Yes, with `wmctrl`/`xdotool` | Native X11 windows |
| KDE Plasma, X11 | Yes | Partial, with `wmctrl` | KWin may need EWMH support |
| KDE Plasma, Wayland | Yes | No | No generic window-control protocol |
| Sway / wlroots | Yes | No | Core path only |
| Other Wayland compositors | Yes | No | Core path only |

"Ad skipping" only needs MPRIS and the ability to restart Spotify. Focus restoration is
the part that depends on the window manager.

## Spotify install methods

| Method | `launch_command` | Notes |
|---|---|---|
| Snap | `["snap", "run", "spotify"]` | Default; tested on Ubuntu |
| Flatpak | `["flatpak", "run", "com.spotify.Client"]` | Works; flatpak must be installed |
| Native package | `["spotify"]` | Depends on the distribution package |
| Custom | any argv list | Must start the Spotify desktop client |

The daemon finds the main Spotify process by scanning `/proc` for the executable ending
in `/spotify`, excluding Chromium helper processes (`--type=...`). This works across
snap, flatpak, and native installs.

## GNOME Window Calls

The extension is available at
[github.com/ickyicky/window-calls](https://github.com/ickyicky/window-calls) and on
[extensions.gnome.org](https://extensions.gnome.org/extension/4724/window-calls/).

After installing it, verify:

```bash
warpstream doctor
```

The window backend line should say `gnome`. If it says `noop`, the extension is not
enabled or the session has not picked it up.

The extension exports its interface on gnome-shell's unique D-Bus name, not a
well-known name. WarpStream resolves it through `GetNameOwner("org.gnome.Shell")`.

## Audio servers

`mute_during_restart` uses `pactl` and only works with PulseAudio or PipeWire's
PulseAudio compatibility layer. It is optional and off by default.

## Python

- 3.11, 3.12: tested in CI
- 3.13, 3.14: expected to work; `dbus-next` is pure Python
