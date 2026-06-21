#!/usr/bin/env bash
set -e

if [ ! -d ./.venv ]; then
    python3 -m venv .venv
    ./.venv/bin/pip install -r requirements.txt
fi

source ./.venv/bin/activate

pyinstaller --onefile \
    --icon=elvara.png \
    --exclude-module custom \
    --add-data "installer:installer" \
    main.py

mv dist/main dist/ElvaraInstaller