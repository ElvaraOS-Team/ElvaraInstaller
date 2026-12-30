"""Offline tests. No mounting, package installation, sudo or user changes."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from custom.custom import CustomInstaller
from installer import desktops, pipeline, shorin, system
from installer.target import Target, FINGERPRINT

RES = Path(__file__).parent / "custom/shorin-arch-setup"


class Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in ("etc/sudoers.d", "etc/default", "var/tmp", "usr/share/wayland-sessions"):
            (self.root / name).mkdir(parents=True)
        (self.root / "etc/pacman.conf").write_text("[options]\n")
        (self.root / "etc/default/grub").write_text("")
        self.t = Target(self.root, RES, "demo")
        self.commands = []
        self.enterContext(patch.object(system, "_log"))
        self.enterContext(patch.object(system, "arch_chroot",
                                       side_effect=lambda _, cmd: self.commands.append(cmd)))
        self.enterContext(patch.object(Target, "query", side_effect=self.query))
        self.enterContext(patch.object(shorin, "branding"))

    def query(self, *args):
        return {"getent": "demo:x:1000:1000::/home/demo:/bin/bash", "env": "demo P 2026",
                "gpg": "pub:\nfpr:::::::::" + FINGERPRINT, "chwd": "--build-user",
                "systemctl": "enabled" if "is-enabled" in args else "graphical.target"}[args[0]]

    def test_profiles(self):
        self.assertEqual(set(desktops.PROFILES), {x[0] for x in CustomInstaller.DESKTOP_OPTIONS})
        for key, profile in desktops.PROFILES.items():
            with self.subTest(desktop=key):
                shorin.preflight(RES, key, apps=True)
                self.commands.clear()
                if profile.session:
                    (self.root / f"usr/share/wayland-sessions/{profile.session}.desktop").write_text("test")
                shorin.install(self.root, RES, "demo", key)
                self.assertFalse(list((self.root / "etc/sudoers.d").iterdir()))
                self.assertFalse(list((self.root / "var/tmp").iterdir()))
                self.assertFalse(any("install.sh" in str(cmd) for cmd in self.commands))
                self.assertFalse(any("/root/shorin" in str(cmd) for cmd in self.commands))
                if profile.session:
                    self.assertIn(["systemctl", "enable", profile.manager], self.commands)
                else:
                    self.assertFalse(any("yay" in cmd for cmd in self.commands))

    def test_resource_preflight(self):
        with self.assertRaises(FileNotFoundError):
            shorin.preflight(self.root, "kde")

    def test_manual_efi_before_format(self):
        from installer import disk
        root = dict(type="part", name="sda2")
        esp = dict(type="part", name="sda1", parttype="0xef", fstype="vfat")
        data = {"blockdevices": [dict(type="disk", name="sda", children=[root, esp])]}
        args = ("/dev/sda", "uefi", "/dev/sda2", "/dev/sda1", False, False)
        with patch.object(disk, "get_disk_data", return_value=data), patch.object(disk, "_run") as run:
            for bad in [dict(fstype="ext4"), dict(parttype="0x83"), dict(children=[{}])]:
                with patch.dict(esp, bad), self.assertRaises(ValueError):
                    disk.prepare(*args)
            with patch.dict(root, parttype="0xEF"), self.assertRaises(ValueError):
                disk.prepare(*args)
            run.assert_not_called()
            self.assertEqual(disk.prepare(*args), args[2:4])

    def test_mirrors_keep_fallback(self):
        path = self.root / "mirrorlist"
        path.write_text("Server = https://backup/$repo/os/$arch")
        system.configure_mirrors(path)
        system.configure_mirrors(path)
        lines = path.read_text().splitlines()
        self.assertIn("ustc", lines[0])
        self.assertIn("backup", lines[-1])
        self.assertEqual(len(lines), len(set(lines)))

    def test_busy_disk(self):
        from installer import disk
        data = {"blockdevices": [{"type": "disk", "name": "sda", "children": [
            {"type": "part", "name": "sda1", "mountpoint": "/run/archiso/bootmnt"}]}]}
        with patch.object(disk, "get_disk_data", return_value=data), patch.object(disk, "_run") as run:
            with self.assertRaises(ValueError):
                disk.prepare("/dev/sda", "uefi", None, None, True, False)
            run.assert_not_called()

    def test_package_groups(self):
        base = shorin.package_groups(RES, "none", False)
        self.assertEqual(set(base), {"packages", "packages-storage", "packages-hardware"})
        self.assertIn("ntfs-3g", base["packages-storage"])
        self.assertNotIn("packages-extra", shorin.package_groups(RES, "kde", False))
        full = shorin.package_groups(RES, "kde", True)
        self.assertIn("dotnet-sdk", full["packages-extra"])
        self.assertIn("pipewire", full["packages-desktop"])
        names = sum(full.values(), [])
        self.assertEqual(len(names), len(set(names)))

    def test_isolate_optional_failure(self):
        installed = []
        def packages(names):
            if "broken" in names:
                raise subprocess.CalledProcessError(1, "pacman")
            installed.extend(names)
        with patch.object(self.t, "packages", side_effect=packages):
            shorin.install_tools(self.t, ["good", "broken", "other"])
        self.assertEqual(installed, ["good", "other"])
        self.assertEqual(self.t.warnings, ["Optional package failed: broken"])

    def test_account(self):
        for state in ("L", "NP", "", "unknown"):
            with patch.object(self.t, "query", side_effect=[self.query("getent"), "demo " + state]):
                with self.assertRaises(RuntimeError):
                    self.t.account()
        with patch.object(self.t, "query", return_value=""):
            with self.assertRaises(RuntimeError):
                self.t.account()
        with self.assertRaises(ValueError):
            Target(self.root, RES, "root")

    def test_missing_session(self):
        with self.assertRaisesRegex(RuntimeError, "Missing session"):
            desktops.verify(self.t, "kde")

    def test_invalid_key(self):
        with patch.object(self.t, "query", return_value="pub:\nfpr:::::::::bad"):
            with self.assertRaisesRegex(RuntimeError, "key mismatch"):
                self.t.repositories()
        self.assertFalse(any("pacman-key" in cmd for cmd in self.commands))

    def test_failure_cleanup(self):
        with patch.object(desktops, "configure", side_effect=RuntimeError("fixture")):
            with self.assertRaisesRegex(RuntimeError, "desktop kde"):
                shorin.install(self.root, RES, "demo", "kde")
        self.assertFalse(list((self.root / "etc/sudoers.d").iterdir()))
        report = json.loads((self.root / "var/log/elvara-install.json").read_text())
        self.assertEqual(report["result"], "failed")

    def test_applications(self):
        for filename in ("common-applist.txt", "kde-common-applist.txt"):
            self.assertTrue(shorin.application_list(RES / filename))
        with patch.object(self.t, "install", side_effect=subprocess.CalledProcessError(1, "yay")):
            shorin.applications(self.t, "kde")
        self.assertTrue(self.t.warnings)

    def test_sparse_partitions(self):
        from installer import disk
        self.enterContext(patch.object(disk, "get_disk_data", return_value={
            "blockdevices": [{"name": "mmcblk0", "type": "disk"}]}))
        m = disk.MIB
        before = {1: (m, 10*m), 3: (10*m, 100*m)}
        first = {**before, 2: (100*m, 1124*m)}
        last = {**first, 4: (1124*m, 4096*m)}
        with patch.object(disk, "_layout", side_effect=[(p, (100, 4096)) for p in (before, first, last)]), \
             patch.object(disk, "_run"), patch.object(disk, "create_filesystem") as fmt:
            paths = disk.prepare("/dev/mmcblk0", "uefi", None, None, False, True)
            self.assertEqual(paths, ("/dev/mmcblk0p4", "/dev/mmcblk0p2"))
            self.assertEqual([call.args[0] for call in fmt.call_args_list], list(reversed(paths)))
        with self.assertRaises(RuntimeError):
            disk._added(before, {**first, 3: (0, 1)}, 100, 1124)
        with patch.object(disk, "_run") as run:
            with self.assertRaises(ValueError):
                disk.prepare("disk", "uefi", "same", "same", False, False)
            run.assert_not_called()

    def test_contiguous_space(self):
        from installer import disk
        sample = ("BYT;\n/dev/sda:10737418240B:scsi:512:512:gpt:Example:;\n"
                  "1:17408B:1048575B:1031168B:free;\n"
                  "1:1048576B:2097151B:1048576B:ext4::;\n"
                  "1:2097152B:10737401343B:10735304192B:free;\n")
        with patch.object(disk.subprocess, "run", return_value=Mock(stdout=sample)):
            used, free = disk._layout("/dev/sda")
            self.assertEqual(used, {1: (1048576, 2097152)})
            self.assertEqual(free, (2, 10239))

    def test_optional_modules(self):
        with patch.object(self.t, "query", return_value="Windows Boot Manager"):
            shorin.optional_system(self.t, True, True)
        self.assertIn("wifi.backend=iwd", (self.root / "etc/NetworkManager/conf.d/iwd.conf").read_text())
        self.assertIn("GRUB_DISABLE_OS_PROBER=false", (self.root / "etc/default/grub").read_text())

    def test_kernel(self):
        boot = self.root / "boot"
        (boot / "grub").mkdir(parents=True)
        with self.assertRaisesRegex(RuntimeError, "Missing boot"):
            pipeline.refresh_boot(str(self.root))
        for name in ("initramfs-linux-zen.img", "vmlinuz-linux-zen"):
            (boot / name).write_text("test")
        (boot / "grub/grub.cfg").write_text("test")
        with self.assertRaisesRegex(RuntimeError, "GRUB"):
            pipeline.refresh_boot(str(self.root))
        (boot / "grub/grub.cfg").write_text("vmlinuz-linux-zen initramfs-linux-zen.img")
        pipeline.refresh_boot(str(self.root))

    def test_order_and_unmount(self):
        for mode in ("boot", "uefi", "uefi32"):
            for fail in (True, False):
                order = []
                with patch.object(pipeline, "disk"), patch.object(pipeline, "system") as ops, \
                     patch.object(pipeline, "os"), patch.object(pipeline, "refresh_boot",
                     side_effect=lambda _: order.append("boot")):
                    pipeline.disk.prepare.return_value = ("fake", "esp")
                    pipeline.os.path.ismount.return_value = False
                    custom = Mock()
                    def configure(*args, **kwargs):
                        order.append("desktop")
                        if fail:
                            raise RuntimeError("fixture")
                        return []
                    custom.run.side_effect = configure
                    kwargs = dict(root="fake", esp=None if mode == "boot" else "esp", device="disk",
                                  mode=mode, username="demo", password="fixture", hostname="elvara",
                                  timezone="UTC", keyboard="us", mirrors=False, custom=custom, progress=Mock())
                    if fail:
                        with self.assertRaisesRegex(RuntimeError, "fixture"):
                            pipeline.install(**kwargs)
                    else:
                        pipeline.install(**kwargs)
                    self.assertEqual(order, ["boot", "desktop"] + ([] if fail else ["boot"]))
                    ops.umount_all.assert_called_once()
                    custom.run.assert_called_once_with("/mnt", username="demo")


if __name__ == "__main__":
    unittest.main()
