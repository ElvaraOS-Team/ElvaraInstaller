# 自动化测试 — test_install.sh

使用 QEMU 启动真实 Arch ISO 虚拟机，全自动测试 ElvaraOS 安装程序。

## 与真实安装环境的一致性

| 方面 | 本测试 | 真实 Arch ISO |
|---|---|---|
| 内核 | 使用 ISO 原版 kernel + initrd | 完全相同 |
| Systemd | 作为 PID 1 运行 | 完全相同 |
| 网络 | QEMU 用户模式（NAT） | 类似（DHCP） |
| EFI | 无（BIOS 模式） | 支持 UEFI 可选 |
| 磁盘 | 16G qcow2 虚拟磁盘 | 真实磁盘 |
| 9p 共享目录 | 挂载宿主机代码到 `/mnt/elvara` | 不适用 |
| 安装日志 | 全程串口输出 + `tee` 保存 | `elvara_install.log` |

## 前置条件

- `qemu-system-x86_64`（含 KVM 加速）
- `python3`
- `curl`、`awk`、`blkid`
- root 权限（需要 `mount -o loop`、KVM 等）

## 用法

```bash
sudo ./test_install.sh
```

### 可选环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `TEST_TIMEOUT` | `600` | 单次测试超时（秒） |

```bash
sudo TEST_TIMEOUT=300 ./test_install.sh
```

## 测试流程

1. **下载 Arch ISO** — 自动下载最新 ISO，缓存到 `~/.cache/elvara-test/`
2. **提取内核/initrd** — 挂载 ISO，提取 `vmlinuz-linux` 和 `initramfs-linux.img`
3. **创建虚拟磁盘** — 16G qcow2，作为安装目标
4. **启动 QEMU** — 使用提取的内核 + 串口控制台（`console=ttyS0`）
5. **Python 驱动** — 通过 PTY 自动交互：

   ```
   等待登录 → 挂载 9p 共享 → heredoc 方式运行安装程序 →
   收集日志 → poweroff
   ```

   安装程序自动回答：

   | 步骤 | 回答 |
   |---|---|
   | 网络连通性确认（如需要） | y |
   | 选择磁盘 | 1 |
   | 用户名 | testuser |
   | 密码 | testpass |
   | 主机名 | elvara-test |
   | 时区 | Asia/Shanghai |
   | 键盘布局 | us |
   | 配置国内镜像源 | n |
   | 桌面环境选择（`pre_run`） | 随机 1~13 |

6. **导出安装日志** — poweroff 前 `cat /tmp/elvara_install.log` 通过串口输出
7. **报告结果** — 打印 PASS/FAIL 及日志路径
8. **清理** — 删除临时文件

## 日志输出

所有日志保存在 `/tmp/elvara_test_<timestamp>/`：

| 文件 | 内容 |
|---|---|
| `01_disk.log` | `qemu-img create` 输出 |
| `03_qemu.log` | Python 驱动日志（含时间戳和完整串口输出） |
| `03_serial.log` | 实时串口输出（`tee` 保存） |
| `elvara_install.log` | 安装器内部日志（从串口输出中提取） |
| `result.txt` | 测试结论 |

## 退出码

- `0` — 安装程序正常完成（PASS）
- `1` — 安装程序失败或超时
- `999` — 驱动脚本异常

## 注意事项

- 测试全程需要网络连接（下载 ISO、安装包）
- QEMU 使用 `-no-reboot`，guest poweroff 后自动退出
- 9p 共享以 `security_model=passthrough` 挂载，需要确保文件权限可读
- 自动删除临时文件（`/tmp/elvara_test_qemu_*`）
- ISO 缓存到 `~/.cache/elvara-test/`，下次不会重复下载
