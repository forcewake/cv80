"""Render and validate printable JPEGs, calibration charts and their recipes."""

import contextlib
import fcntl
import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

import cv80_profiles as profiles
from cv80_protocol import MAX_JPEG_SIZE

from . import CLIError, macos

SHEET_PRESETS = ("photo", "standard", "bw")
PHOTO_PRESETS = (*SHEET_PRESETS, "compare")
SHEET_INPUTS = {"diptych": 2, "qr": 1, "qr-test": 0}


def validate_paths(sources, destination):
    for source in sources:
        if not source.is_file():
            raise CLIError("Input image is missing or is not a regular file: " + str(source))
        if destination.exists() and source.samefile(destination):
            raise CLIError("Choose a different output path to keep the source image.")
    if destination.is_symlink() or (destination.exists() and not destination.is_file()):
        raise CLIError("Choose a regular file as the output path: " + str(destination))
    if not destination.parent.is_dir():
        raise CLIError("Output directory does not exist: " + str(destination.parent))


def image_tool(arguments, pack, fit, focus):
    tool = macos.native_tool("platform/image/prepare.swift")
    with tempfile.TemporaryDirectory(prefix="cv80-render-") as temp:
        args = [tool, *arguments]
        if pack is not None:
            path = Path(temp) / "profile.json"
            path.write_bytes(profiles.encoded(pack))
            args.extend(["--profile", path])
        if fit:
            args.extend(["--fit", fit])
        if focus is not None:
            args.extend(["--focus", focus])
        if subprocess.run(args, timeout=90).returncode:
            raise CLIError("Could not prepare the photo.")


@contextlib.contextmanager
def render_destination(output, recipe_path, sources, *, preset, pack, layout):
    """Stage a JPEG and its matching recipe together when the caller requested both."""
    validate_paths(sources, output)
    if recipe_path is None:
        yield output
        return
    validate_paths(sources, recipe_path)
    if recipe_path.resolve() == output.resolve() or (
        recipe_path.exists() and output.exists() and recipe_path.samefile(output)
    ):
        raise CLIError("The JPEG and its JSON recipe need different output files.")

    with (
        tempfile.TemporaryDirectory(dir=output.parent) as image_dir,
        tempfile.TemporaryDirectory(dir=recipe_path.parent) as recipe_dir,
    ):
        jpeg = Path(image_dir) / "preview.jpg"
        yield jpeg
        recipe = {
            "version": 1,
            "sha256": hashlib.sha256(jpeg.read_bytes()).hexdigest(),
            "preset": preset,
            "profile": pack,
            "layout": layout,
        }
        metadata = Path(recipe_dir) / "recipe.json"
        metadata.write_bytes(profiles.encoded(recipe))
        metadata.chmod(0o600)
        # Concurrent renders targeting the same pair must publish in the same order.
        # Readers holding an older JPEG still check it against the recipe's digest.
        directory = os.open(output.parent, os.O_RDONLY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            os.replace(jpeg, output)
            os.replace(metadata, recipe_path)
        finally:
            os.close(directory)


def prepare(source, destination, preset="photo", *, pack=None, fit=None, focus=None, recipe=None):
    with render_destination(
        destination, recipe, [source], preset=preset, pack=pack, layout="photo"
    ) as output:
        image_tool([source.absolute(), output.absolute(), preset], pack, fit, focus)


def prepared_settings(path, jpeg):
    if path is None:
        return "prepared", None
    recipe = profiles.read_json(path)
    if (
        not isinstance(recipe, dict)
        or recipe.get("version") != 1
        or recipe.get("preset") not in PHOTO_PRESETS
        or recipe.get("sha256") != hashlib.sha256(jpeg).hexdigest()
    ):
        raise CLIError("Recipe does not match this prepared JPEG.")
    pack = recipe.get("profile")
    return recipe["preset"], profiles.validate(pack) if pack is not None else None


def sheet(args):
    needed = SHEET_INPUTS[args.layout]
    if len(args.images) != needed:
        raise CLIError(f"{args.layout} requires {needed} input images after the output file.")
    if args.layout in ("qr", "qr-test") and not args.url:
        raise CLIError("Supply the web address with --url.")
    if args.layout == "diptych" and args.url:
        raise CLIError("--url is for QR cards and QR size tests.")
    sizing_proof = args.layout == "qr-test"
    if sizing_proof and any(
        value is not None for value in (args.preset, args.profile, args.fit, args.focus, args.caption)
    ):
        raise CLIError("QR sizing tests accept only the output file and --url.")
    preset = "standard" if sizing_proof else args.preset or "photo"
    pack = None if sizing_proof else profiles.selected(args.profile)
    with render_destination(
        args.output, args.recipe, args.images, preset=preset, pack=pack, layout=args.layout
    ) as output:
        argv = ["--sheet", args.layout, output, *args.images]
        if not sizing_proof:
            argv.extend(["--preset", preset])
        if args.url:
            argv.extend(["--url", args.url])
        if args.caption:
            argv.extend(["--caption", args.caption])
        image_tool(argv, pack, args.fit, args.focus)


def render_chart(spec):
    if spec["zone"] == "bw":
        source = macos.ROOT / "examples/bw-calibration.jpg"
        pack = dict(spec["base"], saturation=100)
        if not any(any(offsets) for offsets in pack["color"].values()):
            return source.read_bytes()
        with tempfile.TemporaryDirectory(prefix="cv80-bw-chart-") as temp:
            target = Path(temp) / "chart.jpg"
            prepare(source, target, "standard", pack=pack)
            return target.read_bytes()
    result = subprocess.run(
        [macos.native_tool("platform/calibration/chart.swift")],
        input=profiles.encoded(spec),
        stdout=subprocess.PIPE,
        check=False,
        timeout=60,
    )
    if result.returncode or not result.stdout.startswith(b"\xff\xd8"):
        raise CLIError("Could not render the color chart.")
    return result.stdout


def read_prepared(source):
    if not source.is_file():
        raise CLIError("Input image is missing or is not a regular file: " + str(source))
    with source.open("rb") as stream:
        jpeg = stream.read(MAX_JPEG_SIZE + 1)
    if len(jpeg) > MAX_JPEG_SIZE:
        raise CLIError(f"Prepared JPEG exceeds the {MAX_JPEG_SIZE:,}-byte limit.")
    tool = macos.native_tool("platform/image/prepare.swift")
    result = subprocess.run([tool, "--validate-prepared"], input=jpeg, stderr=subprocess.PIPE, timeout=90)
    if result.returncode:
        raise CLIError(
            result.stderr.decode(errors="replace").strip() or "Could not validate the prepared JPEG."
        )
    return jpeg
