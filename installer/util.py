import subprocess
import sys
import os

REQUIRED_TOOLS = {
    'sudo':         'sudo',
    'parted':       'parted',
    'lsblk':        'util-linux',
    'udevadm':      'util-linux',
    'mount':        'util-linux',
    'mkfs.ext4':    'e2fsprogs',
    'mkfs.vfat':    'dosfstools',
    'pacstrap':     'arch-install-scripts',
    'genfstab':     'arch-install-scripts',
    'arch-chroot':  'arch-install-scripts',
    'reflector':    'reflector',
    'chpasswd':     'shadow',
    'ping':         'iputils',
    'curl':         'curl',
    'git':          'git',
    'tar':          'tar',
    'python3':      'python',
}


def _check_tool(tool: str) -> bool:
    return subprocess.run(['which', tool], capture_output=True).returncode == 0


def ensure_tools(extra_tools: list[str] | None = None) -> None:
    required = list(REQUIRED_TOOLS.keys())
    if extra_tools:
        required.extend(extra_tools)

    missing = [t for t in required if not _check_tool(t)]
    if not missing:
        return

    pkg_map = {t: REQUIRED_TOOLS.get(t, t) for t in missing}
    pkg_names = sorted(set(pkg_map.values()))

    print(f'Missing tools: {", ".join(missing)}', file=sys.stderr)
    print(f'Attempting to install via pacman: {" ".join(pkg_names)}', file=sys.stderr)

    try:
        subprocess.run(
            ['sudo', 'pacman', '-Sy', '--noconfirm', '--needed'] + pkg_names,
            check=True,
        )
    except subprocess.CalledProcessError:
        print(
            f'Error: Failed to install required tools via pacman.\n'
            f'Please install manually: sudo pacman -S {" ".join(pkg_names)}',
            file=sys.stderr,
        )
        sys.exit(1)

    still_missing = [t for t in missing if not _check_tool(t)]
    if still_missing:
        print(
            f'Error: Still missing after installation: {", ".join(still_missing)}',
            file=sys.stderr,
        )
        sys.exit(1)


def check_network(allow_skip: bool = False) -> bool:
    print('Checking network connection...')
    try:
        subprocess.run(
            ['ping', '-c', '1', '-W', '3', '8.8.8.8'],
            capture_output=True, check=True,
        )
        print('Network: connected.')
    except subprocess.CalledProcessError:
        try:
            subprocess.run(
                ['ping', '-c', '1', '-W', '3', '1.1.1.1'],
                capture_output=True, check=True,
            )
            print('Network: connected.')
        except subprocess.CalledProcessError:
            print('Error: No network connection. Please connect to the internet first.', file=sys.stderr)
            sys.exit(1)

    print('Checking GitHub connectivity...')
    github_ok = _check_url('https://github.com')
    raw_ok = _check_url('https://raw.githubusercontent.com')

    if not github_ok or not raw_ok:
        print(f'  GitHub: {"reachable" if github_ok else "UNREACHABLE"}')
        print(f'  raw.githubusercontent.com: {"reachable" if raw_ok else "UNREACHABLE"}')

        if allow_skip:
            ans = input('Some sites are unreachable. Continue anyway? (y/N) ').strip().lower()
            if ans != 'y':
                print('Installation cancelled.')
                sys.exit(1)
            return False
        else:
            print('Warning: Some sites unreachable. Installation may fail.', file=sys.stderr)
    else:
        print('GitHub and raw.githubusercontent.com are reachable.')

    return True


def _check_url(url: str, timeout: int = 5) -> bool:
    try:
        r = subprocess.run(
            ['curl', '-s', '--connect-timeout', str(timeout), '-o', '/dev/null',
             '-w', '%{http_code}', url],
            capture_output=True, text=True, timeout=timeout + 2,
        )
        return r.stdout.strip() == '200'
    except Exception:
        return False
