import json
import subprocess
import re

_log_callback = None


def set_log_callback(cb):
    global _log_callback
    _log_callback = cb


def _run(args: list, **kwargs) -> None:
    if _log_callback:
        _log_callback(f'$ {" ".join(str(a) for a in args)}')
    result = subprocess.run(args, capture_output=True, text=True, **kwargs)
    if result.stdout and _log_callback:
        _log_callback(result.stdout.strip())
    if result.stderr and _log_callback:
        _log_callback(result.stderr.strip())
    if result.returncode != 0:
        raise subprocess.CalledProcessError(result.returncode, args, result.stdout, result.stderr)


def get_partition_path(disk: str, num: int) -> str:
    if disk[-1].isdigit():
        return f"{disk}p{num}"
    return f"{disk}{num}"


def get_disk_data() -> dict:
    result = subprocess.run(
        ['lsblk', '-J', '-o', 'NAME,TYPE,SIZE,MOUNTPOINT,FSTYPE,LABEL,MODEL,PARTFLAGS,PARTTYPE,PARTLABEL'],
        capture_output=True, text=True, check=True,
    )
    data = json.loads(result.stdout)
    # 对 MODEL 为空的磁盘，尝试从 udev 读取 ID_MODEL
    for dev in data.get('blockdevices', []):
        if not dev.get('model'):
            try:
                r = subprocess.run(
                    ['udevadm', 'info', '--query=property', f'--name=/dev/{dev["name"]}'],
                    capture_output=True, text=True,
                )
                for line in r.stdout.splitlines():
                    if line.startswith('ID_MODEL='):
                        dev['model'] = line.split('=', 1)[1].replace('_', ' ')
                        break
            except Exception:
                pass
    return data


def mount_disk(root: str, efi: str | None) -> None:
    _run(['sudo', 'mount', root, '/mnt'])
    if efi is not None:
        _run(['sudo', 'mount', '--mkdir', efi, '/mnt/boot'])


def create_filesystem(target: str, fs_type: str = 'ext4') -> None:
    args = ['sudo', 'mkfs.vfat' if fs_type == 'fat' else f'mkfs.{fs_type}']
    if fs_type == 'fat':
        args.append('-F32')
    args.append(target)
    _run(args)


def create_label(target: str, boot_mode: str = 'uefi') -> None:
    label_type = 'gpt' if boot_mode.startswith('uefi') else 'msdos'
    _run(['sudo', 'parted', '-s', target, 'mklabel', label_type])


def create_part(target_disk: str, part_label: str, start_size: str, end_size: str,
                fs_type: str = 'ext4', is_boot: bool = False, part_num: int = 1) -> None:
    _run(['sudo', 'parted', '-s', target_disk, 'mkpart', part_label, fs_type, start_size, end_size])
    if is_boot:
        _run(['sudo', 'parted', '-s', target_disk, 'set', str(part_num), 'boot', 'on'])


MIB = 1024 ** 2


def _layout(device):
    output = subprocess.run(["sudo", "parted", "-sm", device, "unit", "B", "print", "free"],
                            check=True, capture_output=True, text=True).stdout
    rows = [line.rstrip(";").split(":") for line in output.splitlines()]
    if not any(len(row) > 5 and row[0] == device and row[5] == "gpt" for row in rows):
        raise ValueError("Adding partitions requires GPT")
    used, free = {}, []
    for row in rows:
        if len(row) < 4 or not row[1].endswith("B") or not row[2].endswith("B"):
            continue
        start, end = int(row[1][:-1]), int(row[2][:-1]) + 1
        if len(row) == 5 and row[4] == "free":
            free.append(((start + MIB - 1) // MIB, end // MIB))
        elif row[0].isdigit():
            used[int(row[0])] = (start, end)
    return used, max(free, key=lambda pair: pair[1] - pair[0], default=(0, 0))


def get_unallocated_gb(device):
    try:
        _, (start, end) = _layout(device)
        return max(0, end - start) / 1024
    except (ValueError, subprocess.CalledProcessError):
        return 0


def _added(before, after, start, end):
    new = after.keys() - before.keys()
    if len(new) != 1 or not before.items() <= after.items():
        raise RuntimeError("Unexpected partition table change. Formatting aborted.")
    number = next(iter(new))
    if after[number] != (start * MIB, end * MIB):
        raise RuntimeError("Partition boundaries differ from plan. Formatting aborted.")
    return number


def prepare(device, mode, root, esp, wipe, add, size=None):
    """Return (root, ESP) after checking the selected layout. Never infer a wipe."""
    if not device or (wipe and add):
        raise ValueError("Invalid disk selection")
    selected = next((d for d in get_disk_data()["blockdevices"]
                     if "/dev/" + d["name"] == device and d["type"] == "disk"), None)
    if not selected:
        raise ValueError("Selected disk is missing")
    parts = {"/dev/" + p["name"]: p for p in selected.get("children", []) if p["type"] == "part"}
    if wipe and (selected.get("mountpoint") or any(p.get("mountpoint") or p.get("children")
                                                   for p in selected.get("children", []))):
        raise ValueError("Refusing to wipe a disk with active volumes")
    if not (wipe or add):
        if root not in parts or parts[root].get("mountpoint") or parts[root].get("children"):
            raise ValueError("Root partition missing or in use")
        efi_types = {"c12a7328-f81f-11d2-ba4b-00a0c93ec93b", "0xef", "ef"}
        if str(parts[root].get("parttype")).lower() in efi_types:
            raise ValueError("Cannot format an EFI partition as root")
        if mode != "boot":
            partition = parts.get(esp)
            if not partition or partition.get("mountpoint") or partition.get("children"):
                raise ValueError("EFI partition missing or in use")
            if (str(partition.get("parttype")).lower() not in efi_types
                    or partition.get("fstype") != "vfat"):
                raise ValueError("Choose a FAT EFI System Partition. Root was not formatted.")
    bios = mode == "boot"
    if not (wipe or add):
        if not root or root == esp or (not bios and not esp):
            raise ValueError("Select a root partition distinct from the EFI partition")
        create_filesystem(root)
        return root, None if bios else esp
    if add and bios:
        raise ValueError("New partitions on an existing disk require UEFI")
    if wipe and bios:
        create_label(device, mode)
        create_part(device, "primary", "1MiB", "100%", is_boot=True)
        _run(["sudo", "udevadm", "settle"])
        root = get_partition_path(device, 1)
        create_filesystem(root)
        return root, None
    if wipe:
        create_label(device, mode)
    before, (start, limit) = _layout(device)
    middle = start + 1024
    end = limit if size is None else middle + int(size * 1024)
    if middle >= end or end > limit:
        raise ValueError("Not enough contiguous space for EFI and root")
    create_part(device, "primary", f"{start}MiB", f"{middle}MiB", fs_type="fat32")
    first, _ = _layout(device)
    esp_number = _added(before, first, start, middle)
    create_part(device, "primary", f"{middle}MiB", f"{end}MiB")
    last, _ = _layout(device)
    root_number = _added(first, last, middle, end)
    _run(["sudo", "parted", "-s", device, "set", str(esp_number), "esp", "on"])
    _run(["sudo", "udevadm", "settle"])
    esp = get_partition_path(device, esp_number)
    root = get_partition_path(device, root_number)
    create_filesystem(esp, "fat")
    create_filesystem(root)
    return root, esp
