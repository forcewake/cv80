"""Scripted CV80 transport. Run this file directly to serve a session over pipes."""

import hashlib
import struct
import sys


def response(command, payload=b"", result=0):
    prefix = b"Ab" if command[0] == 0xEE else b"aB"
    return prefix + struct.pack("<H", len(payload) + 7) + bytes(command) + bytes([result & 255]) + payload


class ScriptedPrinter:
    def __init__(self, firmware=0x1B, *, print_state=0, battery=4, fault=None,
                 transfer_state=None, completion_index=None):
        self.firmware = firmware
        self.print_state = print_state
        self.battery = battery
        self.fault = fault
        self.transfer_state = transfer_state
        self.completion_index = completion_index
        self.inbox = bytearray()
        self.commands = []
        self.frames = []
        self.uploaded = bytearray()
        self.chunk_lengths = []
        self.size = 0
        self.index = 0
        self.verified = False
        self.commits = 0

    def read_exact(self, size, timeout):
        if timeout <= 0 or len(self.inbox) < size:
            raise TimeoutError("script has no pending reply")
        data = bytes(self.inbox[:size])
        del self.inbox[:size]
        return data

    def write(self, frame):
        if self.inbox:
            raise AssertionError("client sent a command before consuming the previous reply")
        assert frame[:2] == b"Ab" and int.from_bytes(frame[2:4], "little") == len(frame)
        command = tuple(frame[4:6])
        self.frames.append(frame.hex())
        self.commands.append(command)
        payload = frame[6:]
        reply = b""
        if command == (5, 0):
            assert payload[:16] == bytes.fromhex("00 09 31 2e 30 2e 30 2e 31 32 37 1e 04 00 02 32")
            assert len(payload) == 26 and payload[17:20] == bytes.fromhex("08 7d 02")
            reply = b"\x03ver" + bytes([0, self.firmware, 0, 0, 1, 0]) + b"\x04CV80\x00\x01" + bytes(8)
        elif command == (6, 0xF0):
            assert self.firmware >= 0x42 and not payload
            reply = b"\0"
        elif command == (6, 0):
            assert not payload
            reply = bytes([0, self.print_state & 255, 0])
        elif command == (6, 1):
            assert not payload
            reply = bytes([self.battery])
        elif command == (6, 3):
            assert self.firmware == 0x73 and self.transfer_state is not None and not payload
            reply = self.transfer_state
        elif command == (4, 1):
            assert not payload
        elif command == (7, 0):
            self.size, self.index, reserved, offset = struct.unpack("<IHHI", payload)
            assert self.index != 0 and reserved == offset == 0
            reply = b"\0"
        elif command == (8, 0):
            last, index, length = struct.unpack("<BHH", payload[:5])
            assert index == self.index and 0 < length <= 979 and length == len(payload) - 5
            self.uploaded += payload[5:]
            self.chunk_lengths.append(length)
            assert last == (len(self.uploaded) == self.size)
            if self.firmware >= 0x1B and not last:
                return
        elif command == (8, 1):
            assert payload[:5] == struct.pack("<BHH", 0, self.index, 32)
            assert payload[5:] == hashlib.sha256(self.uploaded).digest()
            self.verified = self.fault != "verify"
            # An unrelated completion must not satisfy verification of this photo.
            self.inbox += response((0xEE, 0), struct.pack("<H", self.index + 1))
            if self.fault != "missing-verify":
                self.inbox += response((0xEE, 0), self.image_event_data(), 0 if self.verified else -22)
        elif command == (4, 0):
            assert self.verified and payload == struct.pack("<H", self.index)
            self.commits += 1
            assert self.commits == 1
            if self.fault == "lost-ack":
                return
            self.inbox += response(command)
            self.inbox += response((0xEE, 0x14), b"\x04")  # Unrelated battery notification.
            if self.fault != "lost-completion":
                self.inbox += response((0xEE, 1), self.image_event_data())
            return
        else:
            raise AssertionError(f"unexpected command: {command}")
        self.inbox += response(command, reply)

    def image_event_data(self):
        if self.completion_index is not None:
            # Newer hardware reports its sequence independently of the host index.
            return struct.pack("<HB", self.completion_index, 0)
        return struct.pack("<H", self.index)


# The protocol layer transports opaque JPEG bytes. ImageIO is tested separately.
PHOTO = b"\xff\xd8" + bytes(range(256)) * 10 + b"\xff\xd9"


class DetailPrinter(ScriptedPrinter):
    def __init__(self, firmware=0x73, optional=None):
        super().__init__(firmware)
        self.optional = optional or {2: (0, b"\xfc"), 4: (0, struct.pack("<I", 1227)), 5: (0, b"\x09")}

    def write(self, frame):
        group, opcode = frame[4:6]
        if group == 6 and opcode in self.optional:
            self.commands.append((group, opcode))
            result, data = self.optional[opcode]
            if result is not None:
                self.inbox += response((group, opcode), data, result)
        else:
            super().write(frame)


def run_peer():
    printer = ScriptedPrinter()
    reader = sys.stdin.buffer
    print("READY", file=sys.stderr, flush=True)
    while header := reader.read(4):
        length = int.from_bytes(header[2:], "little")
        printer.write(header + reader.read(length - 4))
        if printer.inbox:
            sys.stdout.buffer.write(printer.inbox)
            sys.stdout.buffer.flush()
            printer.inbox.clear()


if __name__ == "__main__":
    run_peer()
