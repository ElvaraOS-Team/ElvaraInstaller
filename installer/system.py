from collections import deque
import subprocess
import os
import sys
import select
import struct

# packages.txt 和可执行文件同级的 custom/ 目录里
# 打包后用 sys.executable 定位，未打包用本文件的上级目录
import sys as _sys
if getattr(_sys, 'frozen', False):
    _BASE = os.path.dirname(_sys.executable)
else:
    _BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CUSTOM_PACKAGES_PATH = os.path.join(_BASE, 'custom', 'packages.txt')

# 日志回调，GUI 安装时由 setup_gui_logging 设置
_log_callback = None
_log_file_path = '/tmp/elvara_install.log'




def set_log_callback(cb):
    global _log_callback
    _log_callback = cb


def _log(msg: str):
    if _log_callback:
        _log_callback(msg)
    else:
        print(msg)
    # 同时写入日志文件
    try:
        with open(_log_file_path, 'a') as f:
            f.write(msg + '\n')
    except Exception:
        pass


import re as _re
_ANSI_ESCAPE = _re.compile(rb'\x1b\[[0-9;]*[mGKHF]|\x1b\][^\x07]*\x07|\r')


def _run(args: list, **kwargs) -> subprocess.CompletedProcess:
    """运行子进程，通过 pty 实时捕获 stdout/stderr（含 pacman/pacstrap 进度行）"""
    _log(f'$ {" ".join(str(a) for a in args)}')

    import fcntl
    import pty
    import termios
    master_fd, slave_fd = pty.openpty()
    # 设置一个合理的终端窗口大小，让 pacman 启用进度条
    try:
        winsize = struct.pack('HHHH', 40, 200, 0, 0)
        fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, winsize)
    except Exception:
        pass

    env = kwargs.pop('env', None) or os.environ.copy()
    env.setdefault('TERM', 'xterm-256color')

    process = subprocess.Popen(
        args,
        stdout=slave_fd,
        stderr=slave_fd,
        stdin=subprocess.DEVNULL,
        close_fds=True,
        env=env,
        **kwargs,
    )
    os.close(slave_fd)

    tail = deque(maxlen=50)
    buf = b''
    while True:
        try:
            rlist, _, _ = select.select([master_fd], [], [], 0.1)
        except (ValueError, OSError):
            break
        if rlist:
            try:
                chunk = os.read(master_fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            # 按 \n 或 \r 分割，实时输出每一行
            while True:
                for sep in (b'\n', b'\r'):
                    idx = buf.find(sep)
                    if idx != -1:
                        raw_line = buf[:idx]
                        buf = buf[idx + 1:]
                        clean = _ANSI_ESCAPE.sub(b'', raw_line)
                        line = clean.decode('utf-8', errors='replace').strip()
                        if line:
                            tail.append(line)
                            _log(line)
                        break
                else:
                    break
        else:
            # 没有新数据，检查进程是否已结束
            if process.poll() is not None:
                break

    os.close(master_fd)

    # 输出剩余缓冲
    if buf:
        clean = _ANSI_ESCAPE.sub(b'', buf)
        line = clean.decode('utf-8', errors='replace').strip()
        if line:
            tail.append(line)
            _log(line)

    process.wait()
    if process.returncode != 0:
        raise subprocess.CalledProcessError(process.returncode, args, output="\n".join(tail))
    return process


def deprioritize_failed_mirrors(root, output):
    """Move timed-out HTTPS servers behind alternatives in the same repository."""
    from pathlib import Path
    hosts = set()
    for line in output.splitlines():
        if _re.search(r'operation too slow|timed out|failed retrieving file|无法从', line, _re.I):
            hosts.update(_re.findall(r'[a-z0-9-]+(?:\.[a-z0-9-]+)+', line.lower()))
    if not hosts:
        return
    for rel in ("etc/pacman.d/mirrorlist", "etc/pacman.conf"):
        path = Path(root) / rel
        if not path.is_file() or path.is_symlink():
            continue
        lines = path.read_text(encoding="utf8").splitlines()
        groups = {}
        section = ""
        for i, line in enumerate(lines):
            if line.strip().startswith("["):
                section = line.strip()
            if rel.endswith(".conf") and section != "[archlinuxcn]":
                continue
            match = _re.match(r"\s*Server\s*=\s*https://([^/:]+)", line)
            if match:
                groups.setdefault(section, []).append((i, match[1].lower()))
        changed = False
        for servers in groups.values():
            ordered = sorted(servers, key=lambda pair: pair[1] in hosts)
            if ordered != servers:
                values = [lines[i] for i, _ in ordered]
                for (i, _), value in zip(servers, values):
                    lines[i] = value
                changed = True
                _log(f"{rel}: next mirror {ordered[0][1]}")
        if changed:
            path.write_text("\n".join(lines) + "\n", encoding="utf8")


def configure_mirrors(path="/etc/pacman.d/mirrorlist"):
    """Prefer Chinese HTTPS mirrors without dropping Live fallback servers."""
    from pathlib import Path
    import tempfile

    dest = Path(path)
    current = dest.read_text(encoding="utf8")
    preferred = [
        'Server = https://mirrors.ustc.edu.cn/archlinux/$repo/os/$arch',
        'Server = https://mirrors.bfsu.edu.cn/archlinux/$repo/os/$arch',
        'Server = https://mirrors.aliyun.com/archlinux/$repo/os/$arch',
        'Server = https://mirrors.zju.edu.cn/archlinux/$repo/os/$arch',
        'Server = https://mirrors.tuna.tsinghua.edu.cn/archlinux/$repo/os/$arch',
    ]
    remaining = [line for line in current.splitlines() if line.strip() not in preferred]
    updated = "\n".join(preferred + remaining) + "\n"
    if updated != current:
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
            staged = Path(tmp.name)
            try:
                tmp.write(updated.encode())
                tmp.close()
                staged.chmod(0o644)
                staged.replace(dest)
            finally:
                staged.unlink(missing_ok=True)
    _log("Using Chinese HTTPS mirrors with Live fallback servers")


def udevadm_settle() -> None:
    """等待内核刷新分区表"""
    _run(['sudo', 'udevadm', 'settle'])


def umount_all() -> None:
    """安装完成后卸载所有挂载点，失败则用 lazy umount 回退"""
    result = subprocess.run(['sudo', 'umount', '-R', '/mnt'], capture_output=True, text=True)
    if result.returncode != 0:
        _log('umount 失败，尝试 lazy umount...')
        if result.stderr:
            _log(result.stderr.strip())
        if os.path.ismount("/mnt"):
            subprocess.run(['sudo', 'umount', '-Rl', '/mnt'], check=True)


def install_base(target: str) -> None:
    with open(CUSTOM_PACKAGES_PATH, encoding="utf8") as f:
        packages = [pkg for line in f for pkg in line.partition("#")[0].split()]
    if not packages:
        raise ValueError("Empty custom/packages.txt")

    for attempt in range(1, 4):
        try:
            _run(['sudo', 'pacstrap', '-K', target] + packages)
            return
        except subprocess.CalledProcessError as exc:
            if attempt < 3:
                deprioritize_failed_mirrors("/", exc.output or "")
                _log(f'pacstrap 第 {attempt} 次失败，10秒后重试...')
                import time
                time.sleep(10)
            else:
                raise


def generate_fstab(mount_point: str) -> None:
    _log('$ genfstab -U ' + mount_point)
    with open(f'{mount_point}/etc/fstab', 'a') as f:
        result = subprocess.run(
            ['sudo', 'genfstab', '-U', mount_point],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, check=True,
        )
        if result.stdout:
            _log(result.stdout)
        f.write(result.stdout)


def write_file(mount_point: str, path: str, content: str, mode: str = 'w') -> None:
    """直接写文件到挂载点，比通过 arch-chroot 更可靠"""
    full_path = f'{mount_point}{path}'
    os.makedirs(os.path.dirname(full_path), exist_ok=True)
    _log(f'写入 {full_path}')
    with open(full_path, mode) as f:
        f.write(content)


def arch_chroot(mount_point: str, system: list[str], out: str = '', out_mode: str = 'w'):
    args = ['sudo', 'arch-chroot', mount_point] + system
    if out == '':
        _run(args)
        return None
    else:
        # 输出重定向到文件，同时记录日志
        out_path = f'{mount_point}{out}'
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        _log(f'$ {" ".join(str(a) for a in args)} > {out_path}')
        result = subprocess.run(
            args,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, check=True,
        )
        if result.stderr:
            _log(result.stderr)
        with open(out_path, out_mode) as f:
            f.write(result.stdout)
        return None


def create_user(mount_point: str, username: str) -> None:
    """创建普通用户并加入 wheel 组，使用 fish"""
    arch_chroot(mount_point, [
        'useradd', '-m', '-G', 'wheel', '-s', '/usr/bin/fish', username
    ])


def set_passwd(mount_point: str, user: str, password: str) -> None:
    # 用 stdin 传密码，避免特殊字符导致的 shell 注入
    _log(f'$ chpasswd [{user}]')
    args = ['sudo', 'arch-chroot', mount_point, 'chpasswd']
    subprocess.run(args, input=f'{user}:{password}\n', text=True, check=True)


def is_linux_tty_or_non_desktop() -> bool:
    """判断是否处于 Linux 的非图形终端环境（TTY / SSH 等）。"""
    if not sys.platform.startswith("linux"):
        return False

    # 1. 标准输入必须是一个终端（交互式）
    if not sys.stdin.isatty():
        return False

    # 2. 如果存在图形会话变量，说明在桌面环境内
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        return False

    # 3. 进一步验证终端类型
    try:
        tty_name = os.ttyname(sys.stdin.fileno())
    except OSError:
        # 极少情况，取不到 tty 名，保守返回 True（因为前面已通过 isatty 且无图形变量）
        return True

    # 虚拟控制台 /dev/tty1-63 或串行控制台 /dev/ttyS*、/dev/ttyUSB* 等均视为真 TTY
    if tty_name.startswith("/dev/tty"):
        return True

    # 伪终端 /dev/pts/*：通常是 SSH 或图形终端模拟器。
    # 由于前面已经排除了 DISPLAY/WAYLAND_DISPLAY，此时 pts 多半是 SSH 会话。
    if tty_name.startswith("/dev/pts/"):
        return True

    # 其他未知类型保守返回 True
    return True


