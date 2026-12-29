#!/usr/bin/env python3
"""Курительная проверка гостя через QMP: снимки экрана + ввод мыши и клавиатуры.

Использование: qmp-smoke.py <unix-сокет QMP> <каталог для PNG>

Что проверяем:
  1. базовый кадр после запуска Chromium;
  2. движение мыши (relative) — курсор сдвинулся (кадр изменился);
  3. клик по кнопке Apple в левом верхнем углу — открылось меню (кадр изменился сильно);
  4. Ctrl+Space — открылся Spotlight (кадр снова изменился сильно).

QEMU пишет screendump как PPM P6; PNG собираем через zlib, без внешних пакетов.
"""
import json
import os
import socket
import struct
import sys
import time
import zlib


class QMP:
    def __init__(self, path):
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.settimeout(30)
        self.s.connect(path)
        self.buf = b""
        self._msg()  # приветствие {"QMP": ...}
        self.cmd("qmp_capabilities")

    def _msg(self):
        while b"\n" not in self.buf:
            chunk = self.s.recv(65536)
            if not chunk:
                raise EOFError("QMP закрылся")
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line)

    def cmd(self, execute, **args):
        msg = {"execute": execute}
        if args:
            msg["arguments"] = args
        self.s.sendall(json.dumps(msg).encode() + b"\n")
        while True:
            m = self._msg()
            if "return" in m:
                return m["return"]
            if "error" in m:
                raise RuntimeError("%s: %s" % (execute, m["error"]))
            # события (SHUTDOWN и т.п.) пропускаем


def parse_ppm(data):
    i, toks = 0, []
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
    i += 1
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


def shot(q, outdir, name):
    ppm = os.path.join(outdir, name + ".ppm")
    png = os.path.join(outdir, name + ".png")
    q.cmd("screendump", filename=ppm)
    for _ in range(50):
        if os.path.exists(ppm) and os.path.getsize(ppm) > 32:
            break
        time.sleep(0.2)
    w, h, rgb = parse_ppm(open(ppm, "rb").read())
    os.remove(ppm)
    write_png(png, w, h, rgb)
    return w, h, rgb


def diff_px(a, b):
    """Сколько пикселей заметно отличаются (порог по сумме каналов)."""
    if len(a) != len(b):
        return -1
    n = 0
    pa, pb = memoryview(a), memoryview(b)
    for i in range(0, len(a), 3):
        if (abs(pa[i] - pb[i]) + abs(pa[i + 1] - pb[i + 1])
                + abs(pa[i + 2] - pb[i + 2])) > 45:
            n += 1
    return n


def rel(q, dx, dy):
    ev = []
    if dx:
        ev.append({"type": "rel", "data": {"axis": "x", "value": dx}})
    if dy:
        ev.append({"type": "rel", "data": {"axis": "y", "value": dy}})
    q.cmd("input-send-event", events=ev)


def button(q, down):
    q.cmd("input-send-event",
          events=[{"type": "btn", "data": {"button": "left", "down": down}}])


def key(q, name, down):
    q.cmd("input-send-event", events=[{
        "type": "key",
        "data": {"key": {"type": "qcode", "data": name}, "down": down},
    }])


def park(q):
    """Курсор в левый верхний угол: 40 событий по -300 упираются в 0,0."""
    for _ in range(40):
        rel(q, -300, -300)
        time.sleep(0.01)
    time.sleep(0.3)


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    qmp_path, outdir = sys.argv[1:3]
    os.makedirs(outdir, exist_ok=True)
    q = QMP(qmp_path)

    w, h, base = shot(q, outdir, "1-base")
    print("экран %dx%d" % (w, h))

    # 2. движение мыши
    for _ in range(8):
        rel(q, 50, 30)
        time.sleep(0.03)
    time.sleep(1.0)
    _, _, moved = shot(q, outdir, "2-mouse-moved")
    d_move = diff_px(base, moved)
    print("движение мыши: изменилось пикселей %d" % d_move)

    # 3. клик по кнопке Apple (прямоугольник 4..36 x 0..22 в menubar).
    # После парковки в (0,0) шагаем по 1 px: libinput замедляет медленное
    # движение, поэтому число шагов подбираем с запасом (5..18 px по каждой оси).
    ok_apple = False
    apple = None
    for steps in (10, 16, 22, 28, 36):
        park(q)
        for _ in range(steps):
            rel(q, 1, 1)
            time.sleep(0.03)
        time.sleep(0.3)
        button(q, True)
        time.sleep(0.1)
        button(q, False)
        time.sleep(1.0)
        _, _, img = shot(q, outdir, "3-apple-menu")
        d = diff_px(base, img)
        print("клик по Apple (%d шагов по 1 px): изменилось пикселей %d" % (steps, d))
        if d >= 20000:
            ok_apple = True
            apple = img
            break
    d_apple = d
    if apple is None:
        apple = img

    # 4. Ctrl+Space — Spotlight
    key(q, "ctrl", True)
    time.sleep(0.05)
    key(q, "spc", True)
    time.sleep(0.1)
    key(q, "spc", False)
    key(q, "ctrl", False)
    time.sleep(1.0)
    _, _, spot = shot(q, outdir, "4-spotlight")
    d_spot = diff_px(apple, spot)
    print("Ctrl+Space (Spotlight): изменилось пикселей %d" % d_spot)

    ok = True
    if d_move < 40:
        print("ОШИБКА: курсор не сдвинулся — мышь в гостя не доходит")
        ok = False
    if not ok_apple:
        print("ОШИБКА: меню Apple не открылось — клик не работает")
        ok = False
    if d_spot < 20000:
        print("ОШИБКА: Spotlight не открылся — клавиатура не работает")
        ok = False
    print("SMOKE INPUT: " + ("OK — мышь, клик и клавиатура работают" if ok else "FAILED"))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
