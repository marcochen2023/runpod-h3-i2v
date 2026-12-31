#!/usr/bin/env bash
# 安裝 PyTorch、ComfyUI 與外掛。映像檔建置和「官方映像檔+開機安裝」共用同一份。
# 用法:install.sh torch|comfy
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); . "$HERE/versions.env"
COMFY=${COMFY_DIR:-/opt/ComfyUI}; export PIP_BREAK_SYSTEM_PACKAGES=1 PIP_ROOT_USER_ACTION=ignore PIP_DISABLE_PIP_VERSION_CHECK=1

# 先問 pip 要裝哪些檔案,再用 aria2 多線下載。有些機房 PyPI 單線極慢,會卡住安裝。
local_args() {   # 去掉 --index-url 和它的值
  while [ $# -gt 0 ]; do case "$1" in --index-url) shift 2 ;; *) printf '%s ' "$1"; shift ;; esac; done
}
fast_pip() {
  local d; d=$(mktemp -d)
  if command -v aria2c >/dev/null && python3 -m pip install --dry-run --quiet --report "$d/r.json" "$@"; then
    python3 - "$d" <<'PY'
import json, sys
d = sys.argv[1]
open(d + '/u.txt', 'w').write(''.join(i['download_info']['url'] + '\n' for i in json.load(open(d + '/r.json'))['install'] if i['download_info']['url'].startswith('http')))
PY
    if [ -s "$d/u.txt" ]; then aria2c -x16 -s16 -k1M -j16 --file-allocation=none --console-log-level=warn --summary-interval=0 -d "$d/w" -i "$d/u.txt" >/dev/null || true; fi
    # 先只用剛下載的檔案裝(不再連網重抓),缺檔才退回一般安裝
    python3 -m pip install --quiet --no-cache-dir --no-index --find-links "$d/w" $(local_args "$@") || python3 -m pip install --no-cache-dir "$@"
  else
    python3 -m pip install --no-cache-dir "$@"
  fi
  rm -rf "$d"
}

case "${1:-}" in
  torch) fast_pip -U $TORCH_PKGS --index-url "$TORCH_INDEX" ;;
  comfy)
    get() { mkdir -p "$3"; git -C "$3" init -q; git -C "$3" fetch -q --depth 1 "$1" "$2"; git -C "$3" checkout -q FETCH_HEAD; }
    get "$COMFY_REPO" "$COMFY_COMMIT" "$COMFY"
    get "$PS_REPO" "$PS_COMMIT" "$COMFY/custom_nodes/ComfyUI-MiniMaxH3-PrefixStream"
    # 選用外掛:抓不到只是不能用 Hourglass 加速,不擋住安裝
    HG="$COMFY/custom_nodes/ComfyUI-H3-Hourglass"; get "$HG_REPO" "$HG_COMMIT" "$HG" || { rm -rf "$HG"; echo "⚠ Hourglass 外掛下載失敗,accel=hourglass/max 不能用"; }
    grep -vE '^#|^torch(vision|audio)?$' "$COMFY/requirements.txt" > /tmp/req.txt
    fast_pip -r /tmp/req.txt -c "$HERE/constraints.txt"
    touch "$COMFY/.h3_installed" ;;
  *) echo "用法:install.sh torch|comfy"; exit 2 ;;
esac
