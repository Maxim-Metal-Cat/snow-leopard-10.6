# Snow Leopard 10.6 — рабочий стол Mac OS X 10.6 в браузере и на live-ISO

Воссоздание рабочего стола Mac OS X 10.6 Snow Leopard: галактические обои,
прозрачное меню-бар (часы, Spotlight), стеклянный 3D-Dock с увеличением,
окна приложений. Всё оформление — оригинальная графика, написанная с нуля
(SVG-иконки, canvas-обои); код и ресурсы Apple не используются.

## Что в репозитории

- `index.html` — самодостаточный веб-рабочий стол: один файл, без сети и
  зависимостей. Открывается двойным щелчком в любом современном браузере.
- `iso/` — рецепт загрузочного live-ISO: Alpine Linux + Xorg (vesa) +
  Openbox + Firefox ESR в kiosk-режиме с этим рабочим столом. Firefox
  оформлен под Safari 5 той эпохи: серая панель с «светофором» и заголовком,
  белая скруглённая адресная строка, поле поиска с лупой, панель закладок.
  - `iso/build-iso.sh` — сборка (Alpine minirootfs в chroot → squashfs +
    свой initramfs на busybox → ISO с isolinux/isohybrid).
  - `iso/init`, `iso/snow-init` — initramfs и запуск сессии.
  - `iso/firefox/` — профиль Firefox (`user.js`, `chrome/userChrome.css`) и
    AutoConfig (`autoconfig/`), который убирает браузерные горячие клавиши
    (Ctrl+W, Ctrl+T, Ctrl+N, Ctrl+Q, F11, Ctrl+J…), чтобы они не выдавали,
    что под рабочим столом — браузер.
  - `iso/snowctl` — локальная точка управления (`127.0.0.1:7474`): по ней
    пункты Apple → «Shut Down…» и «Restart…» действительно выключают и
    перезагружают машину.
  - `iso/xorg.conf`, `iso/isolinux.cfg`, `iso/README.txt`.
- `.github/workflows/build-iso.yml` — сборка ISO в GitHub Actions
  (запуск вручную: Actions → «Сборка ISO Snow Leopard 10.6» → Run workflow).

## ISO

Скачать: Actions → «Сборка ISO Snow Leopard 10.6» → нужный запуск →
раздел **Artifacts** → `snow-leopard-10.6-amd64` (≈1,2 ГБ). Там же артефакт
`snow-leopard-screenshot` — четыре кадра из QEMU: рабочий стол, курсор после
движения мыши, открытое меню Apple после клика и Spotlight после Ctrl+Space.
Так курительный запуск проверяет, что мышь и клавиатура в гостя доходят.
Артефакты хранятся 14 дней; чтобы получить свежий ISO, запустите workflow
заново.

Запуск в QEMU (BIOS, x86_64):

```sh
qemu-system-x86_64 -m 2048 -cdrom snow-leopard-10.6-amd64.iso
```

Или записать на CD/DVD/флешку (`dd if=...iso of=/dev/sdX bs=4M`).

Запуск в VMware Workstation (гость «Other Linux 3.x» или «Other Linux 6.x», BIOS):

1. После включения щёлкните мышью внутрь экрана виртуальной машины или
   нажмите `Ctrl+G` — так VMware передаёт мышь и клавиатуру гостю. Пока в
   строке состояния написано «To direct input to this VM, click inside or
   press Ctrl+G», ввод уходит в хост, и в госте ничего не нажимается.
2. Полный экран — `Ctrl+Alt+Enter`, вернуть ввод хосту — `Ctrl+Alt`.
3. VMware Tools не нужны: мышь и клавиатура в госте — обычные PS/2-устройства,
   кнопку «Install Tools» нажимать не надо.

Что делает система при загрузке: ядро Alpine Linux → initramfs находит
ISO, грузит модули (loop, iso9660, squashfs, ata/virtio) → squashfs как
корень → udev, dbus → Xorg (режим по возможностям VBE: 1920x1080,
1440x900 или 1280x800 — в VMware и QEMU он разный) → Firefox ESR в kiosk-режиме открывает
`/opt/snowleopard/index.html`. Всё работает с CD/RAM, диск не трогается.

Питание: Apple → «Shut Down…» и «Restart…» действительно выключают и
перезагружают виртуальную машину (страница вызывает локальный `snowctl` →
`poweroff -f` / `reboot -f`). Кнопка питания самой ВМ (VMware «Shut Down
Guest», ACPI) тоже выключает систему. «Log Out» показывает локальную
заставку входа. В обычном браузере (без ISO) эти пункты просто рисуют
заставку, как и раньше.

Ограничения: только BIOS-загрузка (без UEFI), сеть в гостевой системе не
настраивается, на реальном железе нужен VESA-совместимый видеоадаптер.

## Сборка ISO локально

Нужны root и `xorriso squashfs-tools isolinux syslinux-common kmod zstd`:

```sh
sudo bash iso/build-iso.sh
```

Результат — `dist/snow-leopard-10.6-amd64.iso`.
