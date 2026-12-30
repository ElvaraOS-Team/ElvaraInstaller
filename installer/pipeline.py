"""Shared installation sequence for the GUI and both CLIs."""
import os
import re
from pathlib import Path
from . import disk, system

STAGES = ("Partition", "Mount", "Base system", "Accounts and bootloader",
          "Desktop and drivers", "Verify boot files", "Done")


def refresh_boot(target):
    system.arch_chroot(target, ["mkinitcpio", "-P"])
    system.arch_chroot(target, ["grub-mkconfig", "-o", "/boot/grub/grub.cfg"])
    boot = Path(target) / "boot"
    for name in ("vmlinuz-linux-zen", "initramfs-linux-zen.img", "grub/grub.cfg"):
        file = boot / name
        if not file.is_file() or not file.stat().st_size:
            raise RuntimeError(f"Missing boot file: {file}")
    cfg = (boot / "grub/grub.cfg").read_text(errors="replace")
    if not all(name in cfg for name in ("vmlinuz-linux-zen", "initramfs-linux-zen.img")):
        raise RuntimeError("GRUB configuration does not reference linux-zen and its initramfs")


def install(*, root, esp, device, mode, username, password, hostname, timezone,
            keyboard, mirrors, custom, progress, wipe=False, add=False, size=None):
    target = "/mnt"
    if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", username) or username == "root":
        raise ValueError("Invalid account name")
    if not password or any(c in password for c in "\r\n\0"):
        raise ValueError("Invalid password")
    if mode not in ("boot", "uefi", "uefi32") or (mode != "boot" and not (esp or wipe or add)):
        raise ValueError("Invalid boot mode or missing EFI partition")
    progress(0)
    if os.path.ismount(target):
        raise RuntimeError("/mnt is already mounted. Unmount the previous installation first.")
    root, esp = disk.prepare(device, mode, root, esp, wipe, add, size)
    progress(1)
    try:
        disk.mount_disk(root, esp)
        progress(2)
        if mirrors:
            system.configure_mirrors()
        system.install_base(target)
        system.generate_fstab(target)
        progress(3)
        def run(*args):
            system.arch_chroot(target, list(args))

        system.write_file(target, "/etc/locale.gen", "zh_CN.UTF-8 UTF-8\n", "a")
        run("locale-gen")
        run("ln", "-sf", f"/usr/share/zoneinfo/{timezone}", "/etc/localtime")
        for name, value in {
            "locale.conf": "LANG=zh_CN.UTF-8",
            "hostname": hostname,
            "hosts": f"127.0.0.1 localhost\n::1 localhost\n127.0.1.1 {hostname}.localdomain {hostname}",
            "vconsole.conf": f"KEYMAP={keyboard}",
        }.items():
            system.write_file(target, "/etc/" + name, value + "\n")
        system.create_user(target, username)
        for user in (username, "root"):
            system.set_passwd(target, user, password)
        system.write_file(target, "/etc/sudoers.d/wheel", "%wheel ALL=(ALL:ALL) ALL\n")
        os.chmod(target + "/etc/sudoers.d/wheel", 0o440)
        run("systemctl", "enable", "NetworkManager")
        if mode == "boot":
            run("grub-install", "--target=i386-pc", device)
        else:
            arch = "x86_64" if mode == "uefi" else "i386"
            run("grub-install", f"--target={arch}-efi", "--efi-directory=/boot", "--bootloader-id=GRUB")
        refresh_boot(target)
        progress(4)
        warnings = custom.run(target, username=username) or []
        progress(5)
        refresh_boot(target)
    finally:
        system.umount_all()
    progress(6)
    return warnings
