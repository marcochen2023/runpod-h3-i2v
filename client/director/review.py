# -*- coding: utf-8 -*-
"""驗收:規格檢查、抽格圖、不同次拍攝的比較。"""
import difflib, os, re, subprocess, sys
from .model import h3, probe


def strip(src, out, cols=3, rows=2, w=640):
    """平均抽格,拼成一張圖。回傳 probe 結果。"""
    p = probe(src); n = p[2]; c = cols * rows
    if n: sel = "+".join(f"eq(n\\,{round(q * (n - 1) / (c - 1))})" for q in range(c)); subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-vf", f"select='{sel}',scale={w}:-2,tile={cols}x{rows}:padding=4", "-frames:v", "1", "-q:v", "3", out], check=True)
    return p


def review(F, only=None, draft=False):
    folder, out = ("proof", "review/proof") if draft else ("clips", "review"); os.makedirs(F.p(out), exist_ok=True); bad = 0; size = h3.SIZES[F.size][0] if draft else h3.SIZES[F.size][1] or h3.SIZES[F.size][0]
    for s in F.shots:
        i = s["id"]; f = F.p(folder, i + ".mp4")
        if only and i not in only: continue
        if not os.path.exists(f): print("✘", i, "還沒拍"); bad += 1; continue
        w, h, n, a = strip(f, F.p(out, i + ".jpg")); fr = F.frames(s); want = sum(fr) - h3.OVER * (len(fr) - 1)
        err = [x for x, c in ((f"尺寸 {w}×{h}", (w, h) != tuple(size)), (f"幀數 {n},應為 {want}", n != want), ("沒有聲音", not a)) if c]; bad += bool(err)
        print("✘" if err else "✔", i, f"{out}/{i}.jpg", *err)
    print("試拍只看動作、走位、運鏡和表情;臉和材質的細節要看正片" if draft else "逐張看:手、人數、服裝、跳切、憑空出現的東西。瑕疵多半在後半段,先試著用 in 和 cut 避開;避不開才改 action 或加 take 重拍")
    if bad: sys.exit(f"{bad} 鏡有問題")


def compare(F, i):
    """同一鏡每次拍攝各一列抽格圖,並列出提示詞和種子差在哪裡;有兩次以上時,另外輸出最近兩次的同步對照影片。"""
    H = F.history(); d = F.p("clips", "old"); old = sorted((int(m[1]) for x in (os.listdir(d) if os.path.isdir(d) else []) if (m := re.fullmatch(re.escape(i) + r"_(\d+)\.mp4", x))))
    sigs = {h["old"]: h.get("sig") for h in H if h["event"] == "archive" and h["id"] == i}
    V = [(f"第 {n} 次", os.path.join(d, f"{i}_{n}.mp4"), sigs.get(n)) for n in old] + ([("現在的正片", F.p("clips", i + ".mp4"), F.takes().get(i, {}).get("final"))] if os.path.exists(F.p("clips", i + ".mp4")) else [])
    if len(V) < 2: sys.exit(f"{i} 只有 {len(V)} 個版本,沒有東西可以比")
    os.makedirs(F.p("review"), exist_ok=True); rows = [F.p("review", f"_{i}_{n}.jpg") for n in range(len(V))]
    for r, v in zip(rows, V): strip(v[1], r, 6, 1, 320)
    out = F.p("review", f"compare_{i}.jpg"); subprocess.run(["ffmpeg", "-v", "error", "-y", *[x for r in rows for x in ("-i", r)], "-filter_complex", "".join(f"[{n}:v]" for n in range(len(V))) + f"vstack=inputs={len(V)}", "-q:v", "3", out], check=True); [os.remove(r) for r in rows]
    a, b = V[-2:]; subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", a[1], "-i", b[1], "-filter_complex", "[0:v]scale=960:-2,setsar=1[a];[1:v]scale=960:-2,setsar=1[b];[a][b]hstack=shortest=1", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", F.p("review", f"compare_{i}.mp4")], check=True)
    last = None
    for name, path, sig in V:
        t = next((h for h in reversed(H) if h["event"] == "take" and h["id"] == i and h["stage"] == "final" and h["sig"] == sig), None); print(f"{name}  {os.path.relpath(path, F.dir)}" + (f"  種子 {t['seed']}  {t['size']}  {t['lora']}  加速 {t.get('accel', 'off')}  {t['time']}" if t else "  沒有拍攝紀錄"))
        if t and last:
            x, y = (re.split(r"(?<=[.])\s+", " ".join(q["prompts"])) for q in (last, t)); [print("   ", l) for l in difflib.unified_diff(x, y, lineterm="", n=0) if l[0] in "+-" and l[:3] not in ("+++", "---")]
        last = t or last
    for h in H:
        if h["event"] == "note" and h["id"] == i: print(f"  備註 {h['time']}:{h['text']}")
    print(f"由上到下就是上面的順序:review/compare_{i}.jpg;左邊「{a[0]}」、右邊「{b[0]}」:review/compare_{i}.mp4\n要換回舊的:film.py pick 企劃 {i} 次數")
