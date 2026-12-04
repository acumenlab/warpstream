"""Command-line interface."""

from __future__ import annotations

import argparse
import asyncio
import shutil
import sys
from pathlib import Path

from dbus_next import BusType, Message
from dbus_next.aio import MessageBus

from . import __version__
from .config import DEFAULT_CONFIG_PATH, EXAMPLE_CONFIG, Config, ConfigError, load_config
from .detect import is_ad, normalize_metadata
from .install import install, uninstall
from .log import setup_logging
from .mpris import PLAYER_IFACE, PLAYER_PATH
from .simulate import run_simulator
from .wm import create_backend

DEFAULT_PLAYER = "org.mpris.MediaPlayer2.spotify"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="warpstream",
        description="Skip Spotify ads by restarting playback.",
    )
    parser.add_argument(
        "--version", action="version", version=f"warpstream {__version__}"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Run the ad-skipping daemon")
    run.add_argument("--dry-run", action="store_true", help="Log actions without doing them")
    run.add_argument("--config", type=Path, default=None, help="Path to config.toml")
    run.add_argument("--player-name", default=DEFAULT_PLAYER, help="MPRIS bus name to watch")
    run.add_argument(
        "--duration",
        type=float,
        default=0.0,
        help="Stop after N seconds (0 = forever)",
    )
    run.add_argument(
        "--force-restart",
        action="store_true",
        help="Run the restart sequence once on startup (for testing)",
    )
    run.add_argument("--verbose", action="store_true", help="Enable debug logging")

    doctor = sub.add_parser("doctor", help="Check the environment")
    doctor.add_argument("--config", type=Path, default=None, help="Path to config.toml")
    doctor.add_argument("--player-name", default=DEFAULT_PLAYER, help="MPRIS bus name to check")

    status = sub.add_parser("status", help="Show what Spotify is currently reporting")
    status.add_argument("--player-name", default=DEFAULT_PLAYER, help="MPRIS bus name to query")

    simulate = sub.add_parser("simulate-ad", help="Publish fake MPRIS metadata")
    simulate.add_argument(
        "--player-name",
        default="org.mpris.MediaPlayer2.spotify.test",
        help="Test bus name to publish",
    )
    simulate.add_argument("--duration", type=float, default=5.0, help="Ad length in seconds")
    simulate.add_argument(
        "--track-duration",
        type=float,
        default=1.5,
        help="Track length in seconds",
    )
    simulate.add_argument("--cycles", type=int, default=1, help="Number of track/ad cycles")

    ad_test = sub.add_parser(
        "test-ad",
        help="Treat the current Spotify track as an ad and run one restart",
    )
    ad_test.add_argument(
        "--dry-run", action="store_true", help="Log actions without doing them"
    )
    ad_test.add_argument("--config", type=Path, default=None, help="Path to config.toml")
    ad_test.add_argument(
        "--player-name", default=DEFAULT_PLAYER, help="MPRIS bus name to test"
    )
    ad_test.add_argument(
        "--timeout", type=float, default=60.0, help="Give up after N seconds"
    )
    ad_test.add_argument("--verbose", action="store_true", help="Enable debug logging")

    install = sub.add_parser(
        "install", help="Install the systemd user service (default)"
    )
    install.add_argument(
        "--autostart",
        action="store_true",
        help="Use a desktop autostart entry instead of systemd",
    )
    install.add_argument("--config", type=Path, default=None, help="Path to config.toml")

    remove = sub.add_parser("uninstall", help="Stop and remove the service/autostart entry")
    remove.add_argument("--purge", action="store_true", help="Also remove config and logs")

    config = sub.add_parser("config", help="Print an example configuration")
    config.add_argument("--path", action="store_true", help="Print the default config path")

    return parser


def _load(args) -> Config:
    try:
        return load_config(getattr(args, "config", None))
    except ConfigError as exc:
        print(f"warpstream: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc


def _cmd_run(args) -> int:
    config = _load(args)
    if args.verbose:
        config.logging.level = "debug"
    setup_logging(config.logging.level, config.logging.file)

    from .daemon import Daemon

    daemon = Daemon(
        config,
        dry_run=args.dry_run,
        player_name=args.player_name,
    )
    try:
        asyncio.run(
            daemon.run(duration=args.duration, force_restart=args.force_restart)
        )
    except KeyboardInterrupt:
        return 130
    return 0


async def _doctor_checks(config: Config, player_name: str) -> list[tuple[str, bool, str]]:
    checks: list[tuple[str, bool, str]] = []

    checks.append(
        (
            "Python >= 3.11",
            sys.version_info >= (3, 11),
            sys.version.split()[0],
        )
    )

    try:
        import dbus_next  # noqa: F401

        checks.append(("dbus-next", True, "installed"))
    except Exception as exc:  # noqa: BLE001
        checks.append(("dbus-next", False, str(exc)))

    try:
        bus = await MessageBus(bus_type=BusType.SESSION).connect()
    except Exception as exc:  # noqa: BLE001
        checks.append(("Session bus", False, str(exc)))
        return checks

    try:
        try:
            reply = await bus.call(
                Message(
                    destination="org.freedesktop.DBus",
                    path="/org/freedesktop/DBus",
                    interface="org.freedesktop.DBus",
                    member="NameHasOwner",
                    signature="s",
                    body=[player_name],
                )
            )
            owned = bool(reply.body[0]) if reply.body else False
            checks.append(
                (
                    f"MPRIS {player_name}",
                    owned,
                    "owned" if owned else "not running (start Spotify)",
                )
            )
        except Exception as exc:  # noqa: BLE001
            checks.append((f"MPRIS {player_name}", False, str(exc)))

        command = config.spotify.launch_command
        executable = shutil.which(command[0]) if command else None
        checks.append(
            (
                "Spotify launch command",
                executable is not None,
                " ".join(command) if command else "(empty)",
            )
        )

        backend = None
        try:
            backend = await create_backend(config.restore.backend, bus)
            checks.append(("Window backend", backend.name != "noop", backend.name))
        except Exception as exc:  # noqa: BLE001
            checks.append(("Window backend", False, str(exc)))
        finally:
            if backend is not None:
                await backend.shutdown()
    finally:
        # Let pending AddMatch replies arrive before disconnecting; dbus-next logs
        # noisy errors otherwise.
        await asyncio.sleep(0.05)
        bus.disconnect()

    return checks


def _cmd_doctor(args) -> int:
    config = _load(args)
    checks = asyncio.run(_doctor_checks(config, args.player_name))

    width = max(len(name) for name, _, _ in checks) + 2
    failed = 0
    for name, ok, detail in checks:
        marker = "PASS" if ok else "FAIL"
        if not ok:
            failed += 1
        print(f"[{marker}] {name:<{width}} {detail}")

    print()
    if failed:
        print(f"{failed} check(s) failed.")
        return 1
    print("All checks passed.")
    print()
    print("Note: the window backend above belongs to this shell process. The systemd")
    print("service may have started earlier; check the backend it is using with:")
    print("  journalctl --user -u warpstream.service | grep 'Window backend'")
    return 0


async def _status(player_name: str) -> int:
    bus = await MessageBus(bus_type=BusType.SESSION).connect()
    try:
        introspection = await bus.introspect(player_name, PLAYER_PATH)
        obj = bus.get_proxy_object(player_name, PLAYER_PATH, introspection)
        iface = obj.get_interface(PLAYER_IFACE)
        metadata = normalize_metadata(await iface.get_metadata())
        status = await iface.get_playback_status()
    except Exception as exc:  # noqa: BLE001
        print(f"Could not read {player_name}: {exc}", file=sys.stderr)
        return 1
    finally:
        await asyncio.sleep(0.05)
        bus.disconnect()

    artists = metadata.get("xesam:artist") or []
    if isinstance(artists, str):
        artists = [artists]

    print(f"Status:  {status}")
    print(f"Title:   {metadata.get('xesam:title', '')}")
    print(f"Artist:  {', '.join(str(a) for a in artists)}")
    print(f"URL:     {metadata.get('xesam:url', '')}")
    print(f"Track ID:{metadata.get('mpris:trackid', '')}")
    print(f"Ad:      {'yes' if is_ad(metadata) else 'no'}")
    return 0


def _cmd_status(args) -> int:
    return asyncio.run(_status(args.player_name))


def _cmd_simulate(args) -> int:
    setup_logging("info", None)
    try:
        asyncio.run(
            run_simulator(
                args.player_name,
                ad_duration=args.duration,
                track_duration=args.track_duration,
                cycles=args.cycles,
            )
        )
    except KeyboardInterrupt:
        return 130
    return 0


def _cmd_test_ad(args) -> int:
    config = _load(args)
    if args.verbose:
        config.logging.level = "debug"
    setup_logging(config.logging.level, config.logging.file)

    from .daemon import Daemon

    daemon = Daemon(
        config,
        dry_run=args.dry_run,
        player_name=args.player_name,
    )
    try:
        ok = asyncio.run(daemon.run_ad_test(timeout=args.timeout))
    except KeyboardInterrupt:
        return 130
    return 0 if ok else 1


def _cmd_install(args) -> int:
    setup_logging("info", None)
    _load(args)
    method = install("autostart" if args.autostart else "systemd")
    if method == "systemd":
        print("Installed the systemd user service.")
        print("Check it with: systemctl --user status warpstream.service")
    else:
        print("Installed the desktop autostart entry.")
    print("Run `warpstream doctor` to verify the setup.")
    return 0


def _cmd_uninstall(args) -> int:
    setup_logging("info", None)
    uninstall(purge=args.purge)
    print("Uninstalled.")
    return 0


def _cmd_config(args) -> int:
    if args.path:
        print(DEFAULT_CONFIG_PATH)
    else:
        print(EXAMPLE_CONFIG, end="")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    handlers = {
        "run": _cmd_run,
        "doctor": _cmd_doctor,
        "status": _cmd_status,
        "simulate-ad": _cmd_simulate,
        "test-ad": _cmd_test_ad,
        "install": _cmd_install,
        "uninstall": _cmd_uninstall,
        "config": _cmd_config,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
