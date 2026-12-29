#!/usr/bin/env python3
"""Снять экран QEMU-гостя через монитор (screendump → PPM) и сохранить PNG.

Использование: smoke-shot.py <путь к unix-сокету монитора> <ppm> <png>

QEMU пишет PPM в формате P6 (24 бита). PNG пишем сами через zlib, чтобы
в workflow не ставить лишних пакетов. В конце печатается краткая статистика
кадра (сколько в нём непустых пикселей и цветов), по ней видно, нарисовался
ли рабочий стол, а не чёрный экран.
"""
import socket
import struct
import sys
import time
import zlib


def monitor_cmd(sock_path, cmd):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(10)
    s.connect(sock_path)
    time.sleep(0.5)
    try:
        s.recv(65536)
    except socket.timeout:
        pass
    s.sendall((cmd + "\n").encode())
    out = b""
    for _ in range(10):
        time.sleep(0.3)
        try:
            chunk = s.recv(65536)
        except socket.timeout:
            break
        if not chunk:
            break
        out += chunk
        if b"(qemu)" in out:
            break
    s.close()
    return out.decode(errors="replace")


def parse_ppm(data):
    i = 0
    toks = []
    while len(toks) < 4:
        while data[i:i + 1].isspace():
            i += 1
        if data[i:i + 1] == b"#":
            while data[i:i + 1] not in (b"\n", b""):
                i += 1
            continue
        j = i
        while not data[j:j + 1].isspace():
            j += 1
        toks.append(data[i:j])
        i = j
    i += 1  # пробел после maxval
    if toks[0] != b"P6":
        raise ValueError("ожидался PPM P6, получено %r" % toks[0])
    w, h = int(toks[1]), int(toks[2])
    return w, h, data[i:i + w * h * 3]


def write_png(path, w, h, rgb):
    raw = b"".join(b"\x00" + rgb[y * w * 3:(y + 1) * w * 3] for y in range(h))

    def chunk(tag, payload):
        return (struct.pack(">I", len(payload)) + tag + payload
                + struct.pack(">I", zlib.crc32(tag + payload) & 0xffffffff))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 6))
           + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    sock, ppm, png = sys.argv[1:4]
    print(monitor_cmd(sock, "screendump " + ppm).strip())
    data = None
    for _ in range(50):
        try:
            with open(ppm, "rb") as f:
                data = f.read()
            if len(data) > 32:
                break
        except OSError:
            pass
        time.sleep(0.2)
    if not data:
        sys.exit("screendump не создал " + ppm)
    w, h, rgb = parse_ppm(data)
    write_png(png, w, h, rgb)
    px = memoryview(rgb)
    total = w * h
    nonblack = 0
    colors = set()
    for p in range(0, len(rgb), 3):
        r, g, b = px[p], px[p + 1], px[p + 2]
        if r > 8 or g > 8 or b > 8:
            nonblack += 1
        if len(colors) < 5000:
            colors.add((r, g, b))
    print("Screenshot: %dx%d, non-black %.1f%%, distinct colors %d (capped at 5000)"
          % (w, h, 100.0 * nonblack / total, len(colors)))
    if nonblack * 100 < total * 1:
        sys.exit("кадр почти полностью чёрный — рабочий стол не нарисовался")


if __name__ == "__main__":
    main()
