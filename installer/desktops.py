"""Fresh desktop profiles based on SHORiN-KiWATA/shorin-arch-setup abd0af5."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    session: str
    packages: str
    files: str = ""
    manager: str = "ly@tty1.service"
    checks: tuple = ()


NIRI = "niri xwayland-satellite xdg-desktop-portal-gnome "
MINIMAL = ("fuzzel waybar mako polkit-gnome qt5-wayland qt6-wayland brightnessctl xorg-xhost "
           "fish foot ttf-googlesanscode-nerd ttf-maplemono-nf-cn starship eza zoxide imagemagick "
           "jq bat yazi xdg-terminal-exec xdg-desktop-portal-gtk thunar tumbler poppler-glib "
           "thunar-archive-plugin thunar-volman gvfs-mtp gvfs-gphoto2 webp-pixbuf-loader libgsf "
           "gnome-keyring file-roller icoextract python-pillow imv cliphist wl-clipboard "
           "shorin-contrib-git hyprlock breeze-cursors nwg-look adw-gtk-theme pavucontrol satty ")
FILES = "nautilus ffmpegthumbnailer gvfs-smb gst-plugins-base gst-plugins-good gst-libav "
NIRI_CONFIG = ("niri/config.kdl",)
PROFILES = {
    "none": Profile("", "", manager=""),
    "kde": Profile("plasma", "plasma-meta konsole dolphin kate firefox qt6-multimedia-ffmpeg "
                   "pipewire-jack plasma-login-manager", "kde-dotfiles", "plasmalogin.service"),
    "gnome": Profile("gnome", FILES + "gnome-shell gnome-session gnome-backgrounds gnome-tweaks gdm "
                     "ghostty celluloid loupe gnome-control-center bazaar flatpak file-roller "
                     "nautilus-python qt5-wayland qt6-wayland firefox nm-connection-editor pacman-contrib "
                     "dnsmasq ttf-googlesanscode-nerd gnome-keyring icoextract python-pillow starship "
                     "eza fish zoxide yazi jq imagemagick shorin-contrib-git bat", "gnome-dotfiles", "gdm.service"),
    "minimalniri": Profile("niri", NIRI + MINIMAL + FILES + "wlsunset pulsemixer",
                           "minimal-niri-dotfiles", checks=NIRI_CONFIG),
    "minimallabwc": Profile("labwc", MINIMAL + "labwc xdg-desktop-portal-wlr swaybg waypaper "
                            "wlr-randr grim slurp", "minimal-labwc-dotfiles", checks=("labwc/rc.xml",)),
    "shorinniri": Profile("niri", "shorin-niri-git", checks=("niri", "waybar", "matugen", "waypaper")),
    "shorindmsgit": Profile("niri", "xdg-desktop-portal-gnome shorin-dux-niri-git dux-greeter-bin",
                            manager="greetd.service", checks=NIRI_CONFIG),
    "shorinnocniri": Profile("niri", NIRI + FILES + "noctalia kitty niri-sidebar-git satty mpv "
                             "polkit-gnome qt5-wayland qt6-wayland xorg-xhost sound-theme-freedesktop "
                             "nautilus-open-any-terminal thunar thunar-archive-plugin thunar-volman "
                             "xdg-desktop-portal-gtk gvfs-mtp gvfs-gphoto2 file-roller gnome-keyring "
                             "tumbler poppler-glib webp-pixbuf-loader libgsf icoextract python-pillow "
                             "xdg-terminal-exec fish starship zoxide eza bat yazi cava imv fuzzel libnotify "
                             "wl-clipboard ttf-googlesanscode-nerd ttf-maplemono-nf-cn jq imagemagick slurp "
                             "gpu-screen-recorder shorin-screenrec-menu-git shorin-contrib-git "
                             "adw-gtk-theme firefox breeze-cursors", "noctalia-dotfiles",
                             checks=NIRI_CONFIG + ("noctalia/config.toml",)),
    "dms": Profile("niri", NIRI + "dux-shell kitty nautilus gnome-keyring xdg-terminal-exec",
                   "quickshell-dotfiles", checks=NIRI_CONFIG),
    "inir": Profile("niri", NIRI + "nautilus gnome-keyring xdg-terminal-exec", "quickshell-dotfiles",
                    checks=NIRI_CONFIG),
    "caelestia": Profile("hyprland", "caelestia-cli hyprland", "quickshell-dotfiles",
                         checks=("hypr/hyprland.lua",)),
    "end4": Profile("hyprland", "hyprland", "quickshell-dotfiles",
                    checks=("hypr/hyprland.lua", "quickshell/ii")),
}


def configure(t, key):
    profile = PROFILES[key]
    if not profile.session:
        return
    t.install(profile.packages)
    if profile.files:
        t.deploy(profile.files)
    if key in ("shorinniri", "shorindmsgit", "caelestia", "minimallabwc", "shorinnocniri"):
        t.deploy("resources/Wallpapers", "Pictures/Wallpapers/")
    if key in ("minimalniri", "minimallabwc", "shorinnocniri"):
        t.install("thunar-smart-actions-git")
        t.run("pacman", "-T", "thunar-smart-actions-git>=r14")
        xml = ".config/xfce4/xfconf/xfce-perchannel-xml/thunar.xml"
        if (t.root / t.home[1:] / xml).is_file():
            t.as_user("sed", "-i", f"s#/home/shorin#{t.home}#g", xml)
    if key in ("minimalniri", "minimallabwc"):
        t.deploy("resources/minimal-gtk-3.0", ".config/gtk-3.0/")
    if key == "minimalniri":
        t.as_user("touch", ".config/niri/output.kdl")
    elif key == "shorinniri":
        t.as_user("shorinniri", "init")
    elif key == "shorindmsgit":
        t.as_user("shorindms", "init")
        t.as_user("env", "DMS_PRIVESC=sudo", "dms-greeter", "install", "--yes", "--compositor", "niri")
    elif key == "dms":
        t.as_user("dms", "setup", "headless", "--compositor", "niri", "--terminal", "kitty", "--stock-binds")
    elif key == "caelestia":
        t.as_user("dbus-run-session", "--", "caelestia", "install", "--noconfirm")
    elif key == "inir":
        t.as_user("git", "clone", "--depth", "1", "https://github.com/snowarch/inir.git", "inir")
        t.as_user("dbus-run-session", "--", "./inir/setup", "install", "-y", "--skip-sysupdate")
    elif key == "end4":
        # End4 owns its package and dotfile setup. No Shorin shell module is run.
        t.as_user("mkdir", "-p", ".cache")
        t.as_user("git", "clone", "--depth", "1", "https://github.com/end-4/dots-hyprland.git",
                  ".cache/dots-hyprland")
        t.as_user("env", "-C", ".cache/dots-hyprland", "UV_VENV_CLEAR=1", "dbus-run-session",
                  "--", "./setup", "install", "--force", "--skip-sysupdate", "--skip-plasmaintg")
    if profile.manager.startswith("ly@"):
        t.packages(["ly"])
    t.run("systemctl", "enable", profile.manager)
    t.run("systemctl", "set-default", "graphical.target")


def verify(t, key):
    profile = PROFILES[key]
    if not profile.session:
        return
    t.run("pacman", "-T", *profile.packages.split())
    for name in profile.checks:
        t.as_user("test", "-e", ".config/" + name)
    sessions = t.root / "usr/share"
    if not any((sessions / folder / (profile.session + ".desktop")).is_file()
               for folder in ("wayland-sessions", "xsessions")):
        raise RuntimeError(f"Missing session: {profile.session}")
    if t.query("systemctl", "is-enabled", profile.manager) != "enabled":
        raise RuntimeError(f"Login manager not enabled: {profile.manager}")
    if t.query("systemctl", "get-default") != "graphical.target":
        raise RuntimeError("Default boot target is not graphical")
