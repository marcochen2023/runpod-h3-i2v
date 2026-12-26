# -*- coding: utf-8 -*-
"""關鍵幀:用 Gemini 格式的圖片 API 生成,或從拍好的影片截圖。"""
import base64, os, subprocess, sys
from .model import ASPECT, h3
from .prompts import refs, still_prompt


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


def grab(F, only=None):
    """把 @鏡頭:秒數 指到的那一格,從拍好的影片截成圖。正片優先,沒有正片就用試拍。來源影片比截圖新就重截。"""
    miss = []
    for s in F.shots:
        if only and s["id"] not in only: continue
        for i, t, out in F.grabs(s):
            src = next((x for x in (F.p("clips", i + ".mp4"), F.p("proof", i + ".mp4")) if os.path.exists(x)), None)
            if not src:
                if not os.path.exists(out): miss.append(f"{s['id']} 要用 {i} 的截圖,先拍 {i}")
                continue
            if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(src): continue
            os.makedirs(F.p("stills"), exist_ok=True); w, h = h3.SIZES[F.size][1] or h3.SIZES[F.size][0]
            r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-vf", f"select=gte(n\\,{round(t * h3.FPS)}),scale={w}:{h}:flags=lanczos", "-frames:v", "1", "-q:v", "2", out], capture_output=True, text=True, encoding="utf-8", errors="replace")
            if r.returncode or not os.path.exists(out): miss.append(f"{i} 第 {t:g} 秒截圖失敗:{r.stderr[-200:]}")
            else: print("✔", os.path.basename(out), f"取自 {os.path.relpath(src, F.dir)}")
    return miss


def stills(F, only=None):
    """依序生成缺少的關鍵幀,裁成影片的精確比例。已存在的不重畫;要重畫就先刪掉該檔。"""
    w, h = h3.SIZES[F.size][1] or h3.SIZES[F.size][0]; os.makedirs(F.p("stills"), exist_ok=True); bad = grab(F, only); [print("✘", x) for x in bad]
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
