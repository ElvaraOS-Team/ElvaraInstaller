"""Native Shorin installation for an ElvaraOS fresh ext4 target.

Uses the upstream resource tree only. Never edits or executes its shell scripts.
"""
import re
import shutil
import subprocess
from pathlib import Path

from . import desktops, system
from .target import Target


def package_groups(resources, desktop, apps):
    files = ["packages", "packages-hardware", "packages-storage"]
    if desktop != "none":
        files.append("packages-desktop")
        if apps:
            files.append("packages-extra")
    groups = {}
    for key in files:
        names = application_list(resources.parent / (key + ".txt"))
        if not names:
            raise ValueError(f"Empty package list: {key}")
        groups[key] = names
    return groups


def install_tools(t, names):
    """Keep installing the rest if one optional package cannot be resolved."""
    try:
        t.packages(names)
    except subprocess.CalledProcessError:
        if len(names) == 1:
            t.warn(f"Optional package failed: {names[0]}")
            return
        middle = len(names) // 2
        install_tools(t, names[:middle])
        install_tools(t, names[middle:])


def preflight(resources, desktop, apps=False):
    package_groups(resources, desktop, apps)
    profile = desktops.PROFILES[desktop]
    if not profile.session:
        return
    required = ["resources/shorin-arch/shorin-arch.asc"]
    if profile.files:
        required.append(profile.files)
    if desktop in ("shorinniri", "shorindmsgit", "caelestia", "minimallabwc", "shorinnocniri"):
        required.append("resources/Wallpapers")
    if desktop in ("minimalniri", "minimallabwc"):
        required.append("resources/minimal-gtk-3.0")
    for name in required:
        if not (resources / name).exists():
            raise FileNotFoundError(f"Missing Shorin resource: {name}")
    if apps:
        for name in (("kde-common-applist.txt", "kde-applist.txt") if desktop == "kde"
                     else ("common-applist.txt",)):
            application_list(resources / name)


def application_list(path):
    names = []
    for line in path.read_text(encoding="utf8").splitlines():
        name = line.partition("#")[0].strip()
        if not name:
            continue
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.+-]*", name):
            raise ValueError(f"Unexpected application entry: {name}")
        names.append(name)
    return list(dict.fromkeys(names))


def applications(t, key):
    name = "kde-common-applist.txt" if key == "kde" else "common-applist.txt"
    apps = application_list(t.resources / name)
    if key == "kde":
        apps.extend(application_list(t.resources / "kde-applist.txt"))
    lazy = "lazyvim" in apps
    if lazy:
        apps.remove("lazyvim")
        apps.extend("neovim ripgrep fd ttf-googlesanscode-nerd git tree-sitter-cli".split())
    try:
        t.install(" ".join(apps))
    except subprocess.CalledProcessError:
        for app in dict.fromkeys(apps):
            try:
                t.install(app)
            except subprocess.CalledProcessError:
                t.warn(f"Optional package failed: {app}")
    if lazy:
        try:
            t.as_user("git", "clone", "--depth=1", "https://github.com/LazyVim/starter",
                      ".config/nvim")
        except subprocess.CalledProcessError:
            t.warn("LazyVim configuration skipped")


def branding(t, live=Path("/")):
    # Use the ISO's built artifacts. Standalone installs may have no Elvara assets.
    if not (live / "usr/local/bin/ElvaraOSTools").is_file():
        t.warn("ElvaraOS Live assets absent. Skipping toolbox and branding.")
        return
    for name in ("usr/local/bin/ElvaraOSTools", "usr/share/applications/elvara-os-tools.desktop",
                 "etc/profile.d/fcitx5.sh", "etc/xdg/autostart/fcitx5.desktop", "etc/default/earlyoom",
                 "etc/os-release", "usr/share/pixmaps/elvara*"):
        for src in live.glob(name):
            dest = t.root / src.relative_to(live)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.is_symlink():
                dest.unlink()
            shutil.copy2(src, dest)


def theme(t):
    name = "1CyberGRUB-2077"
    source = t.resources / "grub-themes" / name
    if not (source / "theme.txt").is_file():
        t.warn("GRUB theme unavailable")
        return
    # Install on root rather than consuming space on a small ESP.
    dest = t.root / "usr/share/grub/themes" / name
    shutil.copytree(source, dest, dirs_exist_ok=True)
    conf = t.root / "etc/default/grub"
    lines = [line for line in conf.read_text().splitlines() if not line.startswith("GRUB_THEME=")]
    lines.append(f'GRUB_THEME="/usr/share/grub/themes/{name}/theme.txt"')
    conf.write_text("\n".join(lines) + "\n")


def optional_system(t, iwd, dualboot):
    if iwd:
        t.packages(["iwd", "impala"])
        t.run("systemctl", "enable", "iwd")
        conf = t.root / "etc/NetworkManager/conf.d/iwd.conf"
        conf.parent.mkdir(parents=True, exist_ok=True)
        conf.write_text("[device]\nwifi.backend=iwd\n")
    if dualboot:
        try:
            t.packages(["os-prober", "exfatprogs", "fuse3"])
            if "windows" in t.query("os-prober").lower():
                conf = t.root / "etc/default/grub"
                lines = [s for s in conf.read_text().splitlines()
                         if not s.startswith("GRUB_DISABLE_OS_PROBER=")]
                conf.write_text("\n".join(lines + ["GRUB_DISABLE_OS_PROBER=false"]) + "\n")
            else:
                t.warn("No Windows installation detected by os-prober")
        except subprocess.CalledProcessError:
            t.warn("Windows boot entry detection failed")


def install(root, resources, username, desktop, apps=False, iwd=False, dualboot=False):
    profile = desktops.PROFILES[desktop]
    t = Target(root, resources, username)

    def step(stage):
        t.stage = stage
        system._log(f"[Elvara] {stage}")

    try:
        step("account")
        t.account()
        groups = package_groups(resources, desktop, apps)
        for category in ("packages-hardware", "packages-storage"):
            step(category)
            install_tools(t, groups[category])
        step("optional system configuration")
        optional_system(t, iwd, dualboot)
        if profile.session:
            step("repositories")
            t.repositories()
            t.packages(groups["packages-desktop"])
            t.run("systemctl", "enable", "power-profiles-daemon")
            t.run("systemctl", "--global", "enable", "pipewire", "pipewire-pulse", "wireplumber")
            t.as_user("xdg-user-dirs-update")
            with t.build_access():
                step("drivers")
                t.drivers()
                step("desktop " + desktop)
                desktops.configure(t, desktop)
                if apps:
                    step("optional applications")
                    install_tools(t, groups["packages-extra"])
                    applications(t, desktop)
            step("desktop verification")
            desktops.verify(t, desktop)
        step("ElvaraOS")
        t.run("systemctl", "enable", "earlyoom", "bluetooth")
        branding(t)
        if profile.session:
            theme(t)
        t.report("configured with warnings" if t.warnings else "configured")
        return t.warnings
    except Exception as exc:
        t.report("failed")
        raise RuntimeError(f"Installation failed at {t.stage}: {exc}") from exc
