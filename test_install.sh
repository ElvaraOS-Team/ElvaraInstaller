#!/usr/bin/env bash
#
# test_install.sh — QEMU-based automated integration test for ElvaraOS Installer
#
# Boots a real Arch ISO in QEMU, runs the installer CLI with automated answers,
# captures logs, reports result, and cleans up.
#
# Usage: sudo ./test_install.sh
#
set -e

# ---- Config ----
CACHE_DIR="${HOME}/.cache/elvara-test"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
LOG_DIR="/tmp/elvara_test_$TIMESTAMP"
WORKDIR="/tmp/elvara_test_qemu_$TIMESTAMP"
TEST_TIMEOUT="${TEST_TIMEOUT:-600}"

TARGET_DISK="$WORKDIR/target.qcow2"

RED='\e[0;31m'; GREEN='\e[0;32m'; YELLOW='\e[1;33m'
CYAN='\e[0;36m'; NC='\e[0m'

info()  { echo -e "${CYAN}[$(date +%H:%M:%S)]${NC} $*"; }
pass()  { echo -e "${GREEN}[PASS]${NC} $*"; }
fail()  { echo -e "${RED}[FAIL]${NC} $*"; }

# ---- Cleanup ----
cleanup() {
    local ec=$?
    info "Cleaning up..."
    rm -rf "$WORKDIR" 2>/dev/null || true
    info "Done."
    exit $ec
}
trap cleanup EXIT

# ---- Prerequisites ----
for cmd in qemu-system-x86_64 python3 curl awk blkid; do
    command -v "$cmd" &>/dev/null || { fail "Missing: $cmd"; exit 1; }
done

mkdir -p "$CACHE_DIR" "$LOG_DIR" "$WORKDIR"

info "============================================"
info " ElvaraOS Installer — QEMU Test"
info " Timestamp: $TIMESTAMP"
info " Log dir:   $LOG_DIR"
info "============================================"

# ---- 1. Prepare Arch ISO ----
ISO_PATH=$(ls -t "$CACHE_DIR"/archlinux-*-x86_64.iso 2>/dev/null | head -1)

if [ -z "$ISO_PATH" ]; then
    info "Downloading latest Arch ISO..."
    LATEST_VER=$(curl -sL "https://archlinux.org/releng/releases/" \
        | grep -oP '"version":\s*"\K[^"]+' | head -1)
    [ -z "$LATEST_VER" ] && { fail "Cannot determine latest Arch version"; exit 1; }

    ISO_FILENAME="archlinux-${LATEST_VER}-x86_64.iso"
    ISO_PATH="$CACHE_DIR/$ISO_FILENAME"
    curl -fLo "$ISO_PATH" \
        "https://geo.mirror.pkgbuild.com/iso/${LATEST_VER}/${ISO_FILENAME}" || {
        rm -f "$ISO_PATH"
        fail "Download failed"
        exit 1
    }
fi
pass "ISO: $(basename "$ISO_PATH")"

# ---- 2. Extract kernel/initrd and ISO label ----
info "Extracting kernel/initrd..."
mkdir -p "$WORKDIR/iso"
mount -o loop,ro "$ISO_PATH" "$WORKDIR/iso"
cp "$WORKDIR/iso/arch/boot/x86_64/vmlinuz-linux" "$WORKDIR/vmlinuz"
cp "$WORKDIR/iso/arch/boot/x86_64/initramfs-linux.img" "$WORKDIR/initramfs.img"
ISO_LABEL=$(blkid -o value -s LABEL "$ISO_PATH" | head -1)
umount "$WORKDIR/iso"
rmdir "$WORKDIR/iso"
pass "kernel + initrd done  (label: $ISO_LABEL)"

# ---- 3. Create target disk ----
qemu-img create -f qcow2 "$TARGET_DISK" 16G &>"$LOG_DIR/01_disk.log"
pass "Target disk: 16G qcow2"

# ---- 4. Python driver ----
info "Launching QEMU..."

cat > "$WORKDIR/driver.py" << 'PYEOF'
import pty, os, sys, time, re, select, random

LOG = None
def log(msg):
    with open(LOG, 'a') as f:
        f.write("[%s] %s\n" % (time.strftime('%H:%M:%S'), msg))

def run(qemu_args, timeout):
    log("Starting QEMU...")
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp('qemu-system-x86_64', qemu_args)
        os._exit(1)

    buf = b''
    eof = False

    def _read():
        nonlocal buf, eof
        try:
            d = os.read(fd, 65536)
            if not d:
                eof = True
                return b''
            buf += d
            return d
        except OSError:
            eof = True
            return b''

    def wait(patterns, sec=120):
        nonlocal buf, eof
        t = time.time() + sec
        while time.time() < t and not eof:
            r, _, _ = select.select([fd], [], [], 0.1)
            if r:
                _read()
            text = buf.decode(errors='replace')
            for p in patterns:
                if re.search(p, text):
                    return True
        return False

    def send(text):
        os.write(fd, text.encode() if isinstance(text, str) else text)

    def sendln(text=''):
        send(text + '\r')

    def flush(sec=1):
        nonlocal buf, eof
        t = time.time() + sec
        while time.time() < t and not eof:
            r, _, _ = select.select([fd], [], [], 0.1)
            if r:
                _read()

    # Boot & login
    log("Waiting for boot...")
    if not wait([r'root@archiso\s+~#', r'root@archiso.*#', r'archiso login:'], 120):
        log("TIMEOUT: boot failed")
        os.kill(pid, 9)
        return 1, buf

    log("Boot OK")
    flush(0.5)
    sendln()          # wake getty
    flush(1)

    # Mount 9p
    log("Mounting 9p...")
    sendln('mkdir -p /mnt/elvara')
    flush(0.3)
    sendln('mount -t 9p -o trans=virtio,version=9p2000.L elvara /mnt/elvara')
    flush(1.5)

    # Detect target disk index (the virtio device vd*)
    log("Detecting target disk...")
    sendln('IDX=$(lsblk -dno NAME | grep -n vd | head -1 | cut -d: -f1)')
    flush(0.5)

    # Run installer with heredoc (unquoted delimiter so $IDX expands)
    log("Running installer...")
    # Pick a random desktop option (1..13)
    import random
    desk = random.randint(1, 13)
    log("Desktop selection: %d" % desk)
    sendln('cd /mnt/elvara')
    flush(0.3)
    sendln("python3 main.py --cli 2>&1 | tee /tmp/elvara_install.log << ANSWERS")
    sendln('y')
    sendln("$IDX")
    sendln('testuser')
    sendln('testpass')
    sendln('elvara-test')
    sendln('Asia/Shanghai')
    sendln('us')
    sendln('n')
    sendln(str(desk))
    sendln('ANSWERS')

    # Wait for completion
    log("Waiting for installer...")
    if not wait([
        r'Installation Complete',
        r'You may now reboot',
        r'Traceback \(most recent call last\)',
    ], timeout):
        log("TIMEOUT: installer did not finish")
        flush(2)
        os.kill(pid, 9)
        return 1, buf

    log("Installer finished, capturing log...")
    flush(1)
    sendln("echo '---INSTALL-LOG-START---'")
    sendln("cat /tmp/elvara_install.log 2>/dev/null || echo '(no log)'")
    sendln("echo '---INSTALL-LOG-END---'")
    flush(5)

    # Poweroff
    sendln('poweroff')
    time.sleep(10)
    try:
        os.kill(pid, 0)
        os.kill(pid, 9)
    except OSError:
        pass

    return 0, buf

if __name__ == '__main__':
    LOG = sys.argv[1]
    timeout = int(sys.argv[2])
    args = sys.argv[3:]

    rc, buf = run(args, timeout)
    with open(LOG, 'a') as f:
        f.write("\n---FULL-OUTPUT---\n")
        f.write(buf.decode(errors='replace'))
        f.write("\n---EXIT-STATUS---\n%s\n" % ('SUCCESS' if rc == 0 else 'FAIL'))
    sys.exit(rc)
PYEOF

QEMU_ARGS=(
    qemu-system-x86_64
    -machine "accel=kvm:tcg"
    -m 4G
    -smp 2
    -kernel "$WORKDIR/vmlinuz"
    -initrd "$WORKDIR/initramfs.img"
    -append "archisobasedir=arch archisolabel=$ISO_LABEL console=ttyS0,115200n8"
    -cdrom "$ISO_PATH"
    -drive "file=$TARGET_DISK,format=qcow2,if=virtio"
    -fsdev "local,security_model=passthrough,id=fsdev0,path=$SCRIPT_DIR"
    -device virtio-9p-pci,fsdev=fsdev0,mount_tag=elvara
    -nographic
    -no-reboot
)

info "Running test (${TEST_TIMEOUT}s timeout)..."
set +e
python3 "$WORKDIR/driver.py" "$LOG_DIR/03_qemu.log" "$TEST_TIMEOUT" "${QEMU_ARGS[@]}" 2>&1 \
    | tee "$LOG_DIR/03_serial.log"
DRIVER_RC=${PIPESTATUS[0]}
set -e

# ---- 5. Determine result ----
if [ "$DRIVER_RC" -eq 0 ] \
    && grep -q '---EXIT-STATUS---SUCCESS' "$LOG_DIR/03_qemu.log" 2>/dev/null; then
    RESULT="PASS"
    EXIT_CODE=0
else
    RESULT="FAIL"
    EXIT_CODE=$DRIVER_RC
    [ "$EXIT_CODE" -eq 0 ] && EXIT_CODE=1
fi

# Extract install log from serial output
awk '/---INSTALL-LOG-START---/{flag=1; next}
     /---INSTALL-LOG-END---/{flag=0; next}
     flag' "$LOG_DIR/03_serial.log" > "$LOG_DIR/elvara_install.log" 2>/dev/null || true

# ---- 6. Report ----
echo ""
info "=====================  RESULT: $RESULT  ====================="
echo ""
info "  serial log   $LOG_DIR/03_serial.log"
info "  driver log   $LOG_DIR/03_qemu.log"
info "  install log  $LOG_DIR/elvara_install.log"
[ -f "$LOG_DIR/elvara_install.log" ] && [ ! -s "$LOG_DIR/elvara_install.log" ] && \
    info "  (install log is empty - installer may not have generated it)"

echo "Result: $RESULT" > "$LOG_DIR/result.txt"
echo "Exit code: $EXIT_CODE" >> "$LOG_DIR/result.txt"

exit "$EXIT_CODE"
