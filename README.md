# runpod-h3-i2v

在 Runpod 上快速裝好 **MiniMax H3 圖生影(首幀/首尾幀)**。只裝首尾幀需要的檔案,不含參考圖生影片(ref2va)模型。

*One-step Runpod setup for MiniMax H3 image-to-video (first / first+last frame) in ComfyUI. No reference-to-video model.*

- 適用 32 GB 以上的 NVIDIA 顯示卡:RTX 5090、A6000、A40、RTX 6000 Ada 等
- 模型開機時從官方來源平行下載(45.1 GB),版本鎖定並核對 SHA-256
- ComfyUI、外掛、PyTorch 全部鎖定版本

## 方法一:網頁上開機(最快)

Runpod → Pods → Deploy → 選顯示卡 → Edit Template,填這些:

| 欄位 | 值 |
|---|---|
| Container Image | `runpod/pytorch:3.1.0-cu1281-torch280-ubuntu2404` |
| Container Start Command | 下面那一行 |
| Container Disk | 90 GB |
| Expose HTTP Ports | `8188` |

```
bash -c "curl -fsSL https://raw.githubusercontent.com/marcochen2023/runpod-h3-i2v/main/pod/bootstrap.sh | bash"
```

存成 Template 後,下次選卡就能直接開機,約 2–5 分鐘可用。紀錄出現 `✔ H3 首尾幀環境安裝完成` 後,點 Connect → 8188 進 ComfyUI,左側「工作流」裡有:

- `H3_first_last_720P`:快速預覽
- `H3_first_last_1080P`:兩段取樣放大,正式輸出
- `H3_first_last_1080P_fast`:同上,第二次取樣多接兩個加速節點。這張介面版還沒在 Pod 上執行過,批次版的同一設定實測過

換掉①首幀、②尾幀圖,改③提示詞,按執行。只用首幀時,刪掉②節點。

## 方法二:用自製映像檔

Container Image 改成 `ghcr.io/marcochen2023/runpod-h3-i2v:latest`,Container Start Command 留空,其他相同。

套件全部凍結在映像檔裡,不受 PyPI 或 GitHub 當下狀況影響。但 Runpod 主機沒有它的快取,要先拉 7 GB,實測 7.2–7.5 分鐘才可用,所以平常用方法一。

## 方法三:用程式開機並批次生成

只需要 Python 3.9 以上,不用裝套件。

```
export RUNPOD_KEY_FILE=/path/to/runpod_key.txt    # PowerShell:$env:RUNPOD_KEY_FILE = "C:\路徑\runpod_key.txt"
python client/h3.py avail                         # 查價格與庫存
python client/h3.py up 4 --gpu 5090,a6000,a40     # 開機,4 小時後自動停機。開始計費
python client/h3.py wait
python client/h3.py run examples/jobs.json out    # 批次生成並下載,可中斷重跑
python client/h3.py down                          # 刪除 Pod,停止計費
```

任務檔格式看 [examples/jobs.json](examples/jobs.json)。`size` 可用 `720p`、`720p-v`、`1080p`、`1080p-v`、`1080p-21x9`。

### 選用加速(3.1 新增)

1080P 的時間大多花在放大後的第二次取樣。任務檔或 `film.json` 加上 `"accel"`,只加速這一段,構圖和試拍結果不變:

| `accel` | 做法 | 長鏡頭 |
|---|---|---|
| `off` | 預設,和 3.0 完全相同 | 可 |
| `sol` | **建議**。ComfyUI 內建的稀疏注意力,這一段省 40–48% | 可 |
| `hourglass` | 中間層合併畫面 token,用外掛作者的畫質預設,省 38–42% | 不可 |
| `max` | 兩者都用,採參考影片的設定,省 60–67%,線條會變軟 | 不可 |

小臉、快動作、小字是 Hourglass 的弱點。數據來自 RTX 5090 上三個鏡頭的比較;另外用 `sol` 連續拍了 78 鏡,沒有越拍越慢。

## 方法四:從企劃做到成片

`client/film.py` 是上游的導演層:寫一份 `film.json`,它會檢查規則、組合提示詞、估價、生成關鍵幀,再交給 `h3.py` 拍,最後驗收和剪輯。

```
python client/film.py build  films/lantern/film.json    # 檢查、輸出製片單和估價,不花錢
python client/film.py proof  films/lantern/film.json    # 試拍看動作,要先用 h3.py 開好 Pod
python client/film.py shoot  films/lantern/film.json    # 正片,同一台 Pod 上會沿用試拍
python client/film.py review films/lantern/film.json    # 每鏡輸出 6 格檢查圖,需要 ffmpeg
python client/film.py compare films/lantern/film.json s02   # 比較同一鏡的每次拍攝,pick 換回舊的
python client/film.py cut    films/lantern/film.json    # 剪成 out/lantern.mp4
```

範例片的關鍵幀已備齊,可以直接拍;`films/duel` 示範武戲分段、表情台詞、截圖接續和長鏡頭。給 AI 助理用的說明在 [skills/h3-director/SKILL.md](skills/h3-director/SKILL.md);流程和欄位也看這份。離線測試:`python -W ignore -m unittest discover -s tests`。

## 環境變數

| 變數 | 作用 |
|---|---|
| `H3_EXTRA=lora_v11,lora_fast4,vae_int8` | 加選模型,名稱見 [pod/models.tsv](pod/models.tsv) 第一欄。都是選用;`vae_int8` 解碼快近一倍,用戶端要設 `H3_VAE=int8` |
| `H3_VERIFY=0` | 只核對檔案大小,不算 SHA-256 |
| `COMFY_ARGS` | ComfyUI 額外參數 |
| `H3_DATA` | 模型與輸出資料夾,預設 `/workspace/h3`;掛 Network Volume 時模型會留著,下次不用重抓 |

## 注意

- **ComfyUI 沒有登入機制**,知道 Pod 網址的人就能使用。不要公開 Pod ID,不要把金鑰放進 Pod,用完就刪除。
- 本儲存庫的腳本採 MIT 授權。**模型不在這裡**,它適用 [MiniMax H3 Community License](https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/LICENSE):授權地域不含歐盟、英國、南韓、美國;商用要在介面標示「MiniMax H3」;年營收超過 2,000 萬美元要另外取得書面授權。使用前請自己讀過全文。
- 導演層的錨點、單一運鏡、雙層聲音等概念參考 [viral-video-director](https://github.com/ayi-ai/viral-video-director)(MIT),規則和程式為重新撰寫。
- 選用加速的外掛 [ComfyUI-H3-Hourglass](https://github.com/alisson-anjos/ComfyUI-H3-Hourglass)(GPL-3.0)在開機時從原作者的儲存庫下載,版本鎖定,不包含在這裡。
- 用到的專案:[ComfyUI](https://github.com/comfyanonymous/ComfyUI)(GPL-3.0)、[ComfyUI-MiniMaxH3-PrefixStream](https://github.com/knoic/ComfyUI-MiniMaxH3-PrefixStream)(MIT)、[Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3)、[lightx2v/Minimax-h3-Turbo](https://huggingface.co/lightx2v/Minimax-h3-Turbo)。

Powered by MiniMax H3. 範例圖由 AI 生成。
