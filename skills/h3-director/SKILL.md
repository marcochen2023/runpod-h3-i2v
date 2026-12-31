---
name: h3-director
description: 把一句話主題或參考片分析,寫成 MiniMax H3 首尾幀影片的企劃檔 film.json,並用 film.py 檢查、編譯、拍攝、驗收、剪輯。使用者要做廣告短片、宣傳片、分鏡、首尾幀圖生影,或提到 film.json、H3、Runpod 拍片時使用。
---

# H3 導演

你負責寫 `film.json`。固定描述的拼接、字數、必填欄位、拍攝長度都由 `client/film.py` 處理,不要手寫最終提示詞。

## 流程

| 步驟 | 做什麼 | 花錢 |
|---|---|---|
| 1 | 問清楚下面「開工前要知道的事」。使用者給了圖片就**先看圖**,`look` 照圖上的樣子寫。有參考片就先照 [reference-analysis.md](reference-analysis.md) 分析 | |
| 2 | `python client/film.py new films/片名 3 5 7 5`,填好 `film.json` | |
| 3 | `python client/film.py check …`,✘ 全部修完,⚠ 逐條判斷 | |
| 4 | `python client/film.py build …`,把 `build/製片單.md` 和估價給使用者看,**取得同意再往下** | |
| 5 | `film.py stills …` 生成關鍵幀,或使用者自己照製片單生成後放進 `stills/`。**逐張看過** | 圖片 API |
| 6 | `python client/h3.py up 2 --gpu 5090,a40,a6000` → `h3.py wait` → `film.py shoot …` | Pod 按時計費 |
| 6a | 動作複雜、打鬥、多段長鏡頭:先 `film.py proof …`,再 `film.py review … --proof` 看動作。改好才 `shoot`,同一台 Pod 上會沿用試拍 | Pod |
| 7 | `film.py review …`,逐張看 `review/`。不合格的先 `film.py note … 鏡頭 "問題"` 記下來,再改 `action` 或加 `"take": 2`,重跑 `shoot`。重拍後用 `film.py compare … 鏡頭` 比較,舊的比較好就 `pick` 換回 | Pod |
| 8 | 都合格後 `h3.py down`,確認帳戶裡沒有 Pod | 停止計費 |
| 9 | `film.py cut …`,成片在 `out/` | |

關鍵幀不滿意就在步驟 5 解決:重畫一張圖比重拍一鏡便宜,而且畫錯的圖一定拍出錯的影片。

## 開工前要知道的事

用途和觀眾、片長和比例、畫風、人物(外觀**和個性**)、場景、故事或要展示的重點、有沒有台詞、要不要配樂。缺的用合理預設補上,並在製片單前告訴使用者你補了什麼。只有會改變成品方向的才問。

## film.json

欄位內容寫英文,台詞保留原文。完整範例:[films/lantern/film.json](../../films/lantern/film.json);文武戲、截圖接續、長鏡頭看 [films/duel/film.json](../../films/duel/film.json)。

| 欄位 | 說明 |
|---|---|
| `title`、`size`、`seconds` | 片名;`720p`、`1080p`(加 `-v` 是直式)、`1080p-21x9`;成片秒數,要等於各鏡 `cut` 總和 |
| `look` | `photo` 或 `anime`,決定圖片提示詞要避開哪些廉價感;可用 `avoid` 自訂 |
| `style` | 所有關鍵幀共用的畫風、主光源方向與色溫、鏡頭和底片質感 |
| `style_video` | 影片提示詞用的短版畫風。沒寫就用 `style` |
| `cast.<代號>.look` | 完整外觀,約 35 個英文字:材質、顏色、配件數量。每張關鍵幀逐字重複 |
| `cast.<代號>.tag` | 一句話辨識,用在影片提示詞 |
| `cast.<代號>.ref` | 參考圖。沒給就用該角色第一次出現的首幀 |
| `cast.<代號>.manner` | 個性和舉止,一句話,例如 `Reserved and proud, speaks slowly`。只在有台詞或表情的鏡頭使用 |
| `places.<代號>` | 固定場景:`look`(場景描述,逐字重複)、`ref`(場景參考圖)。同一地點的不同方向分開定義,例如 `hall_front`、`hall_back` |
| `lora` | `v1.0`(預設)、`v1.1`(同級)、`fast4`(快約 38%,但打鬥會出現雙刃,只適合近景或看構圖)。後兩種開機要加選 |
| `accel` | 第二次取樣的加速:`off`(預設)、`sol`、`hourglass`、`max`,只用於 1080P。整片設定時,武戲和長鏡頭會自動改用較保守的選項;鏡頭裡也可以各自寫 `accel` |
| `prompt_format` | 寫 `official` 會改用官方指南的首行和台詞標記;預設是拍過 10 支 PV 的格式 |
| `music` | `{"file": "song.mp3", "start": 0, "volume": 0.9, "clips_volume": 0.5}` |

每個鏡頭:

| 欄位 | 說明 |
|---|---|
| `id`、`role`、`cut` | 編號、用途備註、剪進成片的秒數。拍攝長度會自動多留 0.5 秒 |
| `place` | 用哪個固定場景 |
| `frame` | 景別:`extreme_wide` `wide` `full` `medium` `close` `extreme_close` `over_shoulder`。連續三鏡相同會提醒 |
| `mode` | `talk` 文戲、`fight` 武戲、不寫是一般。武戲的動作上限放寬到 90 字 |
| `scene` | **第一格畫面**:景別、構圖、位置、留白。只寫看得到的 |
| `camera` | 只能選一個:`locked` `push_in` `pull_back` `pan_left` `pan_right` `tilt_up` `tilt_down` `track_back` `track_side` `handheld`,或 12 字以內自訂 |
| `action` | **只寫會動的部分**,一個動作,50 字以內,15 字左右最常用 |
| `phases` | 代替 `action`:`[{"at": 0, "do": "…"}, {"at": 1.5, "do": "…"}]`,秒數從本鏡開頭算起,程式會換成時間碼 |
| `face` | 一個表情變化,30 字以內,只寫眉、眼、嘴 |
| `end` | 尾幀和首幀的差別。只寫改變的地方;省略就只用首幀 |
| `ambient`、`foley` | 持續的環境聲、和動作同步的一個聲音,兩個都要 |
| `line`、`language` | 台詞和語言(預設 `Mandarin Chinese`) |
| `first`、`last` | 改用現成圖片。`"first": "@s03"` 表示從 s03 的最後一張關鍵幀接下去;`"@s03:2.5"` 表示用 s03 拍好的影片第 2.5 秒那一格 |
| `tags` | 這一鏡改用的人物描述:`{"ren": "a swordsman with tied black hair, face and shoulders only"}`。近景看不到武器或道具時,用它拿掉那些字,否則會從畫面邊緣冒出來 |
| `free` | 這一鏡允許的變化:`["light"]` 光線和火焰可以增減,`["new"]` 可以有新東西出現。不寫就要求保持首幀的樣子 |
| `like` | 畫新首幀時的站位參考,寫法同 `first`。鎖住背景、光線、人物在畫面哪一邊 |
| `in` | 剪輯時從第幾秒開始取 |
| `take`、`seed` | 重拍時把 `take` 加 1 就會換種子 |
| `beats` | 長鏡頭:`[{"action", "end", "seconds"}, …]`,前後動作無縫接續 |

## 節奏

20 秒四鏡是廣告片的起點:3 秒全景對比 → 5 秒材質近景 → 7 秒手或人物的互動 → 5 秒主體定格。宣傳片、劇情片依內容自己排;要對音樂時,把 `cut` 設成拍長的整數倍。

## 文戲和武戲

**文戲(`mode: talk`)**
- 2–4 秒一鏡、一個表情變化。要演三個以上的情緒轉折就拆成三鏡,不要塞進同一鏡。
- 對話用正反打:每個說話的人固定一個 `place` 和一個方向,之後每次輪到他都用同一個。
- 沉默的一方也要有事做:呼吸、視線移開、手指收緊,寫在 `action`。
- 一鏡一個人說一句。插話就在前一句講完前切到下一鏡。

**武戲(`mode: fight`)**
- 用 `phases` 寫成 2–4 段:蓄力 → 出手 → 接觸 → 收勢。上一段的結尾姿勢就是下一段的開頭。
- 寫重量從哪裡來:踏地、轉腰、武器帶動身體。武器始終在同一隻手。
- 接觸的瞬間另切一鏡特寫,通常比在全景裡硬拍成功率高。
- 揮刀時刀刃容易自己發光;不要就寫明刀刃是暗的。
- 一定要先試拍,看四件事:有沒有僵住、有沒有穿過身體、武器有沒有變形或換手、前後鏡姿勢接不接得上。

```json
{"id": "s05", "cut": 4, "cast": ["ren"], "place": "gate", "frame": "full", "mode": "fight",
 "scene": "Ren stands at the left third, sword low in the right hand, weight on the back foot",
 "camera": "locked",
 "phases": [{"at": 0, "do": "Ren sinks the back knee and draws the sword behind the hip"},
            {"at": 1.4, "do": "Ren drives off the back foot and cuts upward to screen right"},
            {"at": 2.8, "do": "The cut slows, the front foot lands and the blade settles level"}],
 "ambient": "low wind through a wooden gate", "foley": "one clean sweep of a blade through air"}
```

近景要寫明武器在畫面內哪裡,或在畫面外,否則腰間的刀可能被畫到背後。

## 要不要開加速

1080P 整支片預設建議 `"accel": "sol"`:RTX 5090 實測第二次取樣省 40–48%,同格比較看不出明顯差別,長鏡頭也能用。

- `max` 省 60–67%,但線條和材質變軟,只給草稿。`hourglass` 沒有比 `sol` 快。
- 產品小字、交件用的特寫,想要最高銳利度時,該鏡維持 `off`。
- 要比較時只改 `accel` 重跑 `shoot`,再用 `film.py compare` 看。種子和第一次取樣都相同,差別只來自加速。

## 一個字就會讓畫面多出東西

- 只有燈籠時寫 `glow` 加顏色,不寫 flame、fire,否則會憑空噴火。
- 薄霧只放在首幀,動作不寫霧,也不寫 smoke,否則會長成一團團的雲。
- 淺色角色不要咬或撞深色物體,身上會長出斑塊。
- 光線會變化的鏡頭加 `"free": ["light"]`,會有新東西出現的加 `"free": ["new"]`。
- 空景寫 `completely empty, no people`;手部特寫寫明手的數量和各從哪一邊進來。

## 位置或背景跑掉時

依序試:加 `take` 換種子 → 用 `like` 指向已過關的鏡頭重畫首幀 → 直接用 `"first": "@鏡頭:秒數"` 從過關的影片接下去。截圖當首幀時,選人物清楚、沒有動態模糊的那一格。

## 寫作規則

程式會檢查前七條和景別重複,後面的靠你判斷。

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
