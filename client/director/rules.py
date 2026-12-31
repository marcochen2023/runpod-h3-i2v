# -*- coding: utf-8 -*-
"""規則檢查:開機花錢之前先擋掉寫錯的企劃。"""
import os, re, sys
from .model import ANCHOR, ASPECT, CAMERA, FPS, FRAMES, HANDLE, MODES, h3, probe_size, words

HOLLOW = "epic|futuristic|stunning|masterpiece|breathtaking|awesome|gorgeous|cinematic magic|ultra[- ]realistic|8k|4k|best quality|award[- ]winning"
# 會自己冒出來或越長越大的東西:只有畫面裡真的有,才可以在動作或聲音裡提到
SPAWN = {"火": r"fire|flame|torch|burning|candle|brazier|ember", "煙霧塵": r"smoke|fog|mist|dust|steam", "武器": r"sword|blade|katana|spear|gun|knife|dagger|bow and arrow"}
CROWD = r"soldier|crowd|people|person|man|men|woman|women|hand|hands|rider|warrior|samurai|dancer|figure|child|children|creature|animal|horse|dog|cat|bird"


def has(rx, t): return re.search(rf"\b(?:{rx})s?\b", t or "", re.I)


def moves(b): return [b["action"]] if b.get("action") else [x.get("do") or "" for x in b.get("phases") or []]


def check(F):
    """回傳 (錯誤, 警告)。錯誤是一定會出問題或違反格式;警告是拍片經驗,允許例外。"""
    E, W, seen = [], [], set()
    if not re.fullmatch(r"[\w\- ]+", F.title): E.append("title 只能用文字、數字、空白、- 和 _")
    if F.size not in ASPECT: E.append(f"size 只能是 {list(ASPECT)}"); return E, W
    if not F.style: E.append("缺少 style(畫風、光線、鏡頭的固定描述)")
    for c, v in F.cast.items():
        n = len(words(v.get("look")))
        if not v.get("look") or not v.get("tag"): E.append(f"角色 {c}: look(完整外觀)和 tag(一句話辨識)都要有")
        elif not ANCHOR[0] <= n <= ANCHOR[1]: W.append(f"角色 {c}: look 有 {n} 字,建議 {ANCHOR[0]}–{ANCHOR[1]} 字;太短鎖不住外觀,太長會互相干擾")
        if v.get("ref") and not os.path.isfile(F.p(v["ref"])): E.append(f"角色 {c}: 找不到參考圖 {v['ref']}")
    for c, v in F.places.items():
        if not v.get("look"): E.append(f"場景 {c}: 缺少 look(固定的場景描述)")
        if v.get("ref") and not os.path.isfile(F.p(v["ref"])): E.append(f"場景 {c}: 找不到參考圖 {v['ref']}")
    if F.lora not in h3.LORAS: E.append(f"lora 只能是 {list(h3.LORAS)}")
    if F.accel not in h3.ACCEL: E.append(f"accel 只能是 {list(h3.ACCEL)}"); return E, W
    if not h3.SIZES[F.size][1] and (F.accel != "off" or any(s.get("accel", "off") != "off" for s in F.shots)): E.append(f"accel 只作用在 1080P 的第二次取樣,{F.size} 用不到")
    for where, t in [("style", F.style), ("style_video", F.style_video)] + [(f"角色 {c}", f"{v.get('look', '')} {v.get('tag', '')}") for c, v in F.cast.items()] + [(f"場景 {c}", v.get("look")) for c, v in F.places.items()]:
        if m := has(HOLLOW, t): E.append(f"{where}: 刪掉空泛的形容詞「{m[0]}」,改寫看得見的材質、光線或構圖")
    if not F.shots: E.append("沒有任何鏡頭")
    if F.target and abs(sum(float(s.get("cut", 4)) for s in F.shots) - F.target) > .05: E.append(f"各鏡 cut 合計 {sum(float(s.get('cut', 4)) for s in F.shots):g} 秒,和 seconds {F.target:g} 不符")
    for s in F.shots:
        i, P = s["id"], s["parts"]; scene = s.get("scene", ""); looks = " ".join([F.cast[c].get("look", "") for c in s["cast"] if c in F.cast] + [F.place(s).get("look", "")]); vis = f"{scene} {looks} " + " ".join(b.get("end") or "" for b in P)
        if i in seen or not re.fullmatch(r"[A-Za-z0-9_-]+", i): E.append(f"{i}: id 重複或含特殊字元")
        if bad := [c for c in s["cast"] if c not in F.cast]: E.append(f"{i}: cast 裡沒有定義 {bad}")
        if not scene: E.append(f"{i}: 缺少 scene(第一格畫面)")
        if bad := set(s.get("tags", {})) - set(s["cast"]): E.append(f"{i}: tags 裡的 {sorted(bad)} 不在這一鏡的 cast")
        if s.get("place") and s["place"] not in F.places: E.append(f"{i}: places 裡沒有定義 {s['place']}")
        if s.get("frame") and s["frame"] not in FRAMES: E.append(f"{i}: frame 只能是 {list(FRAMES)}")
        if bad := set(s.get("free", [])) - {"light", "new"}: E.append(f"{i}: free 只能是 light(光線可以變化)或 new(可以有新東西出現),不認得 {sorted(bad)}")
        if s["mode"] not in MODES: E.append(f"{i}: mode 只能是 {[m for m in MODES if m]}"); continue
        if s.get("accel", "off") not in h3.ACCEL: E.append(f"{i}: accel 只能是 {list(h3.ACCEL)}")
        elif h3.ACCEL[s.get("accel", "off")][1] and len(P) > 1: E.append(f"{i}: 長鏡頭不能用 {s['accel']},接續段的遮罩 Hourglass 不支援;改用 sol 或 off")
        elif h3.ACCEL[s.get("accel", "off")][1] and s["mode"] == "fight": W.append(f"{i}: 武戲用 {s['accel']},快動作是 Hourglass 的弱點,記得和 off 比較")
        f = s.get("first") or ""
        for k in ("first", "like"):
            x = s.get(k) or ""
            if not x.startswith("@"): continue
            g = F.grab_of(x); o = g[0] if g else x[1:]
            if o not in seen: E.append(f"{i}: {k} 的 {x} 必須指向排在前面的鏡頭")
            elif g:
                n = F.frames(next(q for q in F.shots if q["id"] == o)); n = (sum(n) - h3.OVER * (len(n) - 1)) / FPS
                if g[1] >= n - .05: E.append(f"{i}: {k} 的 {x} 超過 {o} 的拍攝長度 {n:.1f} 秒")
        if s.get("like") and s.get("first"): E.append(f"{i}: like 是畫新首幀時的站位參考,已有 first 就用不到,兩個留一個")
        if s.get("like") and not s["like"].startswith("@") and not os.path.isfile(F.p(s["like"])): E.append(f"{i}: 找不到圖片 {s['like']}")
        if s["mode"] == "talk" and not any(b.get("face") or b.get("line") for b in P): W.append(f"{i}: mode 是 talk,但沒有寫 face(表情變化)或 line(台詞)")
        seen.add(i)
        cam = s["camera"]
        if cam not in CAMERA and len(words(cam)) > 12: E.append(f"{i}: camera 用 {list(CAMERA)} 其中一個,或 12 字以內的單一運鏡")
        if cam not in CAMERA and has("then|and then|while", cam): E.append(f"{i}: camera 只能有一種運鏡")
        for x in ("ambient", "foley"):
            if not s.get(x): E.append(f"{i}: 缺少 {x}({'持續的環境聲' if x == 'ambient' else '和動作同步的聲音'})")
        if any(not (b.get("end") or b.get("last")) for b in P[:-1]): E.append(f"{i}: beats 除了最後一段,每段都要有 end 或 last")
        if s.get("beats") and "cut" not in s: E.append(f"{i}: 用 beats 時要寫 cut")
        cut, fr = float(s.get("cut", 4)), F.frames(s); total = sum(fr) - h3.OVER * (len(fr) - 1); start = float(s.get("in", 0))
        if any(n > 294 for n in fr): E.append(f"{i}: 單段最長約 11.7 秒,請縮短或改用 beats 拆段")
        if (start + cut) * FPS > total + .5: E.append(f"{i}: 剪輯需要 {start + cut:g} 秒,但只會拍 {total / FPS:.1f} 秒")
        for k, b in enumerate(P):
            at = i if len(P) == 1 else f"{i} 第 {k + 1} 段"; ph = b.get("phases") or []; act = " ".join(moves(b)); top = MODES[s["mode"]]["max_words"]; n = len(words(act)) + (len(words(cam)) if cam not in CAMERA else 0)
            if b.get("action") and ph: E.append(f"{at}: action 和 phases 只能寫一個"); continue
            if not act.strip(): E.append(f"{at}: 缺少 action"); continue
            if n > top: E.append(f"{at}: 動作和運鏡共 {n} 字,上限 {top};只寫會動的部分")
            if len(words(b.get("face"))) > 30: E.append(f"{at}: face 上限 30 字,只寫一個表情變化")
            if ph:
                T = [float(x.get("at", -1)) for x in ph]; end = float(b.get("seconds", 4)) if s.get("beats") else start + cut
                if T[0] != 0 or any(y - x < .8 for x, y in zip(T, T[1:])): E.append(f"{at}: phases 的 at 要從 0 開始,每段至少 0.8 秒")
                elif T[-1] + .8 > end + .01: E.append(f"{at}: 最後一段 phases 從 {T[-1]:g} 秒開始,但只剪到 {end:g} 秒")
                if any(not (x.get("do") or "").strip() for x in ph): E.append(f"{at}: phases 每段都要有 do")
                if len(ph) > (3 if s["mode"] == "talk" else 4): W.append(f"{at}: phases 有 {len(ph)} 段,太密容易漏做;表情戲最多 3 段、動作戲最多 4 段,再多就拆成另一鏡")
            for w, t in (("action", act), ("scene", scene), ("end", b.get("end"))):
                if m := has(HOLLOW, t): E.append(f"{at}: {w} 有空泛的形容詞「{m[0]}」")
            st = f"{scene} {looks}".lower(); aw = [x.lower() for x in words(act)]; sw = " ".join(x.lower() for x in words(st))
            if dup := next((" ".join(aw[q:q + 5]) for q in range(len(aw) - 4) if " ".join(aw[q:q + 5]) in sw), None): W.append(f"{at}: action 重抄了首幀已有的描述「{dup}」")
            if not ph and len(re.findall(r"\bthen\b", act, re.I)) > 1: W.append(f"{at}: 動作超過兩個步驟,容易多畫出手;改用 phases 分段,或拆成另一鏡")
            for name, rx in SPAWN.items():
                if (m := has(rx, f"{act} {s.get('foley', '')} {s.get('ambient', '')}")) and not has(rx, vis): W.append(f"{at}: 提到「{m[0]}」但畫面描述裡沒有{name},影片可能憑空長出來")
            if m := re.search(r"\b(no|without|not|never)\b[^.,;]{0,30}\b(person|people|man|woman|figure|crowd|back|face)", act, re.I): W.append(f"{at}: 否定句「{m[0]}」可能反而畫出那個東西,改成正面描述")
            if m := re.search(r"(?<!screen )(?<!screen-)\b(?:to|toward|towards) (?:the |her |his |their |its )?(left|right)\b", act, re.I): W.append(f"{at}: 方向「{m[0]}」有歧義,改成 screen {m[1]}")
            d = {w for w in ("left", "right") if re.search(rf"screen[ -]{w}", b.get("end") or "", re.I)}
            if d and not all(re.search(rf"screen[ -]{w}", act, re.I) for w in d): W.append(f"{at}: 尾幀朝 screen {'/'.join(d)},action 也要寫同一個方向")
            if k and not re.search(r"\b(hold|holds|still|beat|pause|keeps|remains)", act, re.I): W.append(f"{at}: 接續段開頭有 1.6 秒是鎖住的,先寫維持上一段的姿勢一拍,再寫新動作")
            if b.get("line"):
                need = len(re.findall(r"[\u3040-\u9fff]", b["line"])) / 4.5 + len(words(b["line"])) / 2.5 + 1.1; have = (fr[k] - (h3.OVER if k else 0)) / FPS
                if len(P) == 1 and cut < need or have < need: W.append(f"{at}: 台詞估計要 {need:.1f} 秒,目前長度可能講不完")
        for k, path in enumerate(F.keys(s)):
            if os.path.isfile(path) and (z := probe_size(path)):
                w, h = h3.SIZES[F.size][1] or h3.SIZES[F.size][0]
                if abs(z[0] / z[1] / (w / h) - 1) > .03: W.append(f"{i}: {os.path.basename(path)} 是 {z[0]}×{z[1]},比例和影片 {w}×{h} 不同,首幀會被拉伸變形")
            elif not os.path.isfile(path) and (s.get("first") if k == 0 else s["parts"][k - 1].get("last")) and not f.startswith("@"): E.append(f"{i}: 找不到圖片 {os.path.relpath(path, F.dir)}")
    run = 1
    for a, b in zip(F.shots, F.shots[1:]):
        run = run + 1 if a.get("frame") and a.get("frame") == b.get("frame") else 1
        if run == 3: W.append(f"{b['id']}: 連續 3 鏡都是 {b['frame']},畫面會單調,換一種景別")
    return E, W


def report(F):
    E, W = check(F); [print("⚠", x) for x in W]; [print("✘", x) for x in E]
    if E: sys.exit(f"{len(E)} 個錯誤要先修正")
    print(f"✔ {F.title}: {len(F.shots)} 鏡,通過" + (f",另有 {len(W)} 個提醒" if W else ""))
