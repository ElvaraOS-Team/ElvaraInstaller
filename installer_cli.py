from installer import disk, system, efi, pipeline
from installer.util import check_network, ensure_tools
import getpass
import shutil
import importlib.util
import subprocess
import sys
import os


def _load_custom():
    # 打包后用可执行文件所在目录，未打包则用脚本所在目录
    if getattr(sys, 'frozen', False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    custom_path = os.path.join(base, 'custom', 'custom.py')
    spec = importlib.util.spec_from_file_location('custom.custom', custom_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.CustomInstaller()


def size_to_gb(size_str: str) -> float:
    if not size_str or not isinstance(size_str, str):
        return 0.0
    s = size_str.strip().upper().replace(',', '.')
    try:
        if s[-1].isdigit():
            return float(s) / (1024 * 1024 * 1024)
        num = float(s[:-1])
        unit = s[-1]
        if unit == 'T':
            return num * 1024
        if unit == 'G':
            return num
        if unit == 'M':
            return num / 1024
        if unit == 'K':
            return num / (1024 * 1024)
        return float(s) / (1024 * 1024 * 1024)
    except (ValueError, TypeError, IndexError):
        return 0.0


# 图形终端（支持中文）用的样式
class Style:
    RESET = '\033[0m'
    BOLD = '\033[1m'
    RED = '\033[91m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'

def _header(title: str):
    w = 60
    print(Style.CYAN + '╔' + '═' * (w - 2) + '╗' + Style.RESET)
    print(Style.CYAN + '║' + ' ' * (w - 2) + '║' + Style.RESET)
    print(Style.CYAN + '║' + Style.BOLD + Style.GREEN + title.center(w - 6) + Style.RESET + Style.CYAN + '║' + Style.RESET)
    print(Style.CYAN + '║' + ' ' * (w - 2) + '║' + Style.RESET)
    print(Style.CYAN + '╚' + '═' * (w - 2) + '╝' + Style.RESET)

def _step(t):   print(Style.BOLD + Style.BLUE   + f'▶ {t}' + Style.RESET)
def _info(t):   print(Style.CYAN                + f'  → {t}' + Style.RESET)
def _warn(t):   print(Style.YELLOW              + f'  ⚠ {t}' + Style.RESET)
def _err(t):    print(Style.RED                 + f'  ✗ {t}' + Style.RESET)
def _ask(t):    return input(Style.BOLD + Style.GREEN + f'  ? {t} ' + Style.RESET)


# TTY（不支持中文）用的纯 ASCII 输出
def _t_header(title: str):
    w = 60
    print('=' * w)
    print(title.center(w))
    print('=' * w)

def _t_step(t): print(f'>> {t}')
def _t_info(t): print(f'   {t}')
def _t_warn(t): print(f'   [!] {t}')
def _t_err(t):  print(f'   [x] {t}')
def _t_ask(t):  return input(f'  ? {t} ')


# 图形终端安装入口，界面为中文
def main():
    ensure_tools()
    check_network(allow_skip=True)
    _header('Elvara 安装程序')

    boot_mode = efi.get_boot_mode()
    if boot_mode == 'boot':
        _warn('当前为 BIOS/CSM 模式，将使用 BIOS 兼容方案安装。')
    else:
        _info(f'当前启动模式：{boot_mode.upper()}')

    # 列出所有磁盘供用户选择
    _step('扫描磁盘...')
    diskparts = disk.get_disk_data()
    _info('可用磁盘：')
    for i, d in enumerate(diskparts['blockdevices']):
        print(f"    {i + 1}: /dev/{d['name']} - {d.get('model', '未知')}: {d['size']}")

    while True:
        try:
            idx = int(_ask('选择安装目标磁盘（编号）')) - 1
            if 0 <= idx < len(diskparts['blockdevices']):
                break
            _err('编号无效，请重试。')
        except ValueError:
            _err('请输入有效数字。')

    selected_dev = diskparts['blockdevices'][idx]
    raw_disk = f'/dev/{selected_dev["name"]}'
    children = selected_dev.get('children', [])
    disk_root = disk_efi = None
    wipe_disk = new_parts = False

    # 预先获取已存在的 EFI 分区
    if boot_mode != 'boot':
        disk_efi = efi.get_efi_part(selected_dev['name'])

    if children:
        # 磁盘已有分区，让用户选择操作
        _info('磁盘已有分区：')
        for i, c in enumerate(children):
            print(f"    {i + 1}: /dev/{c['name']} (类型: {c.get('fstype', '未知')}): {c['size']}")

        unalloc = disk.get_unallocated_gb(raw_disk)

        options = []
        if unalloc > 1 and boot_mode != 'boot':
            options.append(f'在未分配空间新建分区（剩余 {unalloc:.1f} GiB）')
        options.append('清空整个磁盘重新安装')

        base = len(children) + 1
        for i, o in enumerate(options):
            print(f'    {base + i}: {o}')

        while True:
            try:
                choice = int(_ask('选择分区或操作（编号）'))
                if 1 <= choice <= len(children):
                    disk_root = f'/dev/{children[choice - 1]["name"]}'
                    break
                elif len(children) < choice <= len(children) + len(options):
                    opt = options[choice - len(children) - 1]
                    if '新建分区' in opt:
                        if boot_mode == 'boot':
                            _err('BIOS 模式下不支持在已有分区的磁盘上新建分区，请选择清空磁盘或使用现有分区。')
                            continue
                        new_parts = True
                    else:
                        wipe_disk = True
                    break
                else:
                    _err('无效选项，请重试。')
            except ValueError:
                _err('请输入有效数字。')
    else:
        # 磁盘无分区，直接清空重建
        wipe_disk = True

    username = _ask('用户名（小写字母、数字、下划线）')
    userpwd  = getpass.getpass('密码: ')
    uhost    = _ask('主机名 [默认: elvara]') or 'elvara'
    _info('常用时区：Asia/Shanghai、Asia/Tokyo、Europe/London、America/New_York、UTC')
    timezone  = _ask('时区 [默认: Asia/Shanghai]') or 'Asia/Shanghai'
    _info('常用键盘布局：us、gb、de、fr、es、cn')
    kb_layout = _ask('键盘布局 [默认: us]') or 'us'

    custom = _load_custom()
    if hasattr(custom, 'pre_run'):
        custom.pre_run()
    if input(f"Confirm formatting {raw_disk if wipe_disk else disk_root or 'new partitions'} [yes/N]: ").strip() != "yes":
        return
    pipeline.install(root=disk_root, esp=disk_efi, device=raw_disk, mode=boot_mode, wipe=wipe_disk, add=new_parts,
                     username=username, password=userpwd, hostname=uhost, timezone=timezone,
                     keyboard=kb_layout, custom=custom,
                     mirrors=_ask('配置国内镜像源？ (y/n)').lower() == 'y',
                     progress=lambda i: _step(pipeline.STAGES[i]))

    _header('安装完成')
    _info('现在可以重启系统了。')


# TTY 安装入口，界面为英文（TTY 不支持中文字体）
def main_tty():
    ensure_tools()
    check_network(allow_skip=True)
    _t_header('Elvara Installer')

    boot_mode = efi.get_boot_mode()
    if boot_mode == 'boot':
        _t_warn('BIOS/CSM mode detected. Proceeding with BIOS-compatible setup.')
    else:
        _t_info(f'Boot mode: {boot_mode.upper()}')

    # List all disks for user to choose
    _t_step('Scanning disks...')
    diskparts = disk.get_disk_data()
    _t_info('Available disks:')
    for i, d in enumerate(diskparts['blockdevices']):
        print(f"    {i + 1}: /dev/{d['name']} - {d.get('model', 'Unknown')}: {d['size']}")

    while True:
        try:
            idx = int(_t_ask('Select disk to install (number)')) - 1
            if 0 <= idx < len(diskparts['blockdevices']):
                break
            _t_err('Invalid number, please try again.')
        except ValueError:
            _t_err('Please enter a valid number.')

    selected_dev = diskparts['blockdevices'][idx]
    raw_disk = f'/dev/{selected_dev["name"]}'
    children = selected_dev.get('children', [])
    disk_root = disk_efi = None
    wipe_disk = new_parts = False

    # Pre-fetch existing EFI partition
    if boot_mode != 'boot':
        disk_efi = efi.get_efi_part(selected_dev['name'])

    if children:
        # Disk has existing partitions
        _t_info('Existing partitions:')
        for i, c in enumerate(children):
            print(f"    {i + 1}: /dev/{c['name']} (type: {c.get('fstype', 'unknown')}): {c['size']}")

        unalloc = disk.get_unallocated_gb(raw_disk)

        options = []
        if unalloc > 1 and boot_mode != 'boot':
            options.append(f'Create new partition in unallocated space ({unalloc:.1f} GiB available)')
        options.append('Wipe entire disk and reinstall')

        base = len(children) + 1
        for i, o in enumerate(options):
            print(f'    {base + i}: {o}')

        while True:
            try:
                choice = int(_t_ask('Select partition or action (number)'))
                if 1 <= choice <= len(children):
                    disk_root = f'/dev/{children[choice - 1]["name"]}'
                    break
                elif len(children) < choice <= len(children) + len(options):
                    opt = options[choice - len(children) - 1]
                    if 'new partition' in opt:
                        if boot_mode == 'boot':
                            _t_err('Cannot create new partitions on a BIOS system with existing partitions.')
                            continue
                        new_parts = True
                    else:
                        wipe_disk = True
                    break
                else:
                    _t_err('Invalid option, please try again.')
            except ValueError:
                _t_err('Please enter a valid number.')
    else:
        # No existing partitions, wipe and repartition
        wipe_disk = True

    username = _t_ask('Username (lowercase letters, digits, underscore only)')
    userpwd  = getpass.getpass('Password: ')
    uhost    = _t_ask('Hostname [default: elvara]') or 'elvara'
    _t_info('Common timezones: Asia/Shanghai, Asia/Tokyo, Europe/London, America/New_York, UTC')
    timezone  = _t_ask('Timezone [default: Asia/Shanghai]') or 'Asia/Shanghai'
    _t_info('Common keyboard layouts: us, gb, de, fr, es, cn')
    kb_layout = _t_ask('Keyboard layout [default: us]') or 'us'

    custom = _load_custom()
    if hasattr(custom, 'pre_run'):
        custom.pre_run()
    if input(f"Confirm formatting {raw_disk if wipe_disk else disk_root or 'new partitions'} [yes/N]: ").strip() != "yes":
        return
    pipeline.install(root=disk_root, esp=disk_efi, device=raw_disk, mode=boot_mode, wipe=wipe_disk, add=new_parts,
                     username=username, password=userpwd, hostname=uhost, timezone=timezone,
                     keyboard=kb_layout, custom=custom,
                     mirrors=_t_ask('Configure Chinese mirrors? (y/n)').lower() == 'y',
                     progress=lambda i: _t_step(pipeline.STAGES[i]))

    _t_header('Installation Complete')
    _t_info('You may now reboot.')

def _choose_main():
    if system.is_linux_tty_or_non_desktop():
        main_tty()
    else:
        main()

if __name__ == '__main__':
    _choose_main()
