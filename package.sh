#!/usr/bin/env bash
set -e
[[ -s custom/shorin-arch-setup/resources/shorin-arch/shorin-arch.asc ]] || git submodule update --init --depth 1 -- custom/shorin-arch-setup

if [ ! -d ./.venv ]; then
    python3 -m venv .venv
    ./.venv/bin/pip install -r requirements.txt
fi

source ./.venv/bin/activate

pyinstaller --onefile \
    --icon=elvara.png \
    --hidden-import installer.shorin --exclude-module custom \
    --add-data "installer:installer" \
    main.py

mv dist/main dist/ElvaraInstaller