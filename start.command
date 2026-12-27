#!/bin/sh
set -eu
cd "$(dirname "$0")/everwell"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

# Build the browser UI on first use and after frontend changes.
(
    cd desktop
    if [ ! -f dist/index.html ] || [ index.html -nt dist/index.html ] ||
       [ package-lock.json -nt dist/index.html ] || [ package.json -nt dist/index.html ] ||
       [ vite.config.ts -nt dist/index.html ] || [ -n "$(find src public -newer dist/index.html -print)" ]; then
        command -v npm >/dev/null || { echo "请先安装 Node.js 20 或更高版本（含 npm）。"; exit 1; }
        if [ ! -x node_modules/.bin/vite ] || [ package-lock.json -nt node_modules/.package-lock.json ]; then
            npm ci --ignore-scripts --no-audit --no-fund
        fi
        npm run build:web
    fi
)

if [ -x backend/.venv/bin/python ]; then
    exec backend/.venv/bin/python -IB scripts/start_local.py "$@"
fi
if command -v uv >/dev/null; then
    exec uv run --link-mode=copy --no-project --python 3.12 --with-requirements backend/requirements.txt python -IB scripts/start_local.py "$@"
fi
echo "请安装 uv，或在 everwell/backend/.venv 中安装 Python 依赖。"
exit 1
