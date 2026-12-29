Mac OS X 10.3 Panther (live)

This CD boots a recreation of the Mac OS X 10.3 Panther desktop
(1920x1080 where the video BIOS offers it, otherwise the nearest
supported mode; Aqua wallpaper, brushed metal menu bar, glass Dock) as a
full-screen Firefox ESR session themed as Safari 1.0 (gray title bar with
traffic lights, rounded white address field, search field with magnifier,
bookmark bar). It runs entirely from CD/RAM: nothing is installed on the
disk and nothing is changed.

In VMware Workstation, click inside the virtual screen or press Ctrl+G so
that VMware sends the mouse and keyboard to the guest (until then the
status bar shows "To direct input to this VM, click inside or press
Ctrl+G" and your input goes to the host). Full screen: Ctrl+Alt+Enter;
release input back to the host: Ctrl+Alt. VMware Tools are not needed.

Power: Apple menu > "Shut Down..." and "Restart..." really power off and
reboot the virtual machine, and the VM's own power button (VMware "Shut Down
Guest", ACPI) powers it off too. "Log Out" shows a local login overlay.

BIOS boot only. x86_64. No network inside the guest. Settings are kept only
until you power off the VM.

Base: Alpine Linux 3.23 + Xorg (vesa) + Openbox + Firefox ESR (Safari 1.0 look).
Desktop page: /opt/snowleopard/index.html (single self-contained HTML file).

Source: https://github.com/Maxim-Metal-Cat/snow-leopard-10.6
