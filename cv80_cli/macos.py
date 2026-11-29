"""Build the native macOS helpers and open a locked Bluetooth Classic transport."""

import contextlib
import fcntl
import hashlib
import json
import os
import platform
import plistlib
import select
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import CLIError

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / ".build"


def native_tool(relative_path):
    if sys.platform != "darwin":
        raise CLIError("This command requires macOS.")
    source = ROOT / relative_path
    bluetooth = source.parent.name == "macos"
    purpose = {
        "CFBundleIdentifier": "local.cv80." + source.stem,
        "CFBundleName": "CV80 " + source.stem,
        "NSBluetoothAlwaysUsageDescription": "Connect to your paired CV80 photo printer.",
    }
    info = plistlib.dumps(purpose) if bluetooth else b""
    digest = hashlib.sha256(
        source.read_bytes() + info + platform.release().encode() + platform.machine().encode()
    ).hexdigest()[:12]
    BUILD.mkdir(exist_ok=True)
    target = BUILD / (source.stem + "-" + digest)
    if target.is_file():
        return target
    with tempfile.TemporaryDirectory(dir=BUILD) as staging:
        compiled = Path(staging) / source.stem
        args = ["xcrun", "swiftc", "-O", str(source), "-o", str(compiled)]
        if bluetooth:
            metadata = Path(staging) / "Info.plist"
            metadata.write_bytes(info)
            for flag in ("-sectcreate", "__TEXT", "__info_plist", str(metadata)):
                args.extend(["-Xlinker", flag])
        print("Building " + source.stem + " for this Mac…", file=sys.stderr)
        try:
            result = subprocess.run(args)
        except FileNotFoundError as exc:
            raise CLIError(
                "xcrun is missing. Install Xcode Command Line Tools with 'xcode-select --install'."
            ) from exc
        if result.returncode:
            raise CLIError(
                "Swift build failed. Check 'xcrun --find swiftc'. "
                "To install Xcode Command Line Tools, run 'xcode-select --install'."
            )
        os.replace(compiled, target)
    return target


def list_devices(*flags):
    tool = native_tool("platform/macos/discover.swift")
    result = subprocess.run([tool, *flags], stdout=subprocess.PIPE, timeout=60)
    if result.returncode:
        raise CLIError("Bluetooth discovery failed.")
    return json.loads(result.stdout)


def select_address(address):
    if address:
        return address
    devices = [item for item in list_devices() if item["paired"]]
    if not devices:
        raise CLIError(
            "No paired CV80 found. Turn it on and pair it in System Settings → Bluetooth. "
            "Use './cv80 devices --scan --all' to find unnamed or renamed devices, "
            "then choose the printer with --address."
        )
    if len(devices) > 1:
        raise CLIError("More than one CV80 is paired. Choose --address from './cv80 devices'.")
    return devices[0]["address"]


def wait_fd(fd, writable, deadline):
    remaining = deadline - time.monotonic()
    if remaining > 0:
        readers, writers, _ = select.select([] if writable else [fd], [fd] if writable else [], [], remaining)
        if readers or writers:
            return
    raise TimeoutError("Timed out waiting for the CV80 Bluetooth connection.")


class PipeTransport:
    def __init__(self, process):
        self.reader = process.stdout.fileno()
        self.writer = process.stdin.fileno()
        os.set_blocking(self.writer, False)

    def read_exact(self, size, timeout):
        deadline = time.monotonic() + timeout
        data = bytearray()
        while len(data) < size:
            wait_fd(self.reader, False, deadline)
            chunk = os.read(self.reader, size - len(data))
            if not chunk:
                raise EOFError("The Bluetooth connection closed.")
            data.extend(chunk)
        return bytes(data)

    def write(self, data):
        deadline = time.monotonic() + 15
        view = memoryview(data)
        while view:
            wait_fd(self.writer, True, deadline)
            try:
                written = os.write(self.writer, view)
            except BlockingIOError:
                continue
            view = view[written:]


def _wait_for_ready(fd):
    """Wait for the helper to open its SDP-selected channel before sending protocol bytes."""
    deadline = time.monotonic() + 55
    line = bytearray()
    while True:
        wait_fd(fd, False, deadline)
        char = os.read(fd, 1)
        if not char:
            raise CLIError("Could not open the CV80 Bluetooth serial port.")
        if char != b"\n":
            line.extend(char)
            continue
        if line.strip() == b"READY":
            return
        print(line.decode(errors="replace"), file=sys.stderr)
        line.clear()


@contextlib.contextmanager
def session(address):
    tool = native_tool("platform/macos/spp.swift")

    lock = BUILD / ("printer-" + address.replace(":", "") + ".lock")
    with lock.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise CLIError("Another CV80 command is using this printer.") from exc
        process = subprocess.Popen(
            [tool, address], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0
        )
        try:
            _wait_for_ready(process.stderr.fileno())
            yield PipeTransport(process)
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            diagnostics = process.stderr.read().decode(errors="replace").strip()
            if diagnostics:
                print(diagnostics, file=sys.stderr)
            process.stdout.close()
            process.stderr.close()
