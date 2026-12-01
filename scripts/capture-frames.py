#!/usr/bin/env python3
"""Inspect a helper stream independently from GNOME; save straight-alpha PNGs."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
import zlib


def read_exact(length):
    chunks = bytearray()
    while len(chunks) < length:
        chunk = sys.stdin.buffer.read(length - len(chunks))
        if not chunk:
            if not chunks:
                return None
            raise ValueError("truncated frame")
        chunks.extend(chunk)
    return bytes(chunks)


def png_chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data +
            struct.pack(">I", zlib.crc32(kind + data)))


def save_png(path, width, height, pixels):
    # wl_shm/Cogl use premultiplied alpha; PNG stores straight alpha.
    rgba = bytearray(pixels)
    for i in range(0, len(rgba), 4):
        alpha = rgba[i + 3]
        if alpha:
            for channel in range(3):
                rgba[i + channel] = min(255, (rgba[i + channel] * 255 + alpha // 2) // alpha)
    rows = b"".join(b"\0" + rgba[y * width * 4:(y + 1) * width * 4] for y in range(height))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" +
                     png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) +
                     png_chunk(b"IDAT", zlib.compress(rows)) + png_chunk(b"IEND", b""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="save each nonempty frame as a PNG")
    args = parser.parse_args()
    if args.output_dir:
        args.output_dir.mkdir(parents=True, exist_ok=True)
    sequence = 0
    while True:
        header = read_exact(40)
        if header is None:
            return
        magic, surface, x, y, pw, ph, width, height, length, flags = struct.unpack("<4sIiiIIIIII", header)
        if magic != b"LSB1" or flags not in (0, 1):
            raise ValueError("invalid frame header")
        if flags == 1:
            if length:
                raise ValueError("remove frame has payload")
            print(json.dumps({"surface": surface, "removed": True}), flush=True)
            continue
        if not (0 < pw <= 4096 and 0 < ph <= 4096 and length == pw * ph * 4 <= 16 * 1024 * 1024):
            raise ValueError("invalid frame dimensions")
        pixels = read_exact(length)
        if pixels is None:
            raise ValueError("missing pixel payload")
        sequence += 1
        record = {"sequence": sequence, "surface": surface, "x": x, "y": y,
                  "pixel_width": pw, "pixel_height": ph, "width": width, "height": height,
                  "alpha_min": min(pixels[3::4]), "alpha_max": max(pixels[3::4]),
                  "sha256": hashlib.sha256(pixels).hexdigest()}
        if args.output_dir:
            path = args.output_dir / f"frame-{sequence:04d}-surface-{surface}.png"
            save_png(path, pw, ph, pixels)
            record["png"] = str(path)
        print(json.dumps(record), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, BrokenPipeError) as error:
        sys.exit(str(error))
