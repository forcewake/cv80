"""Build small test images and sample the decoded print JPEGs."""

import struct
import subprocess
import zlib


def write_png(path, width, height, color_type, rows):
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    header = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                     + chunk(b"IDAT", zlib.compress(b"".join(b"\x00" + row for row in rows)))
                     + chunk(b"IEND", b""))


def gray_png(path, width, height, intensity):
    write_png(path, width, height, 0, (bytes(intensity(x, y) for x in range(width)) for y in range(height)))


class DecodedRaster:
    """Decode the final JPEG via stock macOS sips and sample its uncompressed BMP."""

    def __init__(self, jpeg):
        bitmap = jpeg.with_suffix(".bmp")
        subprocess.run(["/usr/bin/sips", "-s", "format", "bmp", jpeg, "--out", bitmap],
                       capture_output=True, check=True)
        self.data = bitmap.read_bytes()
        self.offset, = struct.unpack_from("<I", self.data, 10)
        self.width, signed_height, planes, bits, compression = struct.unpack_from("<iiHHI", self.data, 18)
        if self.data[:2] != b"BM" or (planes, bits, compression) != (1, 24, 0):
            raise ValueError("Expected uncompressed 24-bit BMP from sips")
        self.height = abs(signed_height)
        self.bottom_up = signed_height > 0
        self.stride = (3 * self.width + 3) & ~3

    def rgb(self, x, y):
        row = self.height - 1 - y if self.bottom_up else y
        start = self.offset + row * self.stride + 3 * x
        return tuple(reversed(self.data[start:start + 3]))
