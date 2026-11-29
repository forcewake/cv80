"""Huawei CV80 photo printing over an already connected RFCOMM byte stream."""

import hashlib
import struct
import time
from dataclasses import dataclass


class ProtocolError(Exception):
    """The transfer cannot safely advance to its next step."""


class PrinterError(ProtocolError):
    """The device returned a failure for this command or event."""


CHUNK_SIZE = 979
COMMAND_TIMEOUT = 10.0
PRINT_TIMEOUT = 150.0
MAX_JPEG_SIZE = 1_153_433  # The original gallery encoder reduces quality above 1.1 MiB.
ERRORS = {
    -30: "ejecting paper",
    -29: "hardware error",
    -28: "print head too cold",
    -27: "battery too low to print",
    -26: "print head too hot",
    -25: "paper feed error",
    -24: "invalid paper",
    -23: "cover open",
    -22: "image error",
    -21: "paper jam",
    -20: "out of paper",
    -1: "general printer error",
}


def request_frame(group, opcode, payload=b""):
    """Encode a request, including the header in its little-endian byte count."""
    return struct.pack("<2sHBB", b"Ab", 6 + len(payload), group, opcode) + payload


@dataclass
class Reply:
    group: int
    opcode: int
    result: int
    data: bytes

    def check(self):
        if self.result:
            raise PrinterError(
                f"Printer {self.group:02X}/{self.opcode:02X}: "
                f"{ERRORS.get(self.result, 'device error')} ({self.result})"
            )


class _Session:
    def __init__(self, transport):
        self.transport = transport
        self.expected_event = None
        self.early_event = None

    def read(self, deadline):
        def read_exact(count):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out waiting for the printer")
            data = self.transport.read_exact(count, remaining)
            if len(data) != count:
                raise ProtocolError(f"Short RFCOMM read: {len(data)} of {count} bytes")
            return data

        signature, length = struct.unpack("<2sH", read_exact(4))
        if signature not in (b"Ab", b"aB") or length < 7 or length > 4096:
            raise ProtocolError(f"Invalid printer frame: {signature!r}, length {length}")
        body = read_exact(length - 4)
        group, opcode, result = struct.unpack_from("<BBb", body)
        return Reply(group, opcode, result, body[3:])

    def expect(self, event, index):
        # Set before writing. A notification can arrive before the command reply.
        self.expected_event = event, index
        self.early_event = None

    def notice(self, reply):
        if self.expected_event is None or reply.opcode != self.expected_event[0]:
            return
        if len(reply.data) < 2:
            raise ProtocolError(f"Missing photo index in EE/{reply.opcode:02X} event")
        if struct.unpack_from("<H", reply.data)[0] == self.expected_event[1]:
            self.early_event = reply

    def receive_reply(self, group, opcode):
        deadline = time.monotonic() + COMMAND_TIMEOUT
        while True:
            reply = self.read(deadline)
            if reply.group == 0xEE:
                self.notice(reply)
                continue
            if (reply.group, reply.opcode) != (group, opcode):
                raise ProtocolError(
                    f"Expected {group:02X}/{opcode:02X}, "
                    f"received {reply.group:02X}/{reply.opcode:02X}"
                )
            reply.check()
            return reply.data

    def command(self, group, opcode, payload=b""):
        self.transport.write(request_frame(group, opcode, payload))
        return self.receive_reply(group, opcode)

    def wait_event(self, timeout):
        deadline = time.monotonic() + timeout
        while self.early_event is None:
            reply = self.read(deadline)
            if reply.group != 0xEE:
                raise ProtocolError(f"Unexpected response {reply.group:02X}/{reply.opcode:02X}")
            self.notice(reply)
        self.early_event.check()
        self.expected_event = None
        self.early_event = None

    def identify(self):
        # Record layout from the Android client's information exchange. The last six
        # bytes are a client label. No phone serial number is needed in this utility.
        hello = b"\x00\x091.0.0.127\x1e\x04\x00\x0227\x08\x7d\x02MAC080"
        data = self.command(5, 0, hello)
        if not data or len(data) < 1 + data[0] + 3:
            raise ProtocolError("Missing MCU version in the printer information reply")
        offset = 1 + data[0]
        mcu = tuple(data[offset:offset + 3])
        if mcu >= (0, 0x42, 0):
            for _ in range(51):
                ready = self.command(6, 0xF0)
                if not ready:
                    raise ProtocolError("Missing ready state in printer response")
                if ready[0] == 0:
                    break
                time.sleep(0.1)
            else:
                raise ProtocolError("Printer did not become ready")
        return mcu

    def battery(self):
        data = self.command(6, 1)
        if not data:
            raise ProtocolError("Missing battery level in printer response")
        return data[0]

    def status(self):
        data = self.command(6, 0)
        if len(data) < 3:
            raise ProtocolError("Printer status is missing device, print or charging state")
        device, printing, charging = struct.unpack_from("<bbb", data)
        return {"device": device, "print": printing, "charging": charging, "battery": self.battery()}


def status(transport, details=False):
    """Read device state and battery level without starting a print job."""
    session = _Session(transport)
    mcu = session.identify()
    result = {**session.status(), "mcu": ".".join(f"{v:02X}" for v in mcu)}
    if not details:
        return result

    result["battery_unit"] = "level"
    # A single-byte paper-type code identifies media; it does not count sheets.
    fields = (("temperature_c", 2, "<b"), ("total_printed", 4, "<I"), ("paper_type_code", 5, "<b"))
    unavailable = {}
    stop_reason = None if mcu == (0, 0x73, 0) else "untested firmware"
    for name, opcode, fmt in fields:
        result[name] = None
        if stop_reason is not None:
            unavailable[name] = stop_reason
            continue
        try:
            data = session.command(6, opcode)
            if len(data) < struct.calcsize(fmt):
                unavailable[name] = "short response"
            else:
                result[name] = struct.unpack_from(fmt, data)[0]
        except PrinterError as exc:
            unavailable[name] = str(exc)
        except (ProtocolError, OSError, EOFError) as exc:
            # A late or partial reply can no longer be matched to a new request.
            stop_reason = "telemetry connection interrupted"
            unavailable[name] = type(exc).__name__
    if unavailable:
        result["unavailable"] = unavailable
    return result


def print_photo(transport, jpeg, *, progress=None, on_event=None):
    """Upload one prepared JPEG, verify it, print once, then await completion."""
    if not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
        raise ProtocolError("Expected a complete JPEG image")
    if len(jpeg) > MAX_JPEG_SIZE:
        raise ProtocolError("JPEG exceeds the original gallery encoder's 1.1 MiB target")
    if progress is None:
        progress = lambda message: None
    if on_event is None:
        on_event = lambda stage, **fields: None

    session = _Session(transport)
    mcu = session.identify()
    state = session.status()
    on_event("status", mcu=".".join(f"{v:02X}" for v in mcu), **state)
    # The gallery gates on the print state; HomePresenter handles device state
    # 1 as a print already in progress and 10 as a competing Huawei Share job.
    if state["device"] not in (0, 2, 3) or state["print"] != 0:
        detail = ERRORS.get(state["print"]) or ERRORS.get(state["device"])
        if detail is None:
            detail = "Huawei Share is busy" if state["device"] == 10 else "printer is not idle"
        raise ProtocolError(f"{detail} (device {state['device']}, print {state['print']})")
    if state["battery"] <= 1:
        raise ProtocolError("Battery too low to print")

    index = 1  # The Android client starts its first transfer at index one.
    if mcu == (0, 0x73, 0):
        # This firmware retains its image sequence across RFCOMM sessions.
        # Its 16-byte 06/03 response includes the last upload index after
        # the two u32 transfer lengths. EE/00 and EE/01 use that sequence.
        transfer = session.command(6, 3)
        if len(transfer) == 16:
            last_index = struct.unpack_from("<H", transfer, 8)[0]
            index = (last_index + 1) & 0xFFFF
    session.command(4, 1)
    start = struct.pack("<IHHI", len(jpeg), index, 0, 0)
    for _ in range(100):
        data = session.command(7, 0, start)
        if not data:
            raise ProtocolError("Missing transfer readiness in printer response")
        state = struct.unpack_from("b", data)[0]
        if state == 0:
            break
        if state != 1:
            detail = "Huawei Share is busy" if state == 10 else ERRORS.get(state, "transfer declined")
            raise PrinterError(f"{detail} ({state})")
        time.sleep(0.25)
    else:
        raise ProtocolError("Printer stayed busy when starting the upload")

    on_event("uploading", image_index=index)
    progress(f"Uploading {len(jpeg)} bytes")
    for offset in range(0, len(jpeg), CHUNK_SIZE):
        chunk = jpeg[offset:offset + CHUNK_SIZE]
        last = offset + len(chunk) == len(jpeg)
        payload = struct.pack("<BHH", last, index, len(chunk)) + chunk
        transport.write(request_frame(8, 0, payload))
        if last or mcu < (0, 0x1B, 0):
            session.receive_reply(8, 0)

    on_event("uploaded")
    digest = hashlib.sha256(jpeg).digest()
    session.expect(0, index)
    session.command(8, 1, struct.pack("<BHH", 0, index, len(digest)) + digest)
    session.wait_event(30.0)
    on_event("verified")
    if session.battery() <= 1:
        raise ProtocolError("Battery too low to print")
    progress("Printer verified the photo. Starting one print.")

    session.expect(1, index)
    # Persist this boundary before attempting the non-idempotent command.
    on_event("submitting")
    try:
        session.command(4, 0, struct.pack("<H", index))
        session.wait_event(PRINT_TIMEOUT)
    except PrinterError:
        raise
    except (OSError, EOFError, ProtocolError) as exc:
        raise ProtocolError(
            f"Print completion is unknown: {exc}. Check the printer before sending another copy."
        ) from exc
    on_event("confirmed")
