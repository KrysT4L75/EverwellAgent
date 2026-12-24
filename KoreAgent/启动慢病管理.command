#!/bin/zsh
set -eu
cd -- "$(dirname -- "$0")"
if [[ -x runtime/bin/python3.12 ]]; then
    exec runtime/bin/python3.12 -IB scripts/start_local.py "$@"
fi
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if [[ ! -f desktop/dist/index.html ]]; then
    echo "当前为源码目录，请先构建桌面界面，或使用已打包的 Apple 芯片本机版。"
    exit 1
fi
if command -v uv >/dev/null; then
    exec uv run --no-project --python 3.12 --with-requirements backend/requirements.txt python -IB scripts/start_local.py "$@"
fi
if [[ -x backend/.venv/bin/python ]]; then
    exec backend/.venv/bin/python -IB scripts/start_local.py "$@"
fi
echo "请使用完整的本机版压缩包，或为源码版安装 uv 以及 Python 3.12。"
exit 1
