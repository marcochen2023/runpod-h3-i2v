# -*- coding: utf-8 -*-
"""編譯:把 film.json 變成關鍵幀提示詞、影片提示詞、任務檔和製片單。"""
import hashlib, json, os
from .model import ASPECT, CAMERA, FRAMES, MODES, PROOF_SEC, SEC_PER_FRAME, SPEED, clock, h3, sent
from .rules import SPAWN, has, moves

NOTEXT = "No text, letters, subtitles, captions, logos or watermarks anywhere in the frame."
CROWD = r"soldier|crowd|people|person|man|men|woman|women|hand|hands|rider|warrior|samurai|dancer|figure|child|children|creature|animal|horse|dog|cat|bird"


def still_prompt(F, s, k):
    """固定段落逐字相同,由程式拼接,不可能抄漏。第 2 張以後以前一張為底圖,只寫改變的地方。"""
    if k: return (f"Edit the attached picture. Keep the art style, background, framing, camera angle, faces, hair, costumes, props and colours exactly identical to it. Change only this: {sent(s['parts'][k - 1]['end'])} "
                  f"Correct anatomy, two hands per person. The picture fills the whole frame without borders. {NOTEXT}")
    who = " ".join(sent(F.cast[c]["look"]) for c in s["cast"]); where = f"LOCATION: {sent(F.place(s)['look'])} " if F.place(s) else ""; size = FRAMES.get(s.get("frame"), "")
    return (f"A single {ASPECT[F.size]} film frame. {sent(F.style)} {who} {where}SCENE: {sent(size)}{' ' if size else ''}{sent(s['scene'])} "
            + ("Keep every subject identical in design, material and colours to the attached reference pictures, in the new framing described above. " if refs(F, s) else "")
            + ("The LAST attached picture is a frame from the finished previous shot: keep the same place, light, camera side and the position of each person relative to the background. " if like(F, s) else "")
            + f"Correct anatomy, two hands per person. The picture fills the whole frame without borders. " + (f"Avoid: {F.avoid}. " if F.avoid else "") + NOTEXT)


def refs(F, s):
    """首幀的參考圖:角色有 ref 就用 ref;沒有就用該角色第一次出現的首幀。只靠文字鎖不住外觀。"""
    out = [F.p(F.place(s)["ref"])] if F.place(s).get("ref") else []
    for c in s["cast"]:
        r = F.cast[c].get("ref"); o = next(x for x in F.shots if c in x["cast"])
        q = F.p(r) if r else F.still(o, 0) if o is not s else None
        if q and q not in out: out.append(q)
    if x := like(F, s): out = [q for q in out if q != x] + [x]      # 站位參考固定放最後,提示詞才指得到
    return out


def like(F, s):
    """站位參考:畫新首幀時附上已過關片段的截圖,鎖住背景和人物的相對位置。"""
    x = s.get("like"); g = F.grab_of(x); return g[2] if g else F.still(next(o for o in F.shots if o["id"] == x[1:]), 0) if x and x[0] == "@" else F.p(x) if x else None


def motion(F, s, k):
    """動作段落。phases 用時間碼分段;長鏡頭第 2 段起,前 1.625 秒是鎖住的上一段,時間要往後移。"""
    b = s["parts"][k]
    if not b.get("phases"): return sent(b["action"])
    off = h3.OVER / h3.FPS if k else 0; end = F.frames(s)[k] / h3.FPS; T = [float(x["at"]) + off for x in b["phases"]] + [end]
    return " ".join(f"{clock(T[n])}-{clock(T[n + 1])}: {sent(x['do'])}" for n, x in enumerate(b["phases"]))


def video_prompt(F, s, k):
    b, n = s["parts"][k], len(s["parts"]); act = " ".join(moves(b)); vis = s["scene"] + " " + " ".join(F.cast[c]["look"] for c in s["cast"]); end = bool(b.get("end") or b.get("last")); t = [f"[Shot 1] {sent(F.style_video)}"]
    if k == 0: t.append("The shot starts exactly on the given first frame and " + ("ends exactly on the given last frame." if end else "keeps its art style, characters, costumes and colours for the whole shot."))
    if s["cast"]: t.append("In the picture: " + "; ".join((s.get("tags", {}).get(c) or F.cast[c]["tag"]).strip().rstrip(".") for c in s["cast"]) + ".")
    if (b.get("line") or b.get("face")) and (mn := [sent(F.cast[c]["manner"]) for c in s["cast"] if F.cast[c].get("manner")]): t.append("Manner: " + " ".join(mn))
    t += [motion(F, s, k), "One continuous take, no cuts.", sent(CAMERA.get(s["camera"], s["camera"]))]
    if b.get("face"): t.append("Facial performance, small and natural: " + sent(b["face"]))
    if MODES[s["mode"]]["extra"]: t.append(sent(MODES[s["mode"]]["extra"]))
    free = s.get("free", [])      # 這一鏡允許改變的東西:light 光線和火焰可以增減,new 可以有新東西出現
    if "new" in free: pass
    elif s["cast"] or has(CROWD, vis + " " + act): t.append("Nothing new enters the frame." + (" Every weapon keeps its shape and stays in the same hand." if has(SPAWN["武器"], vis) else ""))
    else: t.append("No person, hand or creature ever enters the frame.")
    # 只有霧氣時不提 smoke/dust,否則薄霧會長成一團團的雲
    if has(r"smoke|dust|ash(?:es)?", vis): t.append("Fog, smoke and dust stay thin flat veils with the density of the first frame.")
    elif has(SPAWN["煙霧塵"], vis): t.append("The air stays as clear as in the first frame, with the same faint even haze.")
    if "light" not in free:      # 只有燈籠時不能提到 flame/fire,否則畫面會憑空噴火
        if has(r"lantern(?!s? (?:keeper|maker|bearer|seller))", vis): t.append("Every paper lantern stays closed and keeps the same soft glow, size and colour.")
        elif has(SPAWN["火"], vis): t.append("Flames and lights keep the size they have in the first frame.")
    line = b.get("line")
    if line and F.official: t.append(f'(S1) says: <d>[{s.get("language", "Chinese").replace("Mandarin ", "")}] {line}</d>')
    elif line: t.append(f'The person speaks one line in {s.get("language", "Mandarin Chinese")} with clearly articulated lip movements, starting about half a second into the shot, then closes the mouth: "{line}"')
    elif s["cast"]: t.append("Every mouth stays closed; nobody speaks.")
    snd = f"{sent(s['ambient'])} {sent(s['foley'])} " + ("One clear speaking voice." if line and F.official else f'One voice says: "{line}"' if line else "No speech, no singing.")
    head = ""
    if F.official:      # 官方提示詞指南的首行:說明參考圖對應影片的哪個時間點
        ends = f"; Picture 2 (from Shot 1) aligns with the {F.frames(s)[k] / h3.FPS:.2f}-second mark of the target video" if end else ""
        head = f"How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the 0.00-second mark of the target video{ends}.\n\n"
    return f"{head}integrated_multimodal_description: {' '.join(t)} {NOTEXT}\n\noverall_soundscape: {snd}\n\nnon_diegetic_music: N/A"


def jobs(F, base):
    """輸出 h3.py 看得懂的任務檔。種子由片名和 id 算出,重跑相同;要換種子就在該鏡寫 take: 2、3…"""
    J = []
    for s in F.shots:
        seed = s.get("seed", int(hashlib.sha1(f"{F.title}/{s['id']}".encode()).hexdigest()[:8], 16)) + 7919 * (int(s.get("take", 1)) - 1)
        J.append({"id": s["id"], "keys": [os.path.relpath(k, base).replace("\\", "/") for k in F.keys(s)], "prompts": [video_prompt(F, s, k) for k in range(len(s["parts"]))], "frames": F.frames(s), "seed": seed, **({"accel": x} if (x := F.accel_of(s)) != "off" else {})})
    return {"defaults": {"size": F.size, "lora": F.lora}, "jobs": J}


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
    for g, (m, usd) in SPEED.items():
        a, b = sec * m, sec * m * 1.5; print(f"  {g}: 生成約 {a / 60:.0f}–{b / 60:.0f} 分,含開機約 {(a / 3600 + .1) * usd:.2f}–{(b / 3600 + .1) * usd:.2f} 美元(不含檢查和重拍)")
    if h3.SIZES[F.size][1]: a = sec / SEC_PER_FRAME[F.size] * PROOF_SEC; print(f"  試拍(proof)全部鏡頭,5090 約 {a / 60:.0f}–{a * 1.5 / 60:.0f} 分;同一台 Pod 上的正片會沿用,不用重跑")
    if fast := {j["id"]: j["accel"] for j in J["jobs"] if "accel" in j}: print("  加速(估價沒有折算):" + "、".join(f"{i} {x}" for i, x in fast.items()))
    if later := {os.path.basename(g[2]) for s in F.shots for g in F.grabs(s)} & {os.path.basename(x) for x in need}: print("  其中從影片截圖的,shoot 會在來源鏡頭拍好後自動取出:" + "、".join(sorted(later)))
    if not need: h3.load(F.p("build", "jobs.json")); print("✔ 任務檔可以拍攝")
    return J
