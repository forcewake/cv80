"""Named local paper-pack profiles and reproducible two-axis calibration sheets."""

import argparse
import contextlib
import copy
import json
import math
import os
import stat
import struct
import tempfile
from pathlib import Path

from cv80_protocol import MAX_JPEG_SIZE

ZONES = ("shadows", "midtones", "highlights")
CHART_ZONES = (*ZONES, "color", "bw")
CELLS = tuple(row + column for row in "ABC" for column in "123")
ANCHORS = (0, 64, 128, 220, 255)
CHART_TAG = b"cv80:paper-chart:v1\n"


class ProfileError(ValueError):
    pass


def valid_name(name):
    if (
        not isinstance(name, str)
        or not 1 <= len(name) <= 80
        or not name.isprintable()
        or name.strip() != name
        or name.lower() == "none"
    ):
        raise ProfileError(
            "Use a printable pack name of 1–80 characters, without surrounding spaces. 'none' is reserved."
        )
    return name


def vector(value):
    if (
        not isinstance(value, list)
        or len(value) != 3
        or not all(type(v) is int and -32 <= v <= 32 for v in value)
    ):
        raise ProfileError("Each RGB offset must contain three integers between -32 and 32.")
    return value


def validate(profile):
    if (
        not isinstance(profile, dict)
        or set(profile) - {"saturation"} != {"version", "name", "color", "bw_cell"}
        or type(profile["version"]) is not int
        or profile["version"] != 1
    ):
        raise ProfileError("Expected a version 1 CV80 paper profile.")
    valid_name(profile["name"])
    if not isinstance(profile["color"], dict) or set(profile["color"]) != set(ZONES):
        raise ProfileError("Expected shadows, midtones and highlights in color.")
    for zone in ZONES:
        vector(profile["color"][zone])
    sat = profile.get("saturation", 100)
    if type(sat) is not int or not 60 <= sat <= 140:
        raise ProfileError("Saturation must be an integer from 60 to 140 percent.")
    if profile["bw_cell"] not in CELLS:
        raise ProfileError("The B&W cell must be A1 through C3.")
    return profile


def neutral(name):
    return validate(
        {"version": 1, "name": name, "color": {z: [0, 0, 0] for z in ZONES}, "saturation": 100, "bw_cell": "A1"}
    )


def directory():
    return Path(os.environ.get("CV80_PROFILE_DIR", Path.home() / "Library/Application Support/cv80/profiles"))


@contextlib.contextmanager
def regular_input(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ProfileError(f"Expected a regular file: {path.name}")
        yield stream


def read_json(path, max_bytes=2_000_000):
    try:
        with regular_input(path) as stream:
            raw = stream.read() if max_bytes is None else stream.read(max_bytes + 1)
        if max_bytes is not None and len(raw) > max_bytes:
            raise ProfileError("JSON file is too large.")
        return json.loads(raw)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ProfileError(f"Invalid JSON in {path.name}: {exc}") from exc


def state():
    path = directory() / "packs.json"
    try:
        data = read_json(path, max_bytes=None)
    except FileNotFoundError:
        return {"version": 1, "active": None, "packs": {}}
    if (
        not isinstance(data, dict)
        or data.get("version") != 1
        or not isinstance(data.get("packs"), dict)
        or "active" not in data
        or (
            data["active"] is not None
            and (not isinstance(data["active"], str) or data["active"] not in data["packs"])
        )
    ):
        raise ProfileError("Invalid paper-pack registry.")
    for name, pack in data["packs"].items():
        if name != validate(pack)["name"]:
            raise ProfileError("Pack name does not match its registry entry.")
    return data


def atomic_write(path, contents, *, replace=True):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp_path = Path(tmp.name)
        try:
            tmp.write(contents)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            temp_path.unlink(missing_ok=True)
            raise
    try:
        if replace:
            os.replace(temp_path, path)
        else:
            os.link(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def encoded(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()


@contextlib.contextmanager
def edit():
    import fcntl

    root = directory()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (root / "packs.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        data = state()
        yield data
        atomic_write(root / "packs.json", encoded(data))


def lookup(data, name):
    if name not in data["packs"]:
        raise ProfileError(f"Unknown paper pack '{name}'. Run 'cv80 profile list'.")
    return data["packs"][name]


def selected(name=None):
    if name == "none":
        return None
    data = state()
    name = data["active"] if name is None else name
    return None if name is None else lookup(data, name)


def list_packs():
    data = state()
    return {"active": data["active"], "packs": sorted(data["packs"])}


def rgb_arg(s):
    try:
        return vector([int(v) for v in s.split(",")])
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Use three signed offsets, e.g. --midtones=4,0,-12 (range -32..32)."
        ) from exc


def step_arg(s):
    value = int(s)
    if not 1 <= value <= 16:
        raise argparse.ArgumentTypeError("Use a step from 1 to 16.")
    return value


def candidate(base, zone, step, cell):
    p = copy.deepcopy(base)
    if zone == "bw":
        p["bw_cell"] = cell
        return p
    # Column adjusts red vs blue, row adjusts green vs magenta.
    warmth = (int(cell[1]) - 2) * step
    green = ("ABC".index(cell[0]) - 1) * step
    if zone == "color":
        p["saturation"] = max(60, min(140, base.get("saturation", 100) + 2 * warmth))
        zone, delta = "midtones", (green, green, green)
    else:
        delta = (warmth - green, green, -warmth - green)
    p["color"][zone] = [max(-32, min(32, a + b)) for a, b in zip(base["color"][zone], delta)]
    return p


def corrected(rgb, pack):
    y = math.floor(sum(c * k for c, k in zip(rgb, (0.2126, 0.7152, 0.0722))) + 0.5)
    if pack.get("saturation", 100) != 100:
        rgb = [max(0, min(255, math.floor(y + (v - y) * pack["saturation"] / 100 + 0.5))) for v in rgb]
        y = math.floor(sum(c * k for c, k in zip(rgb, (0.2126, 0.7152, 0.0722))) + 0.5)
    i = next(i for i in range(1, 5) if y <= ANCHORS[i])
    t = (y - ANCHORS[i - 1]) / (ANCHORS[i] - ANCHORS[i - 1])
    weight = t * t * (3 - 2 * t)
    offsets = [[0] * 3] + [pack["color"][z] for z in ZONES] + [[0] * 3]
    return [
        max(0, min(255, math.floor(c + (1 - weight) * a + weight * b + 0.5)))
        for c, a, b in zip(rgb, offsets[i - 1], offsets[i])
    ]


def chart_tiles(base, zone, step):
    g = 128 if zone == "color" else ANCHORS[ZONES.index(zone) + 1]
    palette = [[v] * 3 for v in (g - 24, g - 12, g, g + 12, g + 24)]
    # Muted red, skin, foliage, sky and violet at this tonal range.
    for red, green, blue in ((32, -9, -6), (29, -4, -24), (-17, 9, -24), (-25, 4, 27), (15, -8, 26)):
        palette.append([max(0, min(255, g + v)) for v in (red, green, blue)])
    if zone == "color":
        palette[5:] = [[207, 58, 72], [213, 148, 103], [70, 150, 73], [71, 141, 209], [168, 98, 183]]
    tiles = []
    for cell in CELLS:
        pack = candidate(base, zone, step, cell)
        tiles.append({"id": cell, "rgb": [corrected(pixel, pack) for pixel in palette]})
    return tiles


def chart_metadata(jpeg, recipe):
    payload = CHART_TAG + encoded(recipe)
    return jpeg[:2] + b"\xff\xfe" + struct.pack(">H", len(payload) + 2) + payload + jpeg[2:]


def load_chart(path):
    with regular_input(path) as stream:
        if stream.read(4) != b"\xff\xd8\xff\xfe":
            raise ProfileError("Choose the original chart JPEG created by 'profile chart'.")
        length_bytes = stream.read(2)
        length = int.from_bytes(length_bytes, "big")
        if len(length_bytes) != 2 or length < 2:
            raise ProfileError("Truncated calibration chart header.")
        payload = stream.read(length - 2)
        if len(payload) != length - 2:
            raise ProfileError("Truncated calibration chart metadata.")
    if not payload.startswith(CHART_TAG):
        raise ProfileError("The JPEG does not contain a CV80 pack chart.")
    try:
        recipe = json.loads(payload[len(CHART_TAG) :])
        if (
            not isinstance(recipe, dict)
            or recipe.get("zone") not in CHART_ZONES
            or type(recipe.get("step")) is not int
            or not 1 <= recipe["step"] <= 16
        ):
            raise ProfileError("Invalid calibration chart settings.")
        validate(recipe.get("base"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ProfileError("Unreadable calibration chart metadata.") from exc
    return recipe


def add_parser(sub):
    p = sub.add_parser("profile", help="create, calibrate, select and share paper-pack profiles")
    commands = p.add_subparsers(dest="action", required=True)
    commands.add_parser("list")
    for action in ("create", "show", "use", "set", "chart", "pick", "export"):
        cmd = commands.add_parser(action)
        cmd.add_argument("name", help="local pack name ('use none' disables the active pack)")
        if action == "set":
            for zone in ZONES:
                cmd.add_argument("--" + zone, type=rgb_arg, metavar="R,G,B")
            cmd.add_argument("--bw-cell", choices=CELLS)
            cmd.add_argument("--saturation", type=int, metavar="60..140")
        if action in ("chart", "pick", "export"):
            cmd.add_argument("file", type=Path)
        if action == "chart":
            cmd.add_argument("--zone", required=True, choices=CHART_ZONES)
            cmd.add_argument("--step", type=step_arg, help="colour chart adjustment step (default 6)")
        if action == "pick":
            cmd.add_argument("cell", choices=CELLS)
    incoming = commands.add_parser("import")
    incoming.add_argument("file", type=Path)
    incoming.add_argument("--replace", action="store_true", help="update an existing pack of the same name")


def run(args, render):
    action = args.action
    if action == "list":
        return list_packs()
    if action in {"show", "export", "chart"}:
        pack = lookup(state(), args.name)
        if action == "show":
            return pack
        if action == "export":
            atomic_write(args.file, encoded(pack), replace=False)
        else:
            if args.file.suffix.lower() not in (".jpg", ".jpeg"):
                raise ProfileError("Use a .jpg output path for the chart.")
            if args.zone == "bw" and args.step is not None:
                raise ProfileError("The B&W chart uses nine fixed cells. Omit --step.")
            step = args.step if args.step is not None else 6
            recipe = {"base": pack, "zone": args.zone, "step": step}
            spec = {**recipe, "tiles": [] if args.zone == "bw" else chart_tiles(pack, args.zone, step)}
            jpeg = render(spec)
            output = chart_metadata(jpeg, recipe)
            if len(output) > MAX_JPEG_SIZE:
                raise ProfileError("Chart exceeds the CV80 JPEG size limit.")
            atomic_write(args.file, output, replace=False)
        return {"file": str(args.file), "profile": pack["name"]}
    with edit() as data:
        if action in ("create", "import"):
            pack = neutral(args.name) if action == "create" else validate(read_json(args.file))
            if pack["name"] in data["packs"] and (action == "create" or not args.replace):
                raise ProfileError(
                    "A profile with that name already exists. Use 'import --replace' to update it."
                )
            data["packs"][pack["name"]] = pack
            return pack
        if action == "use":
            data["active"] = None if args.name == "none" else lookup(data, args.name)["name"]
            return {"active": data["active"]}
        pack = lookup(data, args.name)
        if action == "set":
            if not any(getattr(args, z) is not None for z in (*ZONES, "saturation", "bw_cell")):
                raise ProfileError("Choose at least one color offset, --saturation or --bw-cell.")
            for zone in ZONES:
                if getattr(args, zone) is not None:
                    pack["color"][zone] = getattr(args, zone)
            if args.bw_cell:
                pack["bw_cell"] = args.bw_cell
            if args.saturation is not None:
                pack["saturation"] = args.saturation
            return validate(pack)
        if action == "pick":
            recipe = load_chart(args.file)
            updated = candidate(recipe["base"], recipe["zone"], recipe["step"], args.cell)
            if pack != recipe["base"] and pack != updated:
                raise ProfileError(
                    "This chart belongs to a different pack or revision. Generate a fresh chart."
                )
            data["packs"][args.name] = updated
            return updated
        raise ProfileError("Unknown profile operation.")
