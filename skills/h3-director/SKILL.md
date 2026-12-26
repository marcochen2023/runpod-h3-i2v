---
name: h3-director
description: 把一句話主題或參考片分析,寫成 MiniMax H3 首尾幀影片的企劃檔 film.json,並用 film.py 檢查、編譯、拍攝、驗收、剪輯。使用者要做廣告短片、宣傳片、分鏡、首尾幀圖生影,或提到 film.json、H3、Runpod 拍片時使用。
---

# H3 導演

你負責寫 `film.json`。固定描述的拼接、字數、必填欄位、拍攝長度都由 `client/film.py` 處理,不要手寫最終提示詞。

## 流程

| 步驟 | 做什麼 | 花錢 |
|---|---|---|
| 1 | 問清楚主題、長度、比例、用途。有參考片就先照 [reference-analysis.md](reference-analysis.md) 分析 | |
| 2 | `python client/film.py new films/片名 3 5 7 5`,填好 `film.json` | |
| 3 | `python client/film.py check …`,✘ 全部修完,⚠ 逐條判斷 | |
| 4 | `python client/film.py build …`,把 `build/製片單.md` 和估價給使用者看,**取得同意再往下** | |
| 5 | `film.py stills …` 生成關鍵幀,或使用者自己照製片單生成後放進 `stills/`。**逐張看過** | 圖片 API |
| 6 | `python client/h3.py up 2 --gpu 5090,a40,a6000` → `h3.py wait` → `film.py shoot …` | Pod 按時計費 |
| 7 | `film.py review …`,逐張看 `review/`。不合格的改 `action` 或加 `"take": 2`,重跑 `shoot`,只會重拍改過的鏡頭 | Pod |
| 8 | 都合格後 `h3.py down`,確認帳戶裡沒有 Pod | 停止計費 |
| 9 | `film.py cut …`,成片在 `out/` | |

關鍵幀不滿意就在步驟 5 解決:重畫一張圖比重拍一鏡便宜,而且畫錯的圖一定拍出錯的影片。

## film.json

欄位內容寫英文,台詞保留原文。完整範例:[films/lantern/film.json](../../films/lantern/film.json)。

| 欄位 | 說明 |
|---|---|
| `title`、`size`、`seconds` | 片名;`720p`、`1080p`(加 `-v` 是直式)、`1080p-21x9`;成片秒數,要等於各鏡 `cut` 總和 |
| `look` | `photo` 或 `anime`,決定圖片提示詞要避開哪些廉價感;可用 `avoid` 自訂 |
| `style` | 所有關鍵幀共用的畫風、主光源方向與色溫、鏡頭和底片質感 |
| `style_video` | 影片提示詞用的短版畫風。沒寫就用 `style` |
| `cast.<代號>.look` | 完整外觀,約 35 個英文字:材質、顏色、配件數量。每張關鍵幀逐字重複 |
| `cast.<代號>.tag` | 一句話辨識,用在影片提示詞 |
| `cast.<代號>.ref` | 參考圖。沒給就用該角色第一次出現的首幀 |
| `music` | `{"file": "song.mp3", "start": 0, "volume": 0.9, "clips_volume": 0.5}` |

每個鏡頭:

| 欄位 | 說明 |
|---|---|
| `id`、`role`、`cut` | 編號、用途備註、剪進成片的秒數。拍攝長度會自動多留 0.5 秒 |
| `scene` | **第一格畫面**:景別、構圖、位置、留白。只寫看得到的 |
| `camera` | 只能選一個:`locked` `push_in` `pull_back` `pan_left` `pan_right` `tilt_up` `tilt_down` `track_back` `track_side` `handheld`,或 12 字以內自訂 |
| `action` | **只寫會動的部分**,一個動作,50 字以內,15 字左右最常用 |
| `end` | 尾幀和首幀的差別。只寫改變的地方;省略就只用首幀 |
| `ambient`、`foley` | 持續的環境聲、和動作同步的一個聲音,兩個都要 |
| `line`、`language` | 台詞和語言(預設 `Mandarin Chinese`) |
| `first`、`last` | 改用現成圖片。`"first": "@s03"` 表示從 s03 的最後一張接下去 |
| `in` | 剪輯時從第幾秒開始取 |
| `take`、`seed` | 重拍時把 `take` 加 1 就會換種子 |
| `beats` | 長鏡頭:`[{"action", "end", "seconds"}, …]`,前後動作無縫接續 |

## 節奏

20 秒四鏡是廣告片的起點:3 秒全景對比 → 5 秒材質近景 → 7 秒手或人物的互動 → 5 秒主體定格。宣傳片、劇情片依內容自己排;要對音樂時,把 `cut` 設成拍長的整數倍。

## 寫作規則

程式會檢查前七條,後面的靠你判斷。

1. 不寫 epic、stunning、masterpiece 這類空話,改寫材質、光線、構圖。
2. `action` 不重抄首幀已有的外觀和背景。
3. 畫面沒有火、煙、武器,`action` 和聲音就不要提。
4. 人物不要用否定句。「沒有別人」改成「the air behind her stays empty and clear」。
5. 方向寫 `screen left`、`screen right`,並和 `end` 一致。
6. 接續段(`beats` 第 2 段起)先維持上一段的姿勢一拍。
7. 台詞長度要講得完。
8. 一鏡一個動作。同時寫兩個手部動作,容易多出一隻手。
9. 煙、霧、塵、火越少越好,後半段容易長成一團。
10. 相鄰關鍵幀的景別要接近,全身接半身會變成跳切。

## 安全

- `h3.py up` 之後就開始計費,開機前一定要先取得使用者同意;結束一定要 `down`。
- 金鑰只從環境變數或金鑰檔讀取,不寫進 `film.json`、文件或對話。
- 不要把真人照片當參考圖去生成當事人沒做過的事。
