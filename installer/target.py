"""Python implementation of Shorin's fresh-install stages (upstream abd0af5)."""
import json
import re
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import system

FINGERPRINT = "8ED9ABE61CDBAABAC4B6A694C9218E60C13B4BA8"


class Target:
    def __init__(self, root, resources, user):
        if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user) or user == "root":
            raise ValueError("Invalid target account")
        self.root = Path(root)
        self.resources = Path(resources)
        self.user = user
        self.home = f"/home/{user}"
        self.warnings = []
        self.stage = "preflight"

    def run(self, *args):
        system.arch_chroot(str(self.root), list(args))

    def query(self, *args):
        return subprocess.run(["sudo", "arch-chroot", str(self.root), *args],
                              text=True, stdout=subprocess.PIPE, check=True,
                              stdin=subprocess.DEVNULL).stdout.strip()

    def as_user(self, *args):
        self.run("runuser", "-u", self.user, "--", "env", "-u", "DBUS_SESSION_BUS_ADDRESS",
                 "-u", "XDG_RUNTIME_DIR", "-C", self.home, f"HOME={self.home}",
                 "GIT_TERMINAL_PROMPT=0", *args)

    def warn(self, message):
        self.warnings.append(message)
        system._log(f"WARNING [{self.stage}] {message}")

    def account(self):
        fields = self.query("getent", "passwd", self.user).split(":")
        if (len(fields) != 7 or fields[0] != self.user or fields[5] != self.home
                or not 1000 <= int(fields[2]) < 60000):
            raise RuntimeError("Installer account or home directory mismatch")
        status = self.query("env", "LC_ALL=C", "passwd", "-S", self.user).split()
        if status[:2] != [self.user, "P"]:
            raise RuntimeError("Account locked or password missing. Check chpasswd.")
        self.run("test", "-d", self.home)
        self.as_user("test", "-w", self.home)

    def _download_retry(self, run, *args):
        # Retry failed transfers only. Never relax package signature checks.
        for attempt in range(1, 4):
            try:
                return run(*args)
            except subprocess.CalledProcessError as exc:
                lines = (exc.output or "").splitlines()
                errors = [line for line in lines if any(marker in line.lower() for marker in (
                    "operation too slow", "failed retrieving file", "failed to retrieve some files",
                    "could not retrieve some files", "无法获取某些文件", "无法下载文件",
                ))]
                if not errors:
                    raise
                system._log(f"[{self.stage}] {errors[0]}")
                if attempt == 3:
                    raise
                system.deprioritize_failed_mirrors(self.root, exc.output or "")
                system._log(f"软件包下载失败，{attempt * 5} 秒后重试 ({attempt + 1}/3)")
                time.sleep(attempt * 5)

    def packages(self, names):
        if names:
            self._download_retry(self.run, "pacman", "-S", "--needed", "--noconfirm", *names)

    def repositories(self):
        conf = self.root / "etc/pacman.conf"
        text = conf.read_text()
        if not re.search(r"^\[multilib\]", text, re.M):
            text += "\n[multilib]\nInclude = /etc/pacman.d/mirrorlist\n"
        if not re.search(r"^\[archlinuxcn\]", text, re.M):
            text += ("\n[archlinuxcn]\nServer = https://mirrors.ustc.edu.cn/archlinuxcn/$arch\n"
                     "Server = https://repo.archlinuxcn.org/$arch\n")
        conf.write_text(text)
        self._download_retry(self.run, "pacman", "-Syu", "--needed", "--noconfirm", "archlinuxcn-keyring")
        self.packages(["yay", "paru"])
        text = conf.read_text()
        if not re.search(r"^\[shorin-arch\]", text, re.M):
            key = "/var/lib/elvara/shorin-arch.asc"
            dest = self.root / key[1:]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.resources / "resources/shorin-arch/shorin-arch.asc", dest)
            lines = self.query("gpg", "--batch", "--with-colons", "--show-keys", key).splitlines()
            fingerprints = [s.split(":")[9] for s in lines if s.startswith("fpr:")]
            if (sum(s.startswith("pub:") for s in lines) != 1 or not fingerprints
                    or fingerprints[0] != FINGERPRINT):
                raise RuntimeError("Shorin repository key mismatch")
            self.run("pacman-key", "--add", key)
            self.run("pacman-key", "--lsign-key", FINGERPRINT)
            conf.write_text(text + "\n[shorin-arch]\nServer = https://repo.shorin.xyz/archlinux/$arch\n")
            try:
                self.run("pacman", "-Sy", "--noconfirm")
            except subprocess.CalledProcessError:
                conf.write_text(text)
                self.warn("Shorin repository unavailable. Falling back to AUR.")
                self.run("pacman", "-Sy", "--noconfirm")
        self._download_retry(self.run, "pacman", "-Su", "--noconfirm")

    @contextmanager
    def build_access(self):
        # No password in argv, config files or environment. Remove on every exit.
        rule = self.root / "etc/sudoers.d/zz-elvara-build"
        handle = rule.open("x")
        try:
            with handle:
                expiry = (datetime.now(timezone.utc) + timedelta(hours=12)).strftime("%Y%m%d%H%M%SZ")
                handle.write(f"{self.user} ALL=(root) NOTAFTER={expiry} NOPASSWD: /usr/bin/pacman\n")
            rule.chmod(0o440)
            self.run("visudo", "-c")
            self.as_user("sudo", "-n", "/usr/bin/pacman", "--version")
            yield
        finally:
            try:
                rule.unlink(missing_ok=True)
            except PermissionError:
                rule.chmod(0o600)
                rule.unlink()

    def install(self, packages):
        names = list(dict.fromkeys(packages.split()))
        if not names:
            return
        self._download_retry(self.as_user, "yay", "-S", "--needed", "--noconfirm", "--answerdiff=None",
                             "--answerclean=None", *names)
        self.run("pacman", "-T", *names)

    def drivers(self):
        try:
            self.install("chwd-arch-git")
            if "--build-user" not in self.query("chwd", "--help"):
                raise RuntimeError("chwd lacks --build-user")
            self.run("chwd", "-a", "--build-user", self.user)
        except (subprocess.CalledProcessError, RuntimeError) as exc:
            self.warn(f"Hardware setup incomplete. Check GPU drivers before reboot: {exc}")
        if list((self.root / "usr/src").glob("*/dkms.conf")):
            for kernel in (self.root / "usr/lib/modules").glob("*/pkgbase"):
                if kernel.read_text().strip() == "linux-zen":
                    self.run("dkms", "autoinstall", "-k", kernel.parent.name)

    def deploy(self, source, destination=""):
        # Copy as the target user from a root-owned readable staging directory.
        src = self.resources / source
        with tempfile.TemporaryDirectory(dir=self.root / "var/tmp", prefix="elvara-") as path:
            folder = Path(path)
            shutil.copytree(src, folder / "data", symlinks=True)
            folder.chmod(0o755)
            relative = "/" + folder.relative_to(self.root).as_posix()
            self.run("chmod", "-R", "a+rX,go-w", relative + "/data")
            self.as_user("rsync", "-rlc", "--safe-links", "--mkpath",
                         relative + "/data/", self.home + "/" + destination)

    def report(self, outcome):
        path = self.root / "var/log/elvara-install.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(dict(stage=self.stage, result=outcome, warnings=self.warnings),
                                   ensure_ascii=False, indent=2))
