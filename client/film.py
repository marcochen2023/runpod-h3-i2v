# -*- coding: utf-8 -*-
"""導演層:把一份 film.json 編譯成首尾幀圖提示詞和 H3 任務檔,並把關、驗收、剪輯。只用 Python 標準函式庫,驗收和剪輯另需 ffmpeg。

  python film.py new   資料夾 [秒數 ...]     建立空白企劃;不給秒數就用 20 秒四鏡 3 5 7 5
  python film.py check film.json             規則檢查(不花錢)。✘ 必須修,⚠ 自己判斷
  python film.py build film.json             檢查後輸出 build/:製片單.md、jobs.json,並估算時間和費用(不花錢)
  python film.py stills film.json [id ...]   用 Gemini 格式的圖片 API 生成缺少的首尾幀(圖片 API 會計費)
  python film.py shoot film.json [id ...]    送到已開好的 Pod 拍攝並下載。改過內容的鏡頭會自動重拍,舊片移到 clips/old
  python film.py review film.json [id ...]   檢查規格,每鏡輸出 6 格檢查圖到 review/
  python film.py cut   film.json             依 cut 秒數剪成 out/<title>.mp4

圖片 API:H3_IMAGE_KEY(或 H3_IMAGE_KEY_FILE)、H3_IMAGE_BASE(預設 Google 官方網址)、H3_IMAGE_MODEL。
Pod 用 h3.py 開關:up、wait、down。格式說明見 skills/h3-director/SKILL.md。"""
import base64, hashlib, json, os, re, shutil, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import h3

FPS, HANDLE, MAX_WORDS, ANCHOR = h3.FPS, 12, 50, (15, 60)      # HANDLE:每鏡多拍 12 幀,供剪輯避開尾段瑕疵
ASPECT = {"720p": "16:9", "1080p": "16:9", "720p-v": "9:16", "1080p-v": "9:16", "1080p-21x9": "21:9"}
OUTPUT = {"720p": (1280, 720), "1080p": (1920, 1080), "720p-v": (720, 1280), "1080p-v": (1080, 1920), "1080p-21x9": (1920, 816)}
SEC_PER_FRAME = {"720p": .62, "720p-v": .62, "1080p": 1.55, "1080p-v": 1.3, "1080p-21x9": .8}      # RTX 5090 較快主機的實測;較慢的主機約 1.5 倍
SPEED = {"5090": (1.0, 1.39), "a40": (3.05, .59), "a6000": (3.0, .69)}                               # 相對耗時、2026-12-26 每小時美元
# 一鏡只能選一種運鏡,由欄位保證,不靠寫作者自律
CAMERA = {
    "locked": "The camera is locked off: framing, distance and composition stay identical from the first frame to the last",
    "push_in": "The camera pushes in slowly and steadily", "pull_back": "The camera pulls back slowly and steadily",
    "pan_left": "The camera pans slowly to screen left", "pan_right": "The camera pans slowly to screen right",
    "tilt_up": "The camera tilts up slowly", "tilt_down": "The camera tilts down slowly",
    "track_back": "The camera glides backwards at the walking pace of the subject", "track_side": "The camera glides sideways at the pace of the subject",
    "handheld": "The camera drifts very slightly, as if handheld"}
HOLLOW = "epic|futuristic|stunning|masterpiece|breathtaking|awesome|gorgeous|cinematic magic|ultra[- ]realistic|8k|4k|best quality|award[- ]winning"
# 圖片裡常見的廉價感。只寫進「圖片」提示詞;H3 沒有負面提示詞,寫進影片提示詞反而會長出來
AVOID = {"photo": "plastic airbrushed skin, wax-figure faces, glossy CGI reflections, oversaturated HDR, purple-blue neon glow, lens flares, floating holograms, stock-photo smiles",
         "anime": "plastic 3D-render shading, airbrushed gradients, oversaturated bloom, purple-blue neon glow, lens flares, floating particles that hide the subject"}
NOTEXT = "No text, letters, subtitles, captions, logos or watermarks anywhere in the frame."
# 會自己冒出來或越長越大的東西:只有畫面裡真的有,才可以在動作或聲音裡提到
SPAWN = {"火": r"fire|flame|torch|burn\w*|candle|brazier|ember", "煙霧塵": r"smoke|fog|mist|dust|steam", "武器": r"sword|blade|katana|spear|gun|knife|dagger|bow and arrow"}
CROWD = r"soldier|crowd|people|person|man|men|woman|women|hand|hands|rider|warrior|samurai|dancer|figure|child|children|creature|animal|horse|dog|cat|bird"


def words(t): return re.findall(r"[A-Za-z0-9][\w'’-]*", t or "")
def has(rx, t): return re.search(rf"\b(?:{rx})s?\b", t or "", re.I)
def sent(t): t = (t or "").strip().rstrip("."); return t[:1].upper() + t[1:] + "." if t else ""
def sha(path): return hashlib.sha1(open(path, "rb").read()).hexdigest()


# ---------- 讀取 ----------
class Film:
    def __init__(self, path):
        self.path = os.path.abspath(path); self.dir = os.path.dirname(self.path)
        with open(self.path, encoding="utf-8-sig") as f: d = json.load(f)
        self.title, self.size, self.look = str(d.get("title", "")), d.get("size", "1080p"), d.get("look", "photo")
        self.style, self.style_video = d.get("style", ""), d.get("style_video") or d.get("style", "")
        self.avoid = d.get("avoid", AVOID.get(self.look, "")); self.cast, self.shots, self.music, self.target = d.get("cast", {}), d.get("shots", []), d.get("music"), d.get("seconds")
        for s in self.shots:
            s["id"] = str(s.get("id", "?")); s.setdefault("cast", []); s.setdefault("camera", "locked")
            s["parts"] = s.get("beats") or [{k: s.get(k) for k in ("action", "end", "last", "line")}]

    def p(self, *a): return os.path.join(self.dir, *a)

    def still(self, s, k):
        """第 k 張關鍵幀的路徑;沒有這一張時回傳 None。first/last 可指定現成圖片,first 寫 @id 表示接續該鏡的最後一張。"""
        if k == 0:
            f = s.get("first")
            if f and f[0] == "@":
                o = next((x for x in self.shots if x["id"] == f[1:]), None); return self.keys(o)[-1] if o and o is not s else None
            return self.p(f) if f else self.p("stills", s["id"] + "_0.jpg")
        b = s["parts"][k - 1]
        return self.p(b["last"]) if b.get("last") else self.p("stills", f"{s['id']}_{k}.jpg") if b.get("end") else None

    def keys(self, s): return [x for x in (self.still(s, k) for k in range(len(s["parts"]) + 1)) if x]

    def frames(self, s):
        """拍攝長度由剪輯長度倒推:剪輯長度 + 預留。長鏡頭每段用自己的 seconds,第 2 段起再加重疊的 39 幀。"""
        g = lambda n: 17 * max(3, -(-(n - 5) // 17)) + 5
        if s.get("beats"): return [g(round(float(b.get("seconds", 4)) * FPS) + (h3.OVER if i else 0) + (HANDLE if i == len(s["parts"]) - 1 else 0)) for i, b in enumerate(s["parts"])]
        return [g(max(round(float(s.get("cut", 4)) * FPS) + HANDLE, 107 if s["parts"][0].get("line") else 0))]


# ---------- 規則檢查 ----------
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
    for where, t in [("style", F.style), ("style_video", F.style_video)] + [(f"角色 {c}", f"{v.get('look', '')} {v.get('tag', '')}") for c, v in F.cast.items()]:
        if m := has(HOLLOW, t): E.append(f"{where}: 刪掉空泛的形容詞「{m[0]}」,改寫看得見的材質、光線或構圖")
    if not F.shots: E.append("沒有任何鏡頭")
    if F.target and abs(sum(float(s.get("cut", 4)) for s in F.shots) - F.target) > .05: E.append(f"各鏡 cut 合計 {sum(float(s.get('cut', 4)) for s in F.shots):g} 秒,和 seconds {F.target:g} 不符")
    for s in F.shots:
        i, P = s["id"], s["parts"]; scene = s.get("scene", ""); looks = " ".join(F.cast[c].get("look", "") for c in s["cast"] if c in F.cast); vis = f"{scene} {looks} " + " ".join(b.get("end") or "" for b in P)
        if i in seen or not re.fullmatch(r"[A-Za-z0-9_-]+", i): E.append(f"{i}: id 重複或含特殊字元")
        if bad := [c for c in s["cast"] if c not in F.cast]: E.append(f"{i}: cast 裡沒有定義 {bad}")
        if not scene: E.append(f"{i}: 缺少 scene(第一格畫面)")
        f = s.get("first") or ""
        if f.startswith("@") and f[1:] not in seen: E.append(f"{i}: first 的 {f} 必須指向排在前面的鏡頭")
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
            at = i if len(P) == 1 else f"{i} 第 {k + 1} 段"; act = b.get("action") or ""; n = len(words(act)) + (len(words(cam)) if cam not in CAMERA else 0)
            if not act: E.append(f"{at}: 缺少 action"); continue
            if n > MAX_WORDS: E.append(f"{at}: 動作和運鏡共 {n} 字,上限 {MAX_WORDS};只寫會動的部分")
            for w, t in (("action", act), ("scene", scene), ("end", b.get("end"))):
                if m := has(HOLLOW, t): E.append(f"{at}: {w} 有空泛的形容詞「{m[0]}」")
            st = f"{scene} {looks}".lower(); aw = [x.lower() for x in words(act)]; sw = " ".join(x.lower() for x in words(st))
            if dup := next((" ".join(aw[q:q + 5]) for q in range(len(aw) - 4) if " ".join(aw[q:q + 5]) in sw), None): W.append(f"{at}: action 重抄了首幀已有的描述「{dup}」")
            if len(re.findall(r"\bthen\b", act, re.I)) > 1: W.append(f"{at}: 動作超過兩個步驟,容易多畫出手;拆成 beats 或另一鏡")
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
    return E, W


def report(F):
    E, W = check(F); [print("⚠", x) for x in W]; [print("✘", x) for x in E]
    if E: sys.exit(f"{len(E)} 個錯誤要先修正")
    print(f"✔ {F.title}: {len(F.shots)} 鏡,通過" + (f",另有 {len(W)} 個提醒" if W else ""))


# ---------- 編譯提示詞 ----------
def still_prompt(F, s, k):
    """固定段落逐字相同,由程式拼接,不可能抄漏。第 2 張以後以前一張為底圖,只寫改變的地方。"""
    if k: return (f"Edit the attached picture. Keep the art style, background, framing, camera angle, faces, hair, costumes, props and colours exactly identical to it. Change only this: {sent(s['parts'][k - 1]['end'])} "
                  f"Correct anatomy, two hands per person. The picture fills the whole frame without borders. {NOTEXT}")
    who = " ".join(sent(F.cast[c]["look"]) for c in s["cast"])
    return (f"A single {ASPECT[F.size]} film frame. {sent(F.style)} {who} SCENE: {sent(s['scene'])} "
            + ("Keep every subject identical in design, material and colours to the attached reference pictures, in the new framing described above. " if refs(F, s) else "")
            + f"Correct anatomy, two hands per person. The picture fills the whole frame without borders. " + (f"Avoid: {F.avoid}. " if F.avoid else "") + NOTEXT)


def refs(F, s):
    """首幀的參考圖:角色有 ref 就用 ref;沒有就用該角色第一次出現的首幀。只靠文字鎖不住外觀。"""
    out = []
    for c in s["cast"]:
        r = F.cast[c].get("ref"); o = next(x for x in F.shots if c in x["cast"])
        q = F.p(r) if r else F.still(o, 0) if o is not s else None
        if q and q not in out: out.append(q)
    return out


def video_prompt(F, s, k):
    b, n = s["parts"][k], len(s["parts"]); act = b["action"]; vis = s["scene"] + " " + " ".join(F.cast[c]["look"] for c in s["cast"]); end = bool(b.get("end") or b.get("last")); t = [f"[Shot 1] {sent(F.style_video)}"]
    if k == 0: t.append("The shot starts exactly on the given first frame and " + ("ends exactly on the given last frame." if end else "keeps its art style, characters, costumes and colours for the whole shot."))
    if s["cast"]: t.append("In the picture: " + "; ".join(F.cast[c]["tag"].strip().rstrip(".") for c in s["cast"]) + ".")
    t += [sent(act), "One continuous take, no cuts.", sent(CAMERA.get(s["camera"], s["camera"]))]
    if s["cast"] or has(CROWD, vis + " " + act): t.append("Nothing new enters the frame." + (" Every weapon keeps its shape and stays in the same hand." if has(SPAWN["武器"], vis) else ""))
    else: t.append("No person, hand or creature ever enters the frame.")
    if has(SPAWN["煙霧塵"], vis): t.append("Fog, smoke and dust stay thin flat veils with the density of the first frame.")
    if has(SPAWN["火"] + "|lantern", vis): t.append("Flames and lights keep the size they have in the first frame.")
    line = b.get("line")
    if line: t.append(f'The person speaks one line in {s.get("language", "Mandarin Chinese")} with clearly articulated lip movements, starting about half a second into the shot, then closes the mouth: "{line}"')
    elif s["cast"]: t.append("Every mouth stays closed; nobody speaks.")
    snd = f"{sent(s['ambient'])} {sent(s['foley'])} " + (f'One voice says: "{line}"' if line else "No speech, no singing.")
    return f"integrated_multimodal_description: {' '.join(t)} {NOTEXT}\n\noverall_soundscape: {snd}\n\nnon_diegetic_music: N/A"


def takes(F): return json.load(open(F.p("build", "takes.json"), encoding="utf-8")) if os.path.exists(F.p("build", "takes.json")) else {}


def jobs(F, base):
    """輸出 h3.py 看得懂的任務檔。種子由片名和 id 算出,重跑相同;要換種子就在該鏡寫 take: 2、3…"""
    J = []
    for s in F.shots:
        seed = s.get("seed", int(hashlib.sha1(f"{F.title}/{s['id']}".encode()).hexdigest()[:8], 16)) + 7919 * (int(s.get("take", 1)) - 1)
        J.append({"id": s["id"], "keys": [os.path.relpath(k, base).replace("\\", "/") for k in F.keys(s)], "prompts": [video_prompt(F, s, k) for k in range(len(s["parts"]))], "frames": F.frames(s), "seed": seed})
    return {"defaults": {"size": F.size}, "jobs": J}


def sheet(F, J):
    """可以直接複製的製片單:沒有圖片 API 或想用別的工具時,照著貼就能做。"""
    o = [f"# {F.title} 製片單", "", f"{len(F.shots)} 鏡,成片 {sum(float(s.get('cut', 4)) for s in F.shots):g} 秒,{F.size}。此檔由 `film.py build` 產生,要改請改 film.json。"]
    for s, j in zip(F.shots, J["jobs"]):
        o += ["", f"## {s['id']} {s.get('role', '')}".rstrip(), "", f"剪輯 {float(s.get('cut', 4)):g} 秒|拍攝 {'+'.join(map(str, j['frames']))} 幀|運鏡 {s['camera']}|種子 {j['seed']}"]
        for k in range(len(s["parts"]) + 1):
            p = F.still(s, k)
            if not p: continue
            made = not (s.get("first") if k == 0 else s["parts"][k - 1].get("last")); o += ["", f"**關鍵幀 {k}** `{os.path.relpath(p, F.dir)}`".replace("\\", "/") + ("" if made else "(使用現成圖片)")]
            if made:
                r = refs(F, s) if k == 0 else [F.still(s, k - 1)]
                if r: o += ["", "附上參考圖:" + "、".join(f"`{os.path.relpath(x, F.dir)}`".replace("\\", "/") for x in r)]
                o += ["", "```", still_prompt(F, s, k), "```"]
        for k, t in enumerate(j["prompts"]): o += ["", f"**影片提示詞{'' if len(j['prompts']) == 1 else f' 第 {k + 1} 段'}**", "", "```", t, "```"]
    return "\n".join(o) + "\n"


def build(F, quiet=False):
    os.makedirs(F.p("build"), exist_ok=True); J = jobs(F, F.p("build"))
    json.dump(J, open(F.p("build", "jobs.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(F.p("build", "製片單.md"), "w", encoding="utf-8", newline="\n").write(sheet(F, J)); need = sorted({k for s in F.shots for k in F.keys(s) if not os.path.isfile(k)})
    if quiet: return J
    sec = sum(sum(j["frames"]) for j in J["jobs"]) * SEC_PER_FRAME[F.size]; print(f"已輸出 build/製片單.md、build/jobs.json;還缺 {len(need)} 張關鍵幀" + (":" + "、".join(os.path.basename(x) for x in need) if need else ""))
    for g, (m, usd) in SPEED.items(): a, b = sec * m, sec * m * 1.5; print(f"  {g}: 生成約 {a / 60:.0f}–{b / 60:.0f} 分,含開機約 {(a / 3600 + .1) * usd:.2f}–{(b / 3600 + .1) * usd:.2f} 美元(不含檢查和重拍)")
    if not need: h3.load(F.p("build", "jobs.json")); print("✔ 任務檔可以拍攝")
    return J


# ---------- 關鍵幀 ----------
def picture(prompt, attach, aspect):
    k = os.environ.get("H3_IMAGE_KEY") or (open(os.environ["H3_IMAGE_KEY_FILE"], encoding="utf-8").read() if os.environ.get("H3_IMAGE_KEY_FILE") else "")
    if not k: sys.exit("請設定 H3_IMAGE_KEY 或 H3_IMAGE_KEY_FILE;不用圖片 API 時,照 build/製片單.md 自己生成後放進 stills/")
    base = os.environ.get("H3_IMAGE_BASE", "https://generativelanguage.googleapis.com").rstrip("/"); model = os.environ.get("H3_IMAGE_MODEL", "gemini-3.1-flash-image-preview")
    parts = [{"inlineData": {"mimeType": "image/png" if a.lower().endswith("png") else "image/jpeg", "data": base64.b64encode(open(a, "rb").read()).decode()}} for a in attach] + [{"text": prompt}]; err = ""
    for _ in range(3):
        c, r = h3.http("POST", f"{base}/v1beta/models/{model}:generateContent", {"contents": [{"parts": parts}], "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": aspect, "imageSize": "2K"}}}, {"x-goog-api-key": k.strip()}, 300)
        if c == 200:
            for p in (x for y in r.get("candidates", []) for x in (y.get("content") or {}).get("parts", [])):
                if d := p.get("inlineData") or p.get("inline_data"): return base64.b64decode(d["data"])
        err = f"{c} {str(r)[:300]}"
        if c in (400, 401, 403): break
    raise RuntimeError(err)


def stills(F, only=None):
    """依序生成缺少的關鍵幀,裁成影片的精確比例。已存在的不重畫;要重畫就先刪掉該檔。"""
    w, h = h3.SIZES[F.size][1] or h3.SIZES[F.size][0]; os.makedirs(F.p("stills"), exist_ok=True); bad = []
    for s in F.shots:
        if only and s["id"] not in only: continue
        for k in range(len(s["parts"]) + 1):
            out = F.still(s, k)
            if not out or os.path.isfile(out) or (s.get("first") if k == 0 else s["parts"][k - 1].get("last")): continue
            at = refs(F, s) if k == 0 else [F.still(s, k - 1) or F.keys(s)[-1]]; name = os.path.basename(out)
            if miss := [x for x in at if not os.path.isfile(x)]: bad.append(name); print("✘", name, "先要有", [os.path.basename(x) for x in miss]); continue
            try: raw = picture(still_prompt(F, s, k), at, ASPECT[F.size])
            except RuntimeError as x: bad.append(name); print("✘", name, x); continue
            r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", "-", "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h}", "-frames:v", "1", "-q:v", "2", out], input=raw, capture_output=True)
            if r.returncode: bad.append(name); print("✘", name, r.stderr.decode("utf-8", "replace")[-200:]); continue
            print("✔", name, flush=True)
    if bad: sys.exit(f"還有 {len(bad)} 張沒完成,重跑同一指令會接續")
    print("關鍵幀都齊了。拍攝前逐張看過:手的數量、人數、朝向、服裝、道具;關鍵幀畫錯,影片一定跟著錯")


# ---------- 拍攝、驗收、剪輯 ----------
def signature(F, j): return hashlib.sha1((json.dumps([j["prompts"], j["frames"], j["seed"], F.size]) + "".join(sha(F.p("build", k)) for k in j["keys"])).encode()).hexdigest()


def shoot(F, only=None):
    J = build(F, True); path = F.p("build", "jobs.json"); h3.load(path, only); T = takes(F); S = {j["id"]: signature(F, j) for j in J["jobs"] if not only or j["id"] in only}; os.makedirs(F.p("clips", "old"), exist_ok=True)
    for i, g in S.items():
        f = F.p("clips", i + ".mp4")
        if os.path.exists(f) and T.get(i) != g:
            n = 1
            while os.path.exists(F.p("clips", "old", f"{i}_{n}.mp4")): n += 1
            shutil.move(f, F.p("clips", "old", f"{i}_{n}.mp4")); print(f"{i} 內容改過,重拍;舊片在 clips/old/{i}_{n}.mp4")
    try: h3.run(path, F.p("clips"), only)
    finally:
        T.update({i: g for i, g in S.items() if os.path.exists(F.p("clips", i + ".mp4"))}); json.dump(T, open(F.p("build", "takes.json"), "w", encoding="utf-8"), indent=1)


def probe_size(path):
    try: r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip().split(",")
    except FileNotFoundError: return None
    return (int(r[0]), int(r[1])) if len(r) >= 2 and r[0].isdigit() else None


def probe(path):
    r = json.loads(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries", "stream=codec_type,width,height,nb_read_frames", "-of", "json", path], capture_output=True, text=True).stdout or "{}").get("streams", [])
    v = next((x for x in r if x["codec_type"] == "video"), {}); return v.get("width"), v.get("height"), int(v.get("nb_read_frames", 0)), any(x["codec_type"] == "audio" for x in r)


def review(F, only=None):
    os.makedirs(F.p("review"), exist_ok=True); bad = 0; size = h3.SIZES[F.size][1] or h3.SIZES[F.size][0]
    for s in F.shots:
        i = s["id"]; f = F.p("clips", i + ".mp4")
        if only and i not in only: continue
        if not os.path.exists(f): print("✘", i, "還沒拍"); bad += 1; continue
        w, h, n, a = probe(f); fr = F.frames(s); want = sum(fr) - h3.OVER * (len(fr) - 1)
        err = [x for x, c in ((f"尺寸 {w}×{h}", (w, h) != tuple(size)), (f"幀數 {n},應為 {want}", n != want), ("沒有聲音", not a)) if c]; bad += bool(err)
        if n: sel = "+".join(f"eq(n\\,{round(q * (n - 1) / 5)})" for q in range(6)); subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", f, "-vf", f"select='{sel}',scale=640:-2,tile=3x2:padding=4", "-frames:v", "1", "-q:v", "3", F.p("review", i + ".jpg")], check=True)
        print("✘" if err else "✔", i, f"review/{i}.jpg", *err)
    print("逐張看:手、人數、服裝、跳切、憑空出現的東西。瑕疵多半在後半段,先試著用 in 和 cut 避開;避不開才改 action 或加 take 重拍")
    if bad: sys.exit(f"{bad} 鏡有問題")


def cut(F):
    W, H = OUTPUT[F.size]; L = [F.p("clips", s["id"] + ".mp4") for s in F.shots]
    if miss := [os.path.basename(x) for x in L if not os.path.exists(x)]: sys.exit(f"還缺 {miss}")
    f, total = [], 0
    for n, s in enumerate(F.shots):
        a = round(float(s.get("in", 0)) * FPS); k = round(float(s.get("cut", 4)) * FPS); total += k
        f.append(f"[{n}:v]trim=start_frame={a}:end_frame={a + k},setpts=PTS-STARTPTS,scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},setsar=1,fps={FPS}[v{n}];"
                 f"[{n}:a]atrim={a / FPS:.5f}:{(a + k) / FPS:.5f},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,apad=whole_dur={k / FPS:.5f}[a{n}]")
    f.append("".join(f"[v{n}][a{n}]" for n in range(len(L))) + f"concat=n={len(L)}:v=1:a=1[v][a0x]"); m = F.music; inp = [x for p in L for x in ("-i", p)]
    if m:
        inp += ["-i", F.p(m["file"])]; f.append(f"[a0x]volume={m.get('clips_volume', .5)}[fx];[{len(L)}:a]atrim={m.get('start', 0)}:{m.get('start', 0) + total / FPS:.5f},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,volume={m.get('volume', .9)}[mu];[fx][mu]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.95[a]")
    else: f.append("[a0x]anull[a]")
    os.makedirs(F.p("out"), exist_ok=True); o = F.p("out", F.title + ".mp4")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", *inp, "-filter_complex", ";".join(f), "-map", "[v]", "-map", "[a]", "-frames:v", str(total), "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", o], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode: sys.exit("剪輯失敗:" + r.stderr[-600:])
    print(f"已輸出 {os.path.relpath(o, F.dir)}:{len(L)} 鏡,{total / FPS:.2f} 秒,{W}×{H}")


ROLES = ["hook 全景:建立環境和冷暖對比", "detail 近距離:材質和結構", "contact 近景:手或人物的一個小動作", "hero 收尾:主體定格,四周留白"]


def new(folder, secs):
    path = os.path.join(folder, "film.json")
    if os.path.exists(path): sys.exit(f"{path} 已存在")
    secs = secs or [3, 5, 7, 5]; os.makedirs(folder, exist_ok=True)
    d = {"title": os.path.basename(os.path.abspath(folder)), "size": "1080p", "look": "photo", "seconds": sum(secs), "style": "", "style_video": "", "cast": {"main": {"look": "", "tag": "", "ref": ""}},
         "shots": [{"id": f"s{n + 1:02d}", "role": ROLES[n] if len(secs) == 4 else "", "cut": x, "cast": ["main"], "scene": "", "camera": "locked", "action": "", "end": "", "ambient": "", "foley": ""} for n, x in enumerate(secs)]}
    json.dump(d, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1); print(f"已建立 {path}。填寫方式見 skills/h3-director/SKILL.md")


def main():
    a = sys.argv[1:]; c = a[0] if a else ""
    if c == "new" and len(a) > 1: return new(a[1], [float(x) for x in a[2:]])
    if c not in ("check", "build", "stills", "shoot", "review", "cut") or len(a) < 2: return print(__doc__)
    F = Film(a[1]); only = set(a[2:]) or None
    if only and (bad := only - {s["id"] for s in F.shots}): sys.exit(f"沒有這些鏡頭:{sorted(bad)}")
    report(F)
    if c == "build": build(F)
    elif c == "cut": cut(F)
    elif c != "check": globals()[c](F, only)


if __name__ == "__main__": main()
