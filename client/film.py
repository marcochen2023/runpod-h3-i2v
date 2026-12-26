# -*- coding: utf-8 -*-
"""導演層:把一份 film.json 編譯成首尾幀圖提示詞和 H3 任務檔,並把關、試拍、驗收、剪輯。只用 Python 標準函式庫,截圖、驗收和剪輯另需 ffmpeg。

不花錢:
  python film.py new     資料夾 [秒數 ...]     建立空白企劃;不給秒數就用 20 秒四鏡 3 5 7 5
  python film.py check   film.json             規則檢查。✘ 必須修,⚠ 自己判斷
  python film.py build   film.json             檢查後輸出 build/:製片單.md、jobs.json,並估算時間和費用
圖片 API 計費:
  python film.py stills  film.json [id ...]    生成缺少的首尾幀;@鏡頭:秒數 的截圖也在這一步取出
要先用 h3.py up 開好 Pod:
  python film.py proof   film.json [id ...]    試拍:只跑第一次取樣,到 proof/ 看動作。接著 shoot 會沿用,不會白拍
  python film.py shoot   film.json [id ...]    拍正片。改過內容的鏡頭自動重拍,舊片移到 clips/old
不花錢:
  python film.py review  film.json [id ...] [--proof]   檢查規格,每鏡輸出 6 格檢查圖
  python film.py compare film.json id          比較同一鏡的每次拍攝,列出提示詞差異
  python film.py pick    film.json id 次數     改用舊的一次拍攝
  python film.py note    film.json id "文字"   記下這一鏡的問題,compare 時會顯示
  python film.py cut     film.json             依 cut 秒數剪成 out/<title>.mp4

圖片 API:H3_IMAGE_KEY(或 H3_IMAGE_KEY_FILE)、H3_IMAGE_BASE(預設 Google 官方網址)、H3_IMAGE_MODEL。
Pod 用 h3.py 開關:up、wait、down。格式說明見 skills/h3-director/SKILL.md。"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import h3
from director.edit import cut
from director.model import FPS, HANDLE, Film, probe, sent
from director.prompts import build, jobs, refs, still_prompt, video_prompt
from director.review import compare, review
from director.rules import check, report
from director.shoot import pick, proof, shoot
from director.stills import stills

ROLES = ["hook 全景:建立環境和冷暖對比", "detail 近距離:材質和結構", "contact 近景:手或人物的一個小動作", "hero 收尾:主體定格,四周留白"]
FR = ["wide", "close", "medium", "full"]


def new(folder, secs):
    path = os.path.join(folder, "film.json")
    if os.path.exists(path): sys.exit(f"{path} 已存在")
    secs = secs or [3, 5, 7, 5]; os.makedirs(folder, exist_ok=True)
    d = {"title": os.path.basename(os.path.abspath(folder)), "size": "1080p", "look": "photo", "seconds": sum(secs), "style": "", "style_video": "", "cast": {"main": {"look": "", "tag": "", "ref": "", "manner": ""}}, "places": {"main": {"look": "", "ref": ""}},
         "shots": [{"id": f"s{n + 1:02d}", "role": ROLES[n] if len(secs) == 4 else "", "cut": x, "cast": ["main"], "place": "main", "frame": FR[n % 4], "scene": "", "camera": "locked", "action": "", "end": "", "ambient": "", "foley": ""} for n, x in enumerate(secs)]}
    json.dump(d, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1); print(f"已建立 {path}。填寫方式見 skills/h3-director/SKILL.md")


def main():
    a = sys.argv[1:]; c = a[0] if a else ""; draft = "--proof" in a; a = [x for x in a if x != "--proof"]
    if c == "new" and len(a) > 1: return new(a[1], [float(x) for x in a[2:]])
    need = {"compare": 3, "pick": 4, "note": 4}.get(c, 2)
    if c not in ("check", "build", "stills", "proof", "shoot", "review", "compare", "pick", "note", "cut") or len(a) < need: return print(__doc__)
    F = Film(a[1]); ids = a[2:3] if need > 2 else a[2:]; only = set(ids) or None
    if only and (bad := only - {s["id"] for s in F.shots}): sys.exit(f"沒有這些鏡頭:{sorted(bad)}")
    if c == "compare": return compare(F, a[2])
    if c == "note": F.log(event="note", id=a[2], text=" ".join(a[3:])); return print("已記下")
    report(F)
    if c == "build": build(F)
    elif c == "cut": cut(F)
    elif c == "pick": pick(F, a[2], int(a[3]))
    elif c == "review": review(F, only, draft)
    elif c != "check": {"stills": stills, "proof": proof, "shoot": shoot}[c](F, only)


if __name__ == "__main__": main()
