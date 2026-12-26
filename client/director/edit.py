# -*- coding: utf-8 -*-
"""剪輯:一鏡用一次的直剪,可加配樂。"""
import os, subprocess, sys
from .model import FPS, OUTPUT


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
