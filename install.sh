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
    echo -e "${CYAN}Checking network connection...${NC}"
    if ! ping -c 1 -W 3 8.8.8.8 &> /dev/null && ! ping -c 1 -W 3 1.1.1.1 &> /dev/null; then
        echo -e "${RED}Error: No network connection. Please connect to the internet first.${NC}"
        exit 1
    fi
    echo -e "${GREEN}Network connected.${NC}"

    echo -e "${CYAN}Checking GitHub connectivity...${NC}"
    GITHUB_OK=false
    RAW_OK=false
    if curl -s --connect-timeout 5 -o /dev/null -w "%{http_code}" "https://github.com" | grep -q 200; then
        GITHUB_OK=true
    fi
    if curl -s --connect-timeout 5 -o /dev/null -w "%{http_code}" "https://raw.githubusercontent.com" | grep -q 200; then
        RAW_OK=true
    fi

    if [ "$GITHUB_OK" = false ] || [ "$RAW_OK" = false ]; then
        echo -e "${YELLOW}Warning: GitHub or raw.githubusercontent.com is unreachable.${NC}"
        echo -e "${YELLOW}  GitHub: $([ "$GITHUB_OK" = true ] && echo 'reachable' || echo 'unreachable')${NC}"
        echo -e "${YELLOW}  raw.githubusercontent.com: $([ "$RAW_OK" = true ] && echo 'reachable' || echo 'unreachable')${NC}"
        echo -n -e "${YELLOW}Continue installation anyway? (y/N) ${NC}"
        read -r ans
        if [ "$ans" != "y" ] && [ "$ans" != "Y" ]; then
            echo -e "${RED}Installation cancelled.${NC}"
            exit 1
        fi
    fi
}

_network_check

REPO_URL="https://github.com/ElvaraOS-Team/ElvaraInstaller.git"
BRANCH="dev_cusotm"
TAR_URL="https://github.com/ElvaraOS-Team/ElvaraInstaller/archive/refs/heads/${BRANCH}.tar.gz"

# 检查必要工具，缺失则通过 pacman 安装
_missing=""
for _cmd in python3 git curl tar; do
    if ! command -v "$_cmd" &> /dev/null; then
        _missing="$_missing $_cmd"
    fi
done
if [ -n "$_missing" ]; then
    echo -e "${YELLOW}Missing tools:${_missing}, attempting to install...${NC}"
    if command -v pacman &> /dev/null; then
        pacman -Sy --noconfirm $_missing || { echo -e "${RED}Installation failed, please install missing tools manually and retry.${NC}"; exit 1; }
    else
        echo -e "${RED}pacman not available, please install missing tools manually and retry.${NC}"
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

# 清理
cd /
rm -rf "$TEMP_DIR"

echo -e "${GREEN}Done. You may reboot now.${NC}"