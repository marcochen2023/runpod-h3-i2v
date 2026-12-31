# -*- coding: utf-8 -*-
"""企劃檔 film.json 的資料模型:欄位、關鍵幀路徑、拍攝長度、拍攝紀錄。"""
import hashlib, json, os, re, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import h3

FPS, HANDLE, ANCHOR = h3.FPS, 12, (15, 60)      # HANDLE:每鏡多拍 12 幀,供剪輯避開尾段瑕疵
ASPECT = {"720p": "16:9", "1080p": "16:9", "720p-v": "9:16", "1080p-v": "9:16", "1080p-21x9": "21:9"}
OUTPUT = {"720p": (1280, 720), "1080p": (1920, 1080), "720p-v": (720, 1280), "1080p-v": (1080, 1920), "1080p-21x9": (1920, 816)}
SEC_PER_FRAME = {"720p": .62, "720p-v": .62, "1080p": 1.55, "1080p-v": 1.3, "1080p-21x9": .8}      # RTX 5090 較快主機的實測;較慢的主機約 1.5 倍
SPEED = {"5090": (1.0, 1.39), "a40": (3.05, .59), "a6000": (3.0, .69)}                               # 相對耗時、2026-12-26 每小時美元
PROOF_SEC = .44      # 試拍每幀秒數,2026-12-27 在 RTX 5090 實測(1184×672)
# 一鏡只能選一種運鏡,由欄位保證,不靠寫作者自律
CAMERA = {
    "locked": "The camera is locked off: framing, distance and composition stay identical from the first frame to the last",
    "push_in": "The camera pushes in slowly and steadily", "pull_back": "The camera pulls back slowly and steadily",
    "pan_left": "The camera pans slowly to screen left", "pan_right": "The camera pans slowly to screen right",
    "tilt_up": "The camera tilts up slowly", "tilt_down": "The camera tilts down slowly",
    "track_back": "The camera glides backwards at the walking pace of the subject", "track_side": "The camera glides sideways at the pace of the subject",
    "handheld": "The camera drifts very slightly, as if handheld"}
# 圖片裡常見的廉價感,只用在關鍵幀
AVOID = {"photo": "plastic airbrushed skin, wax-figure faces, glossy CGI reflections, oversaturated HDR, purple-blue neon glow, lens flares, floating holograms, stock-photo smiles",
         "anime": "plastic 3D-render shading, airbrushed gradients, oversaturated bloom, purple-blue neon glow, lens flares, floating particles that hide the subject"}
# 景別。寫進關鍵幀提示詞,也用來檢查是不是一直重複同一種
FRAMES = {"extreme_wide": "Extreme wide shot", "wide": "Wide shot", "full": "Full shot, head to feet", "medium": "Medium shot from the waist up", "close": "Close-up of the face and shoulders",
          "extreme_close": "Extreme close-up", "over_shoulder": "Over-the-shoulder shot"}
# 鏡頭類型:max_words 是動作字數上限,extra 是固定加進影片提示詞的一句
MODES = {"": {"max_words": 50, "extra": ""},
         "talk": {"max_words": 50, "extra": "The performance is carried by the eyes, brows and mouth; the body stays relaxed and keeps its position in the frame"},
         "fight": {"max_words": 90, "extra": "Every movement grows out of the previous one with real weight and momentum; bodies and weapons stay solid and never pass through each other"}}


def sent(t): t = (t or "").strip().rstrip("."); return t[:1].upper() + t[1:] + "." if t else ""
def words(t): return re.findall(r"[A-Za-z0-9][\w'’-]*", t or "")
def sha(path): return hashlib.sha1(open(path, "rb").read()).hexdigest()
def clock(t): return f"{int(t) // 60:02d}:{t % 60:06.3f}"


class Film:
    def __init__(self, path):
        self.path = os.path.abspath(path); self.dir = os.path.dirname(self.path)
        with open(self.path, encoding="utf-8-sig") as f: d = json.load(f)
        self.title, self.size, self.look = str(d.get("title", "")), d.get("size", "1080p"), d.get("look", "photo")
        self.style, self.style_video = d.get("style", ""), d.get("style_video") or d.get("style", "")
        self.avoid = d.get("avoid", AVOID.get(self.look, "")); self.cast, self.places, self.shots = d.get("cast", {}), d.get("places", {}), d.get("shots", [])
        self.music, self.target, self.lora = d.get("music"), d.get("seconds"), d.get("lora", "v1.0"); self.accel = d.get("accel", "off"); self.official = d.get("prompt_format") == "official"
        for s in self.shots:
            s["id"] = str(s.get("id", "?")); s.setdefault("cast", []); s.setdefault("camera", "locked"); s.setdefault("mode", "")
            s["parts"] = s.get("beats") or [{k: s.get(k) for k in ("action", "phases", "face", "end", "last", "line")}]

    def p(self, *a): return os.path.join(self.dir, *a)

    def still(self, s, k):
        """第 k 張關鍵幀的路徑;沒有這一張時回傳 None。first/last 可指定現成圖片;first 寫 @id 接續該鏡最後一張,寫 @id:秒數 則從該鏡拍好的影片截圖。"""
        if k == 0:
            f = s.get("first")
            if g := self.grab_of(f): return g[2]
            if f and f[0] == "@":
                o = next((x for x in self.shots if x["id"] == f[1:]), None); return self.keys(o)[-1] if o and o is not s else None
            return self.p(f) if f else self.p("stills", s["id"] + "_0.jpg")
        b = s["parts"][k - 1]
        return self.p(b["last"]) if b.get("last") else self.p("stills", f"{s['id']}_{k}.jpg") if b.get("end") else None

    def grab_of(self, f):
        """@s01:2.5 → (鏡頭 id, 秒數, 截圖路徑);不是這種寫法回傳 None。"""
        g = re.fullmatch(r"@([A-Za-z0-9_-]+):(\d+(?:\.\d+)?)", f or ""); return (g[1], float(g[2]), self.p("stills", f"grab_{g[1]}_{float(g[2]):.2f}.jpg")) if g else None

    def grabs(self, s): return [g for k in ("first", "like") if (g := self.grab_of(s.get(k))) and not (k == "like" and os.path.isfile(self.still(s, 0)))]      # 首幀已畫好就不再需要站位參考

    def place(self, s): return self.places.get(s.get("place") or "", {})

    def keys(self, s): return [x for x in (self.still(s, k) for k in range(len(s["parts"]) + 1)) if x]

    def accel_of(self, s):
        """這一鏡實際用的加速。整片設定碰到不適合的鏡頭會自動降級;鏡頭自己寫的 accel 照用。"""
        if s.get("accel"): return s["accel"]
        weak = len(s["parts"]) > 1 or s["mode"] == "fight"      # 長鏡頭:Hourglass 不支援遮罩;武戲:快動作是它的弱點
        return {"hourglass": "off", "max": "sol"}.get(self.accel, self.accel) if weak else self.accel

    def frames(self, s):
        """拍攝長度由剪輯長度倒推:剪輯長度 + 預留。長鏡頭每段用自己的 seconds,第 2 段起再加重疊的 39 幀。"""
        g = lambda n: 17 * max(3, -(-(n - 5) // 17)) + 5
        if s.get("beats"): return [g(round(float(b.get("seconds", 4)) * FPS) + (h3.OVER if i else 0) + (HANDLE if i == len(s["parts"]) - 1 else 0)) for i, b in enumerate(s["parts"])]
        return [g(max(round(float(s.get("cut", 4)) * FPS) + HANDLE, 107 if s["parts"][0].get("line") else 0))]

    # ---- 拍攝紀錄:build/takes.json 記每鏡目前的狀態,build/history.jsonl 逐次累加,不會被覆蓋 ----
    def takes(self):
        f = self.p("build", "takes.json"); d = json.load(open(f, encoding="utf-8")) if os.path.exists(f) else {}
        return {k: v if isinstance(v, dict) else {"final": v} for k, v in d.items()}      # V2 的格式只有一個字串

    def save_takes(self, T):
        os.makedirs(self.p("build"), exist_ok=True); f = self.p("build", "takes.json")
        with open(f + ".part", "w", encoding="utf-8") as o: json.dump(T, o, ensure_ascii=False, indent=1)
        os.replace(f + ".part", f)

    def log(self, **k):
        os.makedirs(self.p("build"), exist_ok=True)
        with open(self.p("build", "history.jsonl"), "a", encoding="utf-8") as o: o.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M"), **k}, ensure_ascii=False) + "\n")

    def history(self):
        f = self.p("build", "history.jsonl"); return [json.loads(x) for x in open(f, encoding="utf-8") if x.strip()] if os.path.exists(f) else []


def ffmpeg(*a, **k): return subprocess.run(["ffmpeg", "-v", "error", "-y", *a], capture_output=True, **k)


def probe_size(path):
    try: r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip().split(",")
    except FileNotFoundError: return None
    return (int(r[0]), int(r[1])) if len(r) >= 2 and r[0].isdigit() else None


def probe(path):
    r = json.loads(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries", "stream=codec_type,width,height,nb_read_frames", "-of", "json", path], capture_output=True, text=True).stdout or "{}").get("streams", [])
    v = next((x for x in r if x["codec_type"] == "video"), {}); return v.get("width"), v.get("height"), int(v.get("nb_read_frames", 0)), any(x["codec_type"] == "audio" for x in r)
