#!/usr/bin/env bash
# Mac OS X 10.3 Panther — сборка загрузочного live-ISO на базе Alpine Linux.
#
# Берётся официальный alpine-minirootfs, в chroot ставятся Xorg (vesa),
# Openbox, Firefox ESR (переодетый в Safari) и шрифты, внутрь кладётся index.html — веб-рабочий стол
# в стиле Mac OS X 10.3 Panther. Система пакуется в squashfs, вокруг неё
# собирается свой initramfs (busybox-static + нужные модули ядра) и ISO
# с BIOS-загрузкой через isolinux (isohybrid).
#
# Запускать от root:  sudo bash iso/build-iso.sh
# Переменные: PANTHER_BUILD_DIR (по умолчанию iso/build), PANTHER_OUT_DIR (dist/).

set -euo pipefail

HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "$HERE/.." && pwd)"
WORK="${PANTHER_BUILD_DIR:-$HERE/build}"
OUT_DIR="${PANTHER_OUT_DIR:-$PROJECT_DIR/dist}"
OUT_NAME="macosx-10.3-panther-amd64.iso"
VOLID="MACOSX_103_PANTHER"

ALPINE_BRANCH="v3.23"
ALPINE_MIRROR="https://dl-cdn.alpinelinux.org/alpine"
ALPINE_MINIROOTFS="$ALPINE_MIRROR/$ALPINE_BRANCH/releases/x86_64/alpine-minirootfs-3.23.8-x86_64.tar.gz"
ALPINE_MINIROOTFS_SHA256="56e2810205c17a5dff78cdd7b2c2af4ccdef16f18d765d5bb0f527438b136676"
ALPINE_REPO="$ALPINE_MIRROR/$ALPINE_BRANCH"

# Пакеты live-системы. Xorg — только vesa/fbdev (BIOS-загрузка без KMS),
# шрифты — Liberation (метрики Arial) и DejaVu как замена Lucida Grande.
PKGS="alpine-base linux-lts busybox-static xorg-server xf86-video-vesa xf86-video-fbdev
      xf86-input-libinput xf86-input-evdev eudev dbus openbox firefox-esr fontconfig
      font-dejavu ttf-liberation font-misc-misc font-alias xkeyboard-config xkbcomp
      xinput xrandr xdpyinfo xprop xwininfo xdotool xev acpid"

# Модули ядра, нужные в initramfs, чтобы найти CD и смонтировать squashfs
# (порядок загрузки считается через modprobe --show-depends).
# Ввод: в linux-lts Alpine evdev, psmouse, mousedev и usbhid — модули, а udev
# сам по modalias их не поднимает (в /dev/input тогда пусто и Xorg без ввода).
# USB-контроллеры нужны для USB-клавиатуры/мыши (в т.ч. виртуальных в VMware).
# button (ACPI) — модуль: без него кнопка питания (VMware «Shut Down Guest»,
# system_powerdown у QEMU) не даёт события, и acpid ничего не видит.
INITRAMFS_MODULES="loop iso9660 squashfs sr_mod ata_piix ata_generic ahci
                   virtio_blk virtio_pci virtio_scsi
                   evdev psmouse mousedev
                   usbhid hid-generic uhci-hcd ehci-pci xhci-pci
                   button"

ROOTFS="$WORK/rootfs"
INITRAMFS="$WORK/initramfs"
ISODIR="$WORK/iso"

log() { echo "▸ $*"; }
die() { echo "✗ $*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "запускать от root: sudo bash iso/build-iso.sh"
for t in curl tar chroot mksquashfs xorriso cpio modprobe zstd gzip; do
  command -v "$t" >/dev/null 2>&1 || die "нет утилиты: $t"
done

rm -rf "$ROOTFS" "$INITRAMFS" "$ISODIR"
mkdir -p "$ROOTFS" "$INITRAMFS/bin" "$ISODIR/boot" "$ISODIR/isolinux" "$ISODIR/live" "$OUT_DIR"

# --- 1. minirootfs Alpine --------------------------------------------------
log "скачиваю alpine-minirootfs (Alpine $ALPINE_BRANCH)"
curl -fsSL --retry 3 -o "$WORK/minirootfs.tar.gz" "$ALPINE_MINIROOTFS"
echo "$ALPINE_MINIROOTFS_SHA256  $WORK/minirootfs.tar.gz" | sha256sum -c -
tar -xzf "$WORK/minirootfs.tar.gz" -C "$ROOTFS"
cp -L /etc/resolv.conf "$ROOTFS/etc/resolv.conf"

# --- 2. chroot: apk add ---------------------------------------------------
log "ставлю пакеты в chroot (firefox-esr, xorg, шрифты)"
mount --bind /proc "$ROOTFS/proc"
mount --bind /sys "$ROOTFS/sys"
mount --bind /dev "$ROOTFS/dev"
cleanup() {
  umount "$ROOTFS/proc" "$ROOTFS/sys" "$ROOTFS/dev" 2>/dev/null || true
  umount -R "$ROOTFS" 2>/dev/null || true
}
trap cleanup EXIT

printf '%s\n' "$ALPINE_REPO/main" "$ALPINE_REPO/community" > "$ROOTFS/etc/apk/repositories"
chroot "$ROOTFS" /sbin/apk update
# shellcheck disable=SC2086
chroot "$ROOTFS" /sbin/apk add --no-cache $PKGS
umount "$ROOTFS/proc" "$ROOTFS/sys" "$ROOTFS/dev"

KVER="$(ls "$ROOTFS/lib/modules" | head -1)"
[ -n "$KVER" ] || die "не найдена версия ядра в rootfs/lib/modules"
log "ядро: $KVER"

KERNEL="$ROOTFS/boot/vmlinuz-lts"
[ -f "$KERNEL" ] || KERNEL="$(echo "$ROOTFS"/boot/vmlinuz* | awk '{print $1}')"
[ -f "$KERNEL" ] || die "ядро не найдено в rootfs/boot"
cp "$KERNEL" "$ISODIR/boot/vmlinuz"

# --- 3. файлы нашего дистрибутива в rootfs --------------------------------
install -m 0755 "$HERE/snow-init" "$ROOTFS/sbin/snow-init"
install -D -m 0644 "$HERE/xorg.conf" "$ROOTFS/etc/X11/xorg.conf"
install -D -m 0644 "$PROJECT_DIR/index.html" "$ROOTFS/opt/snowleopard/index.html"
install -D -m 0755 "$HERE/snowctl" "$ROOTFS/usr/local/bin/snowctl"

# Профиль Firefox (вид Safari 5) + AutoConfig, который убирает «браузерные» горячие клавиши.
# template — шаблон, snow-init копирует его в tmpfs-профиль при загрузке.
install -d -m 0755 "$ROOTFS/opt/snowleopard/firefox-profile/chrome"
install -m 0644 "$HERE/firefox/user.js" "$ROOTFS/opt/snowleopard/firefox-profile/user.js"
install -m 0644 "$HERE/firefox/chrome/userChrome.css" "$ROOTFS/opt/snowleopard/firefox-profile/chrome/userChrome.css"
FF_DIR=""
for d in "$ROOTFS"/usr/lib/firefox*; do
  [ -f "$d/application.ini" ] && FF_DIR="$d" && break
done
[ -n "$FF_DIR" ] || die "не найден каталог установки firefox (application.ini)"
install -d -m 0755 "$FF_DIR/defaults/pref"
install -m 0644 "$HERE/firefox/autoconfig/defaults/pref/autoconfig.js" "$FF_DIR/defaults/pref/autoconfig.js"
install -m 0644 "$HERE/firefox/autoconfig/snow.cfg" "$FF_DIR/snow.cfg"
log "профиль Firefox: $FF_DIR"

# чистим лишнее: ядро/initramfs уже вынесены, кэш apk не нужен
rm -rf "$ROOTFS/boot" "$ROOTFS/var/cache/apk/"* "$ROOTFS/usr/share/man/"* 2>/dev/null || true

# --- 4. initramfs ---------------------------------------------------------
log "собираю initramfs"
BB="$ROOTFS/bin/busybox.static"
[ -f "$BB" ] || die "нет busybox-static"
install -m 0755 "$BB" "$INITRAMFS/bin/busybox"
install -m 0755 "$HERE/init" "$INITRAMFS/init"

if [ ! -f "$ROOTFS/lib/modules/$KVER/modules.dep" ]; then
  log "нет modules.dep — запускаю depmod"
  depmod -a -b "$ROOTFS" "$KVER" || true
fi

MODPATHS="$WORK/modpaths"
: > "$MODPATHS"
for m in $INITRAMFS_MODULES; do
  modprobe --show-depends --set-version "$KVER" --dirname "$ROOTFS" "$m" 2>/dev/null \
    | awk '$1 == "insmod" { print $2 }' >> "$MODPATHS" || echo "! модуль $m не найден, пропускаю" >&2
done
awk '!seen[$0]++' "$MODPATHS" > "$MODPATHS.uniq"
[ -s "$MODPATHS.uniq" ] || die "список модулей initramfs пуст"
while read -r p; do
  [ -n "$p" ] || continue
  p="${p#"$ROOTFS"}"
  src="$ROOTFS$p"
  [ -f "$src" ] || die "нет файла модуля: $p"
  rel="${p#/lib/modules/$KVER/}"
  outrel="${rel%.zst}"
  outrel="${outrel%.gz}"
  dst="$INITRAMFS/lib/modules/$KVER/$outrel"
  mkdir -p "$(dirname "$dst")"
  case "$p" in
    *.zst) zstd -d -q -c "$src" > "$dst" ;;
    *.gz)  zcat "$src" > "$dst" ;;
    *)     cp "$src" "$dst" ;;
  esac
  echo "/lib/modules/$KVER/$outrel" >> "$INITRAMFS/modules.list"
done < "$MODPATHS.uniq"
log "модулей в initramfs: $(wc -l < "$INITRAMFS/modules.list")"

(cd "$INITRAMFS" && find . | cpio -o -H newc -R 0:0 --quiet | gzip -9) > "$ISODIR/boot/initramfs.gz"
log "initramfs: $(du -h "$ISODIR/boot/initramfs.gz" | cut -f1)"

# --- 5. squashfs ----------------------------------------------------------
log "пакую squashfs (gzip)"
mksquashfs "$ROOTFS" "$ISODIR/live/rootfs.squashfs" \
  -comp gzip -b 262144 -all-root -noappend -quiet -processors "$(nproc)"
log "squashfs: $(du -h "$ISODIR/live/rootfs.squashfs" | cut -f1)"

# --- 6. ISO ---------------------------------------------------------------
log "собираю ISO (isolinux + isohybrid)"
cp "$HERE/isolinux.cfg" "$ISODIR/isolinux/isolinux.cfg"
cp "$HERE/README.txt" "$ISODIR/README.txt"
# ищем файлы загрузчика, не полагаясь на точные пути в дистрибутиве хоста
find_first() {
  local f
  for f in "$@"; do
    if [ -f "$f" ]; then echo "$f"; return 0; fi
  done
  return 1
}
ISOLINUX_BIN="$(find_first /usr/lib/ISOLINUX/isolinux.bin /usr/lib/syslinux/isolinux.bin /usr/share/syslinux/isolinux.bin)" \
  || die "нет isolinux.bin (пакет isolinux)"
ISOHDPFX="$(find_first /usr/lib/ISOLINUX/isohdpfx.bin /usr/lib/syslinux/mbr/isohdpfx.bin \
  /usr/lib/syslinux/isohdpfx.bin /usr/share/syslinux/isohdpfx.bin)" \
  || die "нет isohdpfx.bin (пакет isolinux)"
cp "$ISOLINUX_BIN" "$ISODIR/isolinux/isolinux.bin"
for f in ldlinux.c32 libcom32.c32 libutil.c32 menu.c32; do
  src="$(find_first "/usr/lib/syslinux/modules/bios/$f" "/usr/lib/ISOLINUX/$f" "/usr/lib/syslinux/$f" "/usr/share/syslinux/$f")" \
    || die "нет $f (пакет syslinux-common)"
  cp "$src" "$ISODIR/isolinux/$f"
done

xorriso -as mkisofs -o "$OUT_DIR/$OUT_NAME" \
  -V "$VOLID" -r -J -joliet-long \
  -isohybrid-mbr "$ISOHDPFX" \
  -b isolinux/isolinux.bin -c isolinux/boot.cat \
  -no-emul-boot -boot-load-size 4 -boot-info-table \
  "$ISODIR" >/dev/null
log "готово: $OUT_DIR/$OUT_NAME ($(du -h "$OUT_DIR/$OUT_NAME" | cut -f1))"
