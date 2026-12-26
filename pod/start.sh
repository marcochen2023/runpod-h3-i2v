#!/usr/bin/env bash
# Pod 開機進入點。模型下載、ComfyUI 安裝同時進行;兩者都好了才算 READY。
# 環境變數:H3_EXTRA(加選模型,逗號分隔)、H3_VERIFY=0(只核對大小,不算 SHA-256)、COMFY_ARGS(ComfyUI 額外參數)、H3_DATA(資料夾)
HERE=$(cd "$(dirname "$0")" && pwd); . "$HERE/versions.env"
DATA=${H3_DATA:-/workspace/h3}; export COMFY_DIR=${COMFY_DIR:-/opt/ComfyUI} PIP_BREAK_SYSTEM_PACKAGES=1 PYTHONUNBUFFERED=1
mkdir -p "$DATA"/{models/.part,input,output,temp,user/default/workflows,logs}
exec > >(tee -a "$DATA/logs/setup.log") 2>&1
SECONDS=0; rm -f "$DATA/READY"
stage() { echo "STAGE $1 (${SECONDS}s)"; echo "$1" > "$DATA/stage"; }
die() { stage "FAILED $1"; echo "✘ $2"; sleep infinity; }   # 停在這裡方便看紀錄;仍在計費

# 加選組別寫錯就立刻停下,不要裝完才發現少模型
for x in $(echo "${H3_EXTRA:-}" | tr ',' ' '); do cut -f1 "$HERE/models.tsv" | grep -qx "$x" || die extra "models.tsv 沒有 $x 這個組別"; done

stage gpu
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader || die gpu "找不到顯示卡,請刪除這台換一台"
CUDA=$(nvidia-smi | grep -oE 'CUDA[ A-Za-z]*Version: [0-9]+' | grep -oE '[0-9]+$')
echo "主機 CUDA ${CUDA:-?};容器記憶體上限 $(cat /sys/fs/cgroup/memory.max 2>/dev/null || echo ?)"
if ! command -v aria2c >/dev/null || ! command -v ffmpeg >/dev/null; then
  stage apt; apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends git curl aria2 ffmpeg ca-certificates >/dev/null || die apt "系統套件安裝失敗"
fi
if [ -n "${PUBLIC_KEY:-}" ] && command -v sshd >/dev/null; then
  mkdir -p ~/.ssh /run/sshd; echo "$PUBLIC_KEY" > ~/.ssh/authorized_keys; chmod 700 ~/.ssh; chmod 600 ~/.ssh/authorized_keys; ssh-keygen -A >/dev/null; "$(command -v sshd)"; echo "SSH 已啟動"
fi

# ---- 模型:先下載到 .part,大小和雜湊都對才搬進正式資料夾,ComfyUI 不會看到半個檔 ----
one_model() {   # 資料夾 檔名 位元組 sha 網址
  local dst="$DATA/models/$1/$2" tmp="$DATA/models/.part/$2" n t0=$SECONDS; mkdir -p "$DATA/models/$1"
  [ -f "$dst" ] && [ "$(stat -c%s "$dst")" = "$3" ] && { echo "已有 $2"; return 0; }
  for n in 1 2 3 4; do
    aria2c -c -x16 -s16 -k 4M --file-allocation=none --auto-file-renaming=false --max-tries=8 --retry-wait=3 --console-log-level=error --summary-interval=0 --download-result=hide -d "$DATA/models/.part" -o "$2" "$5" >/dev/null
    if [ "$(stat -c%s "$tmp" 2>/dev/null)" = "$3" ] && [ ! -f "$tmp.aria2" ]; then
      if [ "${H3_VERIFY:-1}" = 0 ] || [ "$(sha256sum "$tmp" | cut -d' ' -f1)" = "$4" ]; then mv -f "$tmp" "$dst"; echo "模型就緒 $2($((SECONDS - t0))s)"; return 0; fi
      echo "雜湊不符,重新下載 $2"; rm -f "$tmp"
    fi
    sleep 3
  done
  echo "✘ 下載失敗 $2"; return 1
}
models() {
  local set dir name size sha url fail=0 pids=() p
  while IFS=$'\t' read -r set dir name size sha url; do
    case "$set" in ''|\#*) continue ;; core) ;; *) case ",${H3_EXTRA:-}," in *",$set,"*) ;; *) continue ;; esac ;; esac
    one_model "$dir" "$name" "$size" "$sha" "${url%$'\r'}" & pids+=($!)
  done < "$HERE/models.tsv"
  for p in "${pids[@]}"; do wait "$p" || fail=1; done
  return $fail
}
models & MODELS=$!

# ---- 程式:映像檔已內建就跳過 ----
if [ ! -f "$COMFY_DIR/.h3_installed" ]; then
  if [ "${CUDA:-0}" -ge 13 ]; then stage torch; bash "$HERE/install.sh" torch || die torch "PyTorch 安裝失敗"
  else echo "主機 CUDA 低於 13,沿用映像檔內建的 PyTorch"; fi
  stage comfy; bash "$HERE/install.sh" comfy || die comfy "ComfyUI 安裝失敗"
fi
python3 -c "import torch;assert torch.cuda.is_available();x=torch.ones(8,device='cuda').sum().item();print('TORCH',torch.__version__,torch.cuda.get_device_name(0))" || die cuda "PyTorch 用不到顯示卡(驅動太舊或顯示卡故障),請刪除這台換一台"
cp -n "$HERE"/../workflows/*.json "$DATA/user/default/workflows/" 2>/dev/null; cp -n "$HERE"/../examples/*.jpg "$DATA/input/" 2>/dev/null

stage serve
( cd "$COMFY_DIR"; while true; do
    # 有些主機的容器記憶體只有約 47 GB,關閉固定記憶體才不會在解碼 1080P 時被系統終止
    python3 main.py --listen 0.0.0.0 --port 8188 --disable-pinned-memory --models-directory "$DATA/models" --input-directory "$DATA/input" \
      --output-directory "$DATA/output" --temp-directory "$DATA/temp" --user-directory "$DATA/user" ${COMFY_ARGS:-} 2>&1 | tee -a "$DATA/logs/comfy.log"
    echo "ComfyUI 結束,5 秒後重啟"; sleep 5
  done ) & SERVE=$!
stage models; wait $MODELS || die models "有模型下載失敗,重開 Pod 會從中斷處續傳"
until curl -fs -o /dev/null http://127.0.0.1:8188/system_stats; do sleep 1; done
touch "$DATA/READY"; stage ready; echo "✔ H3 首尾幀環境安裝完成,共 ${SECONDS} 秒。打開 8188 埠即可使用。"
wait $SERVE
