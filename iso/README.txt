Snow Leopard 10.6 (live)

This CD boots a recreation of the Mac OS X 10.6 Snow Leopard desktop
(1280x800, galaxy wallpaper, transparent menu bar, glass Dock) as a
full-screen Chromium kiosk session. It runs entirely from CD/RAM: nothing
is installed on the disk and nothing is changed.

BIOS boot only. x86_64. No network inside the guest. Settings are kept only
until you power off the VM.

Base: Alpine Linux 3.23 + Xorg (vesa) + Openbox + Chromium.
Desktop page: /opt/snowleopard/index.html (single self-contained HTML file).

Source: https://github.com/Maxim-Metal-Cat/snow-leopard-10.6
