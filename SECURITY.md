# Security Policy

## Reporting a vulnerability

Please open a private security advisory on GitHub, or email the maintainer listed in
the repository profile. Do not open a public issue for a vulnerability.

Include:

- WarpStream version and install method
- Your distribution, desktop environment, and session type (Wayland/X11)
- Steps to reproduce
- Relevant log lines (redact tokens, usernames, and file paths if needed)

## Scope and threat model

WarpStream runs as your user and can:

- read public MPRIS metadata from your session bus
- signal and relaunch the Spotify process
- ask the Window Calls GNOME extension to list, focus, and move windows
- write to `~/.config/warpstream/` and `~/.local/state/warpstream/`

It does not run as root, does not open network ports, and does not send your data
anywhere.

The Window Calls extension exposes window control to any process on your session bus.
That is the extension's design, not something WarpStream adds. If you do not want that
capability, run with `backend = "noop"` or use the X11 backend.

## Supported versions

Only the latest release receives security fixes during early development.
