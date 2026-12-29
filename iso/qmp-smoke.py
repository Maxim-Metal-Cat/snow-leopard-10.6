#!/usr/bin/env python3
"""Курительная проверка гостя через QMP: снимки экрана + ввод мыши и клавиатуры.

Использование: qmp-smoke.py <unix-сокет QMP> <каталог для PNG>

Что проверяем:
  1. базовый кадр после запуска Firefox;
  2. движение мыши (relative) — курсор сдвинулся (кадр изменился);
  3. клик по кнопке Apple в левом верхнем углу страницы (под панелью Firefox) —
     открылось меню (кадр изменился сильно);
  4. Ctrl+Space — открылся Spotlight (кадр снова изменился сильно);
  5. кнопка питания ACPI (system_powerdown) — гость выключается, QEMU выходит.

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


def band_diff(a, b, w, x_lo, x_hi):
    """Сколько пикселей изменилось в горизонтальной полосе x_lo..x_hi (доли ширины).
    Меню Apple прижато к левому краю, окно Spotlight — по центру. Под TCG без KVM
    запоздавший кадр может прийти уже после снимка, и по одному лишь числу
    изменившихся пикселей их не различить; по полосе — можно."""
    if len(a) != len(b):
        return -1
    h = len(a) // (w * 3)
    x0, x1 = int(w * x_lo) * 3, int(w * x_hi) * 3
    n = 0
    for y in range(h):
        row = y * w * 3
        ra, rb = a[row + x0:row + x1], b[row + x0:row + x1]
        for i in range(0, len(ra), 3):
            if (abs(ra[i] - rb[i]) + abs(ra[i + 1] - rb[i + 1])
                    + abs(ra[i + 2] - rb[i + 2])) > 45:
                n += 1
    return n


def nonblack_fraction(rgb, w, h):
    """Доля «не чёрных» сэмплов в центральной области кадра. Пока Firefox под
    TCG не дорисовал страницу, там сплошь чёрное (0.00); готовая страница
    с обоями даёт ~0.70."""
    tot = nz = 0
    for y in range(h * 15 // 100, h * 85 // 100, 6):
        row = y * w * 3
        for x in range(w * 5 // 100, w * 95 // 100, 6):
            i = row + x * 3
            tot += 1
            if rgb[i] + rgb[i + 1] + rgb[i + 2] > 60:
                nz += 1
    return nz / tot if tot else 0.0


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


# Высота панели Firefox (заголовок 24 + панель инструментов + закладки) из
# iso/firefox/chrome/userChrome.css: страница начинается на CHROME_TOP px ниже верха экрана.
CHROME_TOP = 89


def cursor_center(ref, img, w, h, xmin=18, ymin=24, xmax=320, ymax=320):
    """Центр пятна курсора: пиксели кадра img, отличные от ref (кадр с курсором
    в (0,0)). X рисует курсор программно, поэтому он виден в screendump.
    Верхний левый угол (x<18, y<24) не смотрим: там остались закрытые курсором
    пиксели «светофора» в строке заголовка Firefox."""
    x0 = y0 = None
    x1 = y1 = -1
    for y in range(min(ymin, h), min(ymax, h), 2):
        row = y * w * 3
        for x in range(min(xmin, w), min(xmax, w), 2):
            i = row + x * 3
            if (abs(img[i] - ref[i]) + abs(img[i + 1] - ref[i + 1])
                    + abs(img[i + 2] - ref[i + 2])) > 45:
                if x0 is None or x < x0:
                    x0 = x
                if x > x1:
                    x1 = x
                if y0 is None or y < y0:
                    y0 = y
                if y > y1:
                    y1 = y
    if x1 < 0:
        return None
    return (x0 + x1) // 2, (y0 + y1) // 2


def aim_cursor(q, outdir, empty, w, h, target, tries=10):
    """Навести курсор (уже припаркованный в (0,0)) на target экранными шагами rel
    по 1 px. Сколько реально проехали — видно по кадру, поэтому промах
    от libinput-ускорения на следующем шаге добирается остатком."""
    cur = (0, 0)
    for it in range(tries):
        dx, dy = target[0] - cur[0], target[1] - cur[1]
        if abs(dx) <= 3 and abs(dy) <= 3:
            break
        for axis, d in ((0, dx), (1, dy)):
            if abs(d) < 3:
                continue
            sgn = 1 if d > 0 else -1
            for _ in range(int(abs(d))):
                rel(q, sgn if axis == 0 else 0, sgn if axis == 1 else 0)
                time.sleep(0.02)
        time.sleep(0.3)
        _, _, img = shot(q, outdir, "3-aim")
        pos = cursor_center(empty, img, w, h)
        if pos is not None:
            cur = pos
    return cur


def poll(q, outdir, name, ok, tries=6, delay=0.8):
    """Повторять снимок, пока ok(кадр) не станет истинным: под TCG без KVM
    гость перерисовывает экран с задержкой в 1-3 секунды."""
    img = None
    for _ in range(tries):
        _, _, img = shot(q, outdir, name)
        if ok(img):
            break
        time.sleep(delay)
    return img


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    qmp_path, outdir = sys.argv[1:3]
    os.makedirs(outdir, exist_ok=True)
    q = QMP(qmp_path)

    # 0. Под TCG без KVM страница Firefox рисуется не сразу: несколько секунд
    # после «keys removed» видны только панель браузера и строка меню, а фон
    # страницы чёрный. Ждём отрисовки центральной области (до 120 с), слегка
    # шевеля мышь, чтобы разбудить перерисовку.
    t0 = time.time()
    while True:
        w, h, base = shot(q, outdir, "1-base")
        frac = nonblack_fraction(base, w, h)
        if frac >= 0.05 or time.time() - t0 >= 120:
            break
        rel(q, 2, 0)
        rel(q, -2, 0)
        time.sleep(2)
    print("экран %dx%d" % (w, h))
    print("страница отрисована через %d с (непустых сэмплов в центре %.2f)"
          % (time.time() - t0, frac))
    # Порог «заметное изменение экрана» — 1.5% пикселей, чтобы не зависеть
    # от разрешения (меню Apple занимает ~3.5% экрана 1440x900).
    TH = w * h * 15 // 1000

    # 2. движение мыши
    for _ in range(8):
        rel(q, 50, 30)
        time.sleep(0.03)
    time.sleep(1.0)
    _, _, moved = shot(q, outdir, "2-mouse-moved")
    d_move = diff_px(base, moved)
    print("движение мыши: изменилось пикселей %d" % d_move)

    # 3. клик по кнопке Apple: прямоугольник 4..36 x 0..22 в menubar самой страницы,
    # а страница в Firefox начинается на CHROME_TOP px ниже верха экрана.
    # Курсор паркуем в (0,0) и наводим по кадру (aim_cursor), затем кликаем.
    ok_apple = False
    apple = None
    park(q)
    empty = shot(q, outdir, "3-parked")[2]
    # Целимся пятном курсора чуть правее/ниже центра кнопки: сама стрелка
    # (её остриё — точка клика) находится в левом верхнем углу пятна.
    cur = aim_cursor(q, outdir, empty, w, h, (24, CHROME_TOP + 14))
    print("курсор наведён на %s (цель 24,%d, кнопка Apple в странице: x 4..36, y %d..%d)"
          % (cur, CHROME_TOP + 14, CHROME_TOP, CHROME_TOP + 22))
    button(q, True)
    time.sleep(0.1)
    button(q, False)
    img = poll(q, outdir, "3-apple-menu",
               lambda im: band_diff(base, im, w, 0.0, 0.2) >= TH)
    d = diff_px(base, img)
    d_left = band_diff(base, img, w, 0.0, 0.2)
    print("клик по Apple: изменилось пикселей %d (в левой полосе %d)" % (d, d_left))
    ok_apple = d_left >= TH
    apple = img

    # 3b. Escape должна закрыть меню Apple (обработчик в самой странице).
    # Если не закрыла — клавиши не доходят до страницы Firefox.
    key(q, "esc", True)
    time.sleep(0.08)
    key(q, "esc", False)
    esc = poll(q, outdir, "3b-after-escape",
               lambda im: diff_px(apple, im) >= TH // 4 and diff_px(base, im) < TH)
    d_esc = diff_px(apple, esc)
    ok_esc = d_esc >= TH // 4 and diff_px(base, esc) < TH
    print("Escape закрыла меню Apple: изменилось пикселей %d (от базового кадра %d)"
          % (d_esc, diff_px(base, esc)))
    ref = esc if ok_esc else apple
    if ok_esc:
        # меню закрылось — открыть его снова тем же кликом (курсор ещё на кнопке)
        button(q, True)
        time.sleep(0.1)
        button(q, False)
        again = poll(q, outdir, "3c-apple-menu-again",
                     lambda im: band_diff(esc, im, w, 0.0, 0.2) >= TH)
        print("меню Apple повторно: изменилось пикселей %d (в левой полосе %d)"
              % (diff_px(esc, again), band_diff(esc, again, w, 0.0, 0.2)))
        ref = again

    # 4. Ctrl+Space — Spotlight (в самой странице). Окно Spotlight появляется
    # по центру, поэтому смотрим только среднюю полосу: так поздний кадр
    # с меню Apple слева не сойдёт за открывшийся Spotlight.
    key(q, "ctrl", True)
    time.sleep(0.05)
    key(q, "spc", True)
    time.sleep(0.1)
    key(q, "spc", False)
    key(q, "ctrl", False)
    spot = poll(q, outdir, "4-spotlight",
                lambda im: band_diff(ref, im, w, 0.2, 0.8) >= TH)
    d_spot = diff_px(ref, spot)
    d_spot_mid = band_diff(ref, spot, w, 0.2, 0.8)
    print("Ctrl+Space через input-send-event: изменилось пикселей %d (в центре экрана %d)"
          % (d_spot, d_spot_mid))
    ok_space = d_spot_mid >= TH

    # 4b. Если не сработало — тот же Ctrl+Space через QMP send-key
    prev = spot
    if not ok_space:
        # В QEMU 8.x send-key принимает KeyValue: {"type": "qcode", "data": ...}
        try:
            q.cmd("send-key", keys=[{"type": "qcode", "data": "ctrl"},
                                    {"type": "qcode", "data": "spc"}],
                  **{"hold-time": 100})
        except RuntimeError as e:
            print("send-key не сработал: %s" % e)
        spot2 = poll(q, outdir, "4-spotlight-send-key",
                     lambda im: band_diff(ref, im, w, 0.2, 0.8) >= TH)
        d_spot2 = diff_px(ref, spot2)
        d_spot2_mid = band_diff(ref, spot2, w, 0.2, 0.8)
        print("Ctrl+Space через send-key: изменилось пикселей %d (в центре экрана %d)"
              % (d_spot2, d_spot2_mid))
        prev = spot2
        if d_spot2_mid >= TH:
            ok_space = True

    # 5. Диагностика клавиатуры мимо Firefox: Alt+Tab показывает
    # переключатель окон openbox, если клавиши до X доходят вообще.
    d_alt_tab = 0
    if not ok_space:
        key(q, "alt", True)
        time.sleep(0.05)
        key(q, "tab", True)
        time.sleep(0.1)
        key(q, "tab", False)
        time.sleep(0.5)
        _, _, alt = shot(q, outdir, "5-alt-tab")
        key(q, "alt", False)
        d_alt_tab = diff_px(prev, alt)
        print("Alt+Tab (переключатель openbox): изменилось пикселей %d" % d_alt_tab)

    # 6. Самая нижняя проверка: Ctrl+Alt+F1 переключает виртуальный терминал
    # (это делает сам X через ядро). Если экран не изменился — клавиши не
    # доходят даже до ядра.
    d_vt = 0
    if not ok_space:
        key(q, "ctrl", True)
        key(q, "alt", True)
        time.sleep(0.05)
        key(q, "f1", True)
        time.sleep(0.1)
        key(q, "f1", False)
        key(q, "alt", False)
        key(q, "ctrl", False)
        time.sleep(1.5)
        _, _, vt1 = shot(q, outdir, "6-vt1-after-ctrl-alt-f1")
        d_vt = diff_px(prev, vt1)
        print("Ctrl+Alt+F1 (переключение терминала ядром): изменилось пикселей %d" % d_vt)
        # вернуться на vt7
        key(q, "ctrl", True)
        key(q, "alt", True)
        time.sleep(0.05)
        key(q, "f7", True)
        time.sleep(0.1)
        key(q, "f7", False)
        key(q, "alt", False)
        key(q, "ctrl", False)
        time.sleep(2.0)
        _, _, vt7 = shot(q, outdir, "7-vt7-back")
        print("Возврат на vt7: изменилось пикселей %d" % diff_px(vt1, vt7))

    ok = True
    if d_move < 40:
        print("ОШИБКА: курсор не сдвинулся — мышь в гостя не доходит")
        ok = False
    if not ok_apple:
        print("ОШИБКА: меню Apple не открылось — клик не работает")
        ok = False
    if not ok_space:
        print("ОШИБКА: Spotlight не открылся — клавиатура не работает")
        if not ok_esc:
            print("  (Escape не закрыла меню Apple: клавиши не доходят до страницы Firefox)")
        elif d_vt >= 5000:
            print("  (Ctrl+Alt+F1 сработал: клавиши доходят до ядра и X, но не до страницы)")
        elif d_alt_tab >= 100:
            print("  (Alt+Tab сработал: клавиши до X доходят, но не до окна Firefox)")
        else:
            print("  (ни Alt+Tab, ни Ctrl+Alt+F1: клавиши не доходят до ядра)")
        ok = False
    print("SMOKE INPUT: " + ("OK — мышь, клик и клавиатура работают" if ok else "FAILED"))

    # 7. Кнопка питания (ACPI, как VMware «Shut Down Guest»): система должна
    # выключиться, а QEMU — завершиться (сокет QMP закроется).
    ok_power = False
    if ok:
        try:
            q.cmd("system_powerdown")
        except (RuntimeError, EOFError, OSError) as e:
            print("system_powerdown не сработал: %s" % e)
        q.s.settimeout(3)
        deadline = time.time() + 90
        while time.time() < deadline:
            try:
                q.cmd("query-status")
            except (EOFError, OSError):
                ok_power = True
                break
            time.sleep(2)
        print("ACPI power button: " + ("гость выключился, QEMU завершился" if ok_power
                                      else "гость не выключился за 90 с"))
    print("SMOKE POWER: " + ("OK" if ok_power else "FAILED"))
    sys.exit(0 if (ok and ok_power) else 1)


if __name__ == "__main__":
    main()
