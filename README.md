# ElvaraInstaller

[![Python](https://img.shields.io/badge/Python-3.11+-blue.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Arch%20Linux-1793d1.svg)](https://archlinux.org/)
[![License](https://img.shields.io/badge/License-GPL--3.0-blue.svg)](LICENSE)

基于 Python 的 Arch Linux 安装程序，支持自定义。

## dev_custom 分支的 Python 安装流程

此分支用于 ElvaraOS 全新安装，模板保留在 main。GUI 和两个 CLI 共用 installer/pipeline.py。先检查所选桌面的本地资源，再执行分区、挂载、pacstrap、用户创建和 GRUB 安装。桌面阶段结束后重新生成 initramfs 与 GRUB 菜单。当前根文件系统是 ext4，内核是 linux-zen。

### 上游与代码位置

Shorin 参考版本为 [abd0af5](https://github.com/SHORiN-KiWATA/shorin-arch-setup/tree/abd0af5aa35ed07c923653bd4550939d1ad1643e)。custom/shorin-arch-setup 保留上游资源、LICENSE 和 THIRD_PARTY_LICENSES.md。更新子模块后需要核对软件包名称、登录服务、会话文件及配置路径。Python 逻辑不会随子模块自动更新。

| 文件 | 职责 |
| --- | --- |
| installer/disk.py | GPT 空间与分区边界检查，挂载文件系统 |
| installer/pipeline.py | 共用阶段、用户、基础引导和最终启动文件检查 |
| installer/target.py | chroot、软件源、软件包、驱动、临时授权、配置文件部署 |
| installer/desktops.py | 桌面配置、第三方初始化工具、登录服务与会话验证 |
| installer/shorin.py | 可选模块、安装顺序、品牌资源与报告 |
| custom/custom.py | GUI 与 TTY 选择器 |

在全新检出且已提交子模块引用的工作区中运行以下命令。已有未提交子模块更改时先确认版本，避免切回旧引用。

```bash
git submodule update --init --recursive
python3 -B -m unittest -v test_shorin
bash package.sh
```

发布包应同时保留 dist/ElvaraInstaller 和与可执行文件同级的 custom/。在 ElvaraOS 仓库中运行 `INSTALLER_SRC=../ElvaraInstaller bash build.sh --dev` 可以联调本地副本。正式 ISO 需要先发布本分支和子模块引用，再更新 ElvaraOS 的 INSTALLER_REV。

### 软件包分层

| custom 目录下的文件 | 安装条件 | 失败处理 |
|---|---|---|
| packages.txt | 所有安装，交给 pacstrap | 中止 |
| packages-hardware.txt | 基础引导完成后默认安装 | 分组重试并记录失败包 |
| packages-storage.txt | 基础引导完成后默认安装 | 分组重试并记录失败包 |
| packages-desktop.txt | 选择图形桌面 | 中止 |
| packages-extra.txt | 选择图形桌面并勾选附加软件 | 分组重试并记录失败包 |

附加软件包含游戏、开发工具和其他应用，Shorin 应用清单也跟随该选项。安装 iwd 软件包不会自动切换 Wi-Fi 后端。选中对应功能时才配置 NetworkManager。

### 功能范围和诊断

- 纯基础系统跳过桌面、AUR 和图形登录配置。iwd、Windows 引导检测、常用应用由用户选择。
- 桌面模式从 archlinuxcn 安装 yay、paru，再验证上游公钥并启用 Shorin 源。构建期间仅为目标用户创建临时 pacman 免密规则，正常退出和异常退出时清理。强制断电后需检查目标系统的 /etc/sudoers.d/zz-elvara-build。
- 显卡驱动由 chwd 检测。硬件安装失败可能只给出警告，需检查实际硬件。桌面必要包、登录服务、会话或内核文件检查失败会中止。
- 安装日志位于 Live 环境 /tmp/elvara_install.log。目标 /var/log/elvara-install.json 记录定制阶段的结果，后续启动检查以安装器最终状态为准。
- 上游的 Btrfs 快照及回滚、已有系统增量更新、全部桌面插件与个性化设置未移植。End4、iNiR、Caelestia 等仍使用各自的第三方工具。第三方工具可能要求在已启动的用户会话中运行。
- 离线测试模拟系统命令，未验证包仓库、显卡或实际启动。发布前用空白虚拟磁盘分别验证 BIOS、UEFI、基础系统、KDE、Minimal Niri 和第三方桌面。检查重启登录、网络、音频及失败日志。不要用有重要数据的磁盘首次试装。
