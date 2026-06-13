#!/usr/bin/env bash

set -e

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

if [ "$EUID" -ne 0 ]; then
    if command -v sudo &> /dev/null; then
        echo -e "${YELLOW}Root privileges required. Restarting with sudo...${NC}"
        exec sudo bash "$0" "$@"
    else
        echo -e "${RED}Error: Root privileges required but sudo is not installed.${NC}"
        exit 1
    fi
    exit
fi

# 网络环境检测
_network_check() {
    echo -e "${CYAN}检查网络连接...${NC}"
    if ! ping -c 1 -W 3 8.8.8.8 &> /dev/null && ! ping -c 1 -W 3 1.1.1.1 &> /dev/null; then
        echo -e "${RED}Error: 网络未连接。请先联网再运行安装程序。${NC}"
        exit 1
    fi
    echo -e "${GREEN}网络已连接。${NC}"

    echo -e "${CYAN}检查 GitHub 连通性...${NC}"
    GITHUB_OK=false
    RAW_OK=false
    if curl -s --connect-timeout 5 -o /dev/null -w "%{http_code}" "https://github.com" | grep -q 200; then
        GITHUB_OK=true
    fi
    if curl -s --connect-timeout 5 -o /dev/null -w "%{http_code}" "https://raw.githubusercontent.com" | grep -q 200; then
        RAW_OK=true
    fi

    if [ "$GITHUB_OK" = false ] || [ "$RAW_OK" = false ]; then
        echo -e "${YELLOW}警告: GitHub 或 raw.githubusercontent.com 无法访问。${NC}"
        echo -e "${YELLOW}  GitHub: $([ "$GITHUB_OK" = true ] && echo '可访问' || echo '不可访问')${NC}"
        echo -e "${YELLOW}  raw.githubusercontent.com: $([ "$RAW_OK" = true ] && echo '可访问' || echo '不可访问')${NC}"
        echo -n -e "${YELLOW}是否仍要继续安装？(y/N) ${NC}"
        read -r ans
        if [ "$ans" != "y" ] && [ "$ans" != "Y" ]; then
            echo -e "${RED}安装已取消。${NC}"
            exit 1
        fi
    fi
}

_network_check

REPO_URL="https://github.com/ElvaraOS-Team/ElvaraInstaller.git"
BRANCH="main"
TAR_URL="https://github.com/ElvaraOS-Team/ElvaraInstaller/archive/refs/heads/${BRANCH}.tar.gz"

# 检查必要工具，缺失则通过 pacman 安装
_missing=""
for _cmd in python3 git curl tar; do
    if ! command -v "$_cmd" &> /dev/null; then
        _missing="$_missing $_cmd"
    fi
done
if [ -n "$_missing" ]; then
    echo -e "${YELLOW}缺失以下工具:${_missing}，尝试安装...${NC}"
    if command -v pacman &> /dev/null; then
        pacman -Sy --noconfirm $_missing || { echo -e "${RED}安装失败，请手动安装缺失工具后重试。${NC}"; exit 1; }
    else
        echo -e "${RED}pacman 不可用，请手动安装缺失工具后重试。${NC}"
        exit 1
    fi
fi

TEMP_DIR=$(mktemp -d)
cd "$TEMP_DIR"
if command -v git &> /dev/null; then
    echo -e "${CYAN}Cloning repository with git...${NC}"
    git clone --depth 1 -b "$BRANCH" "$REPO_URL" repo
else
    echo -e "${YELLOW}Git not found. Falling back to curl download...${NC}"
    curl -L "$TAR_URL" -o repo.tar.gz
    tar xzf repo.tar.gz
    mv elvara-installer-* repo
fi

cd repo
echo -e "${GREEN}Starting installer...${NC}"
python3 main.py

# 5. 清理
cd /
rm -rf "$TEMP_DIR"

echo -e "${GREEN}Done. You may reboot now.${NC}"