# Contributing to WarpStream

Thanks for your interest. This project is early, so the best contributions are bug
reports with logs, platform testing, and focused pull requests.

## Development setup

### Linux

```bash
git clone https://github.com/aryanacumen/warpstream.git
cd warpstream/linux
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

### Windows (PowerShell)

```powershell
git clone https://github.com/aryanacumen/warpstream.git
cd warpstream\windows
py -3.12 -m venv .venv
.\.venv\Scripts\pip install -e ".[dev]"
```

Run the test suite from the platform folder:

```bash
.venv/bin/pytest        # Linux
```
```powershell
.\.venv\Scripts\python -m pytest   # Windows
```

Lint with `ruff check src tests` on either platform.

Run the daemon against the simulator (no real Spotify required):

```bash
# Terminal 1
.venv/bin/python -m warpstream simulate-ad

# Terminal 2
.venv/bin/python -m warpstream run --dry-run \
  --player-name org.mpris.MediaPlayer2.spotify.test
```

## Guidelines

- Linux keeps the core path dependency-light: `dbus-next` and the standard library.
- Windows uses `pywin32`, `psutil`, `pycaw`, and `winsdk`; keep them behind small adapter
  modules (`windows_api`, `smtc`, `audio`) so tests can inject fakes.
- Add a test for every detection or state-machine change.
- Never hard-code Spotify-specific assumptions without a config escape hatch.
- Log the raw metadata whenever detection fires; future-you will need it.
- `--dry-run` must never kill, launch, or move anything.
- Run `ruff` and `pytest` before opening a pull request.

## Commit style

Short imperative subjects, for example:

```
detect: match ad URLs without a track id
daemon: add per-break restart limit
wm: fall back to wmctrl when Window Calls is missing
```

## Platform ports

The repo is laid out so each port lives in a sibling folder:

```
linux/     # complete, paused
windows/   # active
browser/   # planned
```

Keep shared concepts (detection rules, state machine, config schema) aligned across
ports so the documentation stays coherent.
