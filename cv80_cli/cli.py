"""Print one photograph on a paired Huawei CV80 from macOS."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import cv80_profiles as profiles
import cv80_protocol
from cv80_jobs import STAGES, JournalError, read_history, record_job

from . import CLIError, macos, rendering


def bluetooth_address(value):
    normalized = value.replace("-", ":").upper()
    if not re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", normalized):
        raise argparse.ArgumentTypeError("expected a Bluetooth address such as 01:23:45:67:89:AB")
    return normalized


def add_render_options(cmd, presets=None):
    if presets:
        cmd.add_argument("--preset", choices=presets, help="image processing preset (default: photo)")
    cmd.add_argument("--profile", metavar="PACK", help="paper pack name; 'none' bypasses the active pack")
    cmd.add_argument(
        "--fit", choices=("fill", "contain"), help="fill the frame or preserve the full image on white"
    )
    cmd.add_argument("--focus", metavar="X,Y", help="crop position from 0,0 (top left) to 1,1 (bottom right)")
    cmd.add_argument(
        "--recipe", type=Path, help="save a JSON recipe, or read it when printing with --prepared"
    )


def submit_print(args, parser):
    if args.prepared:
        if any(value is not None for value in (args.fit, args.focus, args.profile)):
            parser.error("--prepared sends exact bytes. Choose --profile, --fit and --focus when preparing.")
        jpeg = rendering.read_prepared(args.image)
        preset, pack = rendering.prepared_settings(args.recipe, jpeg)
    else:
        if args.recipe:
            parser.error("Use --recipe with 'prepare', 'sheet', or 'print --prepared'.")
        preset = args.preset or "photo"
        pack = profiles.selected(args.profile)
        with tempfile.TemporaryDirectory(prefix="cv80-job-") as temp:
            output = Path(temp) / "photo.jpg"
            rendering.prepare(args.image, output, preset, pack=pack, fit=args.fit, focus=args.focus)
            jpeg = output.read_bytes()

    with record_job(
        jpeg, preset=preset, profile=pack["name"] if pack else None, profile_settings=pack
    ) as job:
        with macos.session(macos.select_address(args.address)) as link:
            cv80_protocol.print_photo(
                link, jpeg, progress=lambda msg: print(msg, file=sys.stderr), on_event=job.event
            )
            if args.measure:
                try:
                    job.save_measurement(cv80_protocol.status(link, details=True))
                except (OSError, EOFError, cv80_protocol.ProtocolError, JournalError) as exc:
                    print(f"Print confirmed. Optional measurement unavailable: {exc}", file=sys.stderr)
    print("CV80 reported that printing finished.")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    devices = sub.add_parser("devices", help="list nearby or paired printers as JSON")
    devices.add_argument("--scan", action="store_true", help="also discover nearby printers")
    devices.add_argument(
        "--refresh", action="store_true", help="refresh Bluetooth services for paired printers"
    )
    devices.add_argument(
        "--all", action="store_true", help="include other device names (e.g. a renamed printer)"
    )
    preview = sub.add_parser("prepare", help="prepare a preview JPEG without Bluetooth")
    preview.add_argument("image", type=Path)
    preview.add_argument("output", type=Path)
    add_render_options(preview, rendering.PHOTO_PRESETS)
    cards = sub.add_parser("sheet", help="prepare a two-photo sheet, linked photo card, or QR size test")
    cards.add_argument("layout", choices=rendering.SHEET_INPUTS)
    cards.add_argument("output", type=Path)
    cards.add_argument("images", nargs="*", type=Path)
    cards.add_argument("--caption")
    cards.add_argument("--url")
    add_render_options(cards, rendering.SHEET_PRESETS)
    profiles.add_parser(sub)
    status = sub.add_parser("status", help="query the printer without submitting a job")
    status.add_argument("--details", action="store_true", help="include supported firmware telemetry")
    photo = sub.add_parser("print", help="print one copy")
    photo.add_argument("image", type=Path)
    photo.add_argument(
        "--measure", action="store_true", help="record post-print temperature and sheet count when supported"
    )
    mode = photo.add_mutually_exclusive_group()
    mode.add_argument(
        "--prepared", action="store_true", help="validate and send a print-size JPEG byte-for-byte"
    )
    mode.add_argument("--preset", choices=rendering.PHOTO_PRESETS)
    add_render_options(photo)
    for command in (status, photo):
        command.add_argument(
            "--address", type=bluetooth_address, help="paired printer's Classic Bluetooth address"
        )
    history = sub.add_parser("history", help="show local print receipts as JSON")
    history.add_argument("--limit", type=int, default=20)
    history.add_argument("--outcome", choices=STAGES)
    finder = sub.add_parser("finder", help="open the macOS preview window")
    finder.add_argument("images", nargs="*", type=Path)
    sub.add_parser("finder-install", help="install Preview on CV80 in Finder Quick Actions for this user")
    return parser


def print_json(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "devices":
        if args.all and args.refresh:
            parser.error("--refresh requires the printer name filter. Remove --all.")
        flags = [flag for flag in ("--scan", "--refresh", "--all") if getattr(args, flag[2:])]
        print_json(macos.list_devices(*flags))
    elif args.command == "profile":
        print_json(profiles.run(args, rendering.render_chart))
    elif args.command == "sheet":
        rendering.sheet(args)
    elif args.command == "prepare":
        preset = args.preset or "photo"
        pack = profiles.selected(args.profile)
        rendering.prepare(
            args.image, args.output, preset, pack=pack, fit=args.fit, focus=args.focus, recipe=args.recipe
        )
    elif args.command == "status":
        with macos.session(macos.select_address(args.address)) as link:
            print_json(cv80_protocol.status(link, details=args.details))
    elif args.command == "history":
        print_json(read_history(limit=args.limit, outcome=args.outcome))
    elif args.command == "finder-install":
        from cv80_finder import install

        if sys.platform != "darwin":
            raise CLIError("Finder requires macOS.")
        print(install(macos.ROOT / "cv80"))
    elif args.command == "finder":
        if len(args.images) > 2:
            raise CLIError("Choose one or two photos in Finder.")
        helper = macos.native_tool("platform/finder/preview.swift")
        env = {**os.environ, "CV80_FINDER_PYTHON": sys.executable}
        raise SystemExit(subprocess.run([helper, macos.ROOT / "cv80", *args.images], env=env).returncode)
    elif args.command == "print":
        submit_print(args, parser)


def entrypoint():
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("Interrupted. Check the printer before sending the same photo again.")
    except (
        CLIError,
        OSError,
        EOFError,
        cv80_protocol.ProtocolError,
        profiles.ProfileError,
        JournalError,
        subprocess.TimeoutExpired,
    ) as exc:
        sys.exit(str(exc))
