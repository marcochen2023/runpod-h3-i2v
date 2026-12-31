# -*- coding: utf-8 -*-
"""執行:把任務交給 h3.py。負責拍攝順序(要用截圖的鏡頭排在來源之後)、只重拍改過的鏡頭、保留舊片與紀錄。"""
import hashlib, json, os, shutil, sys
from .model import h3, sha
from .prompts import build, jobs
from .stills import grab


def signature(F, j, draft=False):
    """決定要不要重拍的指紋。加速只影響正片,不列入試拍的指紋。"""
    t = [j["prompts"], j["frames"], j["seed"], F.size] + ([F.lora] if F.lora != "v1.0" else []) + ([j["accel"]] if not draft and "accel" in j else [])
    return hashlib.sha1((json.dumps(t) + "".join(sha(F.p("build", k)) for k in j["keys"])).encode()).hexdigest()


def archive(F, i, sig):
    """舊片移到 clips/old,不刪除;紀錄裡記下它當時的設定,compare 才查得到。"""
    n = 1; os.makedirs(F.p("clips", "old"), exist_ok=True)
    while os.path.exists(F.p("clips", "old", f"{i}_{n}.mp4")): n += 1
    shutil.move(F.p("clips", i + ".mp4"), F.p("clips", "old", f"{i}_{n}.mp4")); F.log(event="archive", id=i, old=n, sig=sig); return n


def waves(F, only):
    """截圖來源要先拍好,分批送出。"""
    left = [s for s in F.shots if not only or s["id"] in only]; out = []
    while left:
        ids = {s["id"] for s in left}; now = [s for s in left if not any(g[0] in ids and g[0] != s["id"] for g in F.grabs(s))]
        out.append({s["id"] for s in now}); left = [s for s in left if s not in now]
    return out


def shoot(F, only=None, draft=False):
    if draft and not h3.SIZES[F.size][1]: sys.exit(f"{F.size} 本來就只有一次取樣,不需要試拍,直接 shoot")
    stage, folder = ("proof", "proof") if draft else ("final", "clips"); os.makedirs(F.p(folder), exist_ok=True); path = F.p("build", "jobs.json"); build(F, True); W = waves(F, only)
    for n, wave in enumerate(W):
        if len(W) > 1: print(f"第 {n + 1}/{len(W)} 批:{'、'.join(sorted(wave))}")
        if miss := grab(F, wave): sys.exit("\n".join("✘ " + x for x in miss))
        gone = sorted({os.path.basename(k) for s in F.shots if s["id"] in wave for k in F.keys(s) if not os.path.isfile(k)})
        if gone: sys.exit(f"缺少關鍵幀 {gone}:先執行 stills,看過之後再重跑同一指令接續")
        J = {j["id"]: j for j in jobs(F, F.p("build"))["jobs"] if j["id"] in wave}; S = {i: signature(F, j, draft) for i, j in J.items()}; T = F.takes()
        for i, g in S.items():
            f = F.p(folder, i + ".mp4"); was = T.get(i, {}).get(stage)
            if not os.path.exists(f) or was == g: continue
            if draft: os.remove(f); print(f"{i} 內容改過,重新試拍")
            else: k = archive(F, i, was); print(f"{i} 內容改過,重拍;舊片在 clips/old/{i}_{k}.mp4")
        had = {i for i in S if os.path.exists(F.p(folder, i + ".mp4"))}
        try: h3.run(path, F.p(folder), wave, draft)
        finally:
            for i, g in S.items():
                if i in had or not os.path.exists(F.p(folder, i + ".mp4")): continue
                T.setdefault(i, {})[stage] = g; F.log(event="take", id=i, stage=stage, sig=g, gpu=h3.state().get("gpu"), size=F.size, lora=F.lora, accel="off" if draft else J[i].get("accel", "off"), seed=J[i]["seed"], frames=J[i]["frames"], prompts=J[i]["prompts"])
            F.save_takes(T)


def proof(F, only=None): shoot(F, only, True)


def pick(F, i, n):
    """改用舊的一次拍攝。現在的正片會先收進 clips/old。"""
    src = F.p("clips", "old", f"{i}_{n}.mp4")
    if not os.path.exists(src): sys.exit(f"沒有 clips/old/{i}_{n}.mp4")
    j = next(j for j in jobs(F, F.p("build"))["jobs"] if j["id"] == i); T = F.takes(); f = F.p("clips", i + ".mp4"); k = archive(F, i, T.get(i, {}).get("final")) if os.path.exists(f) else None
    shutil.copy2(src, f); os.utime(f); T.setdefault(i, {})["final"] = signature(F, j); F.save_takes(T); F.log(event="pick", id=i, old=n)
    print(f"{i} 改用第 {n} 次拍攝" + (f",原本的正片收在 clips/old/{i}_{k}.mp4" if k else "") + "。之後再改這一鏡的內容,仍會重拍")
