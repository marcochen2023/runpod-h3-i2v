# 離線測試,不需要 Pod、不花錢:python -m unittest discover -s tests
import contextlib, copy, http.server, io, json, os, re, shutil, subprocess, sys, tempfile, threading, unittest, urllib.parse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.join(ROOT, "client"))
os.environ.update(RUNPOD_API_KEY="x", H3_POLL="0.02")
import film, h3
SAMPLE = os.path.join(ROOT, "films", "lantern", "film.json"); FF = shutil.which("ffmpeg")


class Fake(http.server.BaseHTTPRequestHandler):
    """假的 ComfyUI:每個任務立刻完成,影片內容就是任務名稱,可以分辨抓到的是哪一次。"""
    hist, saved, sent = {}, set(), []
    def log_message(self, *a): pass
    def out(self, b, c=200):
        b = b if isinstance(b, bytes) else json.dumps(b).encode(); self.send_response(c); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        u = urllib.parse.urlparse(self.path); p = u.path
        if p.endswith("/queue"): return self.out({"queue_running": [], "queue_pending": []})
        if "/history/" in p: i = p.rsplit("/", 1)[1]; return self.out({i: self.hist[i]} if i in self.hist else {})
        if p.endswith("/view"): return self.out(urllib.parse.parse_qs(u.query)["filename"][0].encode() + b" " * 30000)
        self.out({}, 404)
    def do_POST(self):
        b = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path.endswith("/exec"): return self.out({"stdout": "\n".join(self.saved), "stderr": "", "timedOut": False})
        if self.path.endswith("/upload/image"): return self.out({"name": re.search(rb'filename="([^"]+)"', b)[1].decode()})
        g = json.loads(b)["prompt"]; i = f"p{len(self.hist)}"; o = {}
        for v in g.values():
            if v["class_type"] == "MiniMaxSaveLatent": self.saved.add(f"{v['inputs']['filename_prefix'][3:]}_{v['inputs']['clip_index']:05d}.safetensors"); self.sent.append("sample")
            if v["class_type"] == "MiniMaxLoadLatent": o = {"sv": {"images": [{"filename": v["inputs"]["latent_path"][3:] + ".mp4", "type": "output"}]}}
        self.hist[i] = {"status": {"status_str": "success", "completed": True, "messages": []}, "outputs": o}; self.out({"prompt_id": i})


def quiet(f, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()) as o: f(*a, **k)
    return o.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.d, True); self.data = json.load(open(SAMPLE, encoding="utf-8")); ex = os.path.join(ROOT, "examples")
        for n in (1, 2, 3): shutil.copy(os.path.join(ex, f"lantern_{n}.jpg"), self.d)
        shutil.copytree(os.path.join(ROOT, "films", "lantern", "stills"), os.path.join(self.d, "stills")); self.data = json.loads(json.dumps(self.data).replace("../../examples/", ""))
    def film(self, edit=None):
        d = copy.deepcopy(self.data)
        if edit: edit(d)
        p = os.path.join(self.d, "film.json"); json.dump(d, open(p, "w", encoding="utf-8")); return film.Film(p)


class Rules(Base):
    def test_sample_passes(self): self.assertEqual(film.check(self.film()), ([], []))
    def test_errors(self):
        S = lambda **k: lambda d: d["shots"][0].update(k)
        for name, edit, want in [
            ("長動作", S(action="word " * 51), "上限 50"), ("空話", S(scene="A stunning lake"), "stunning"), ("少環境聲", S(ambient=""), "ambient"), ("少動作聲", S(foley=""), "foley"),
            ("兩種運鏡", S(camera="pan left then zoom in"), "一種運鏡"), ("沒有角色", S(cast=["bob"]), "bob"), ("太長", S(cut=13), "單段最長"), ("總長", S(cut=4), "不符"), ("沒圖", S(first="nope.jpg"), "nope.jpg"),
            ("往後接", S(first="@s03"), "前面"), ("重複", lambda d: d["shots"][1].update(id="s01"), "重複"), ("beats 少圖", S(beats=[{"action": "She waits"}, {"action": "She holds still"}]), "每段都要有")]:
            with self.subTest(name): self.assertTrue(any(want in x for x in film.check(self.film(edit))[0]), film.check(self.film(edit)))
    def test_warnings(self):
        S = lambda **k: lambda d: d["shots"][0].update(k)
        for name, edit, want in [
            ("憑空長火", S(action="She walks past the flames"), "憑空"), ("否定人物", S(action="She waits, no other person stands behind"), "否定句"), ("方向", S(action="She turns to the left"), "screen left"),
            ("重抄外觀", S(action="Aya stands small at the right third of the frame"), "重抄"), ("台詞太長", S(line="這是一句三秒鐘之內絕對不可能講得完的很長很長的台詞"), "講不完"), ("比例", S(first="tall.jpg"), "變形")]:
            if name == "比例":
                if not FF: continue
                subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "color=red:s=300x600", "-frames:v", "1", os.path.join(self.d, "tall.jpg")], check=True)
            with self.subTest(name): E, W = film.check(self.film(edit)); self.assertEqual(E, []); self.assertTrue(any(want in x for x in W), W)


class Compile(Base):
    def test_anchor_is_verbatim(self):
        F = self.film(); look = film.sent(F.cast["aya"]["look"])
        for s in F.shots: self.assertIn(film.sent(F.style) + " " + look, film.still_prompt(F, s, 0))
    def test_negative_words_stay_out_of_video(self):
        F = self.film()
        for s in F.shots: self.assertNotIn("Avoid", film.video_prompt(F, s, 0)); self.assertIn("Avoid: ", film.still_prompt(F, s, 0))
    def test_chain_and_refs(self):
        F = self.film(); s = {x["id"]: x for x in F.shots}
        self.assertEqual(F.still(s["s04"], 0), F.still(s["s03"], 1)); self.assertTrue(film.refs(F, s["s01"])[0].endswith("lantern_1.jpg"))
    def test_frames_cover_cut(self):
        for size in h3.SIZES:
            for sec in (2, 3, 5, 7, 11):
                n = self.film(lambda d: (d.update(size=size), d["shots"][0].update(cut=sec))); f = n.frames(n.shots[0])[0]; self.assertEqual((f - 5) % 17, 0); self.assertGreaterEqual(f, sec * 24 + film.HANDLE); self.assertLessEqual(f, 294)
    def test_h3_accepts_jobs_including_long_shot(self):
        def e(d): d["shots"][2].pop("first"); d["shots"][2].pop("last"); d["shots"][2].update(first="lantern_1.jpg", cut=8, beats=[{"action": "She raises the lantern", "last": "lantern_2.jpg", "seconds": 4}, {"action": "She holds still for a beat, then looks to screen right", "last": "lantern_3.jpg", "seconds": 4}]); d.pop("seconds")
        F = self.film(e); quiet(film.build, F); J = {j["id"]: j for j in h3.load(os.path.join(self.d, "build", "jobs.json"))}
        self.assertEqual(len(J["s03"]["keys"]), 3); self.assertGreaterEqual(sum(J["s03"]["frames"]) - 39, 8 * 24)
        for j in J.values(): h3.sample(h3.Graph(), "x", j, ["a.jpg"] * len(j["keys"]))


class Shoot(Base):
    def setUp(self):
        super().setUp(); self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake); threading.Thread(target=self.srv.serve_forever, daemon=True).start(); self.addCleanup(self.srv.server_close); self.addCleanup(self.srv.shutdown)
        u = f"http://127.0.0.1:{self.srv.server_port}"; os.environ["H3_COMFY_URL"] = u; h3.API = u; h3.STATE = os.path.join(self.d, "state.json"); json.dump({"pod_id": "fake", "created": 0}, open(h3.STATE, "w")); Fake.hist.clear(); Fake.saved.clear(); Fake.sent.clear()
    def read(self, *p): return open(os.path.join(self.d, *p), "rb").read(40).split()[0]
    def test_h3_retake_never_returns_old_clip(self):
        """V2.0 的錯誤:刪掉 mp4、改提示詞重跑,會接回舊任務而下載到舊影片。"""
        p = os.path.join(self.d, "j.json"); o = os.path.join(self.d, "o")
        def go(t): json.dump({"jobs": [{"id": "a", "first": "lantern_1.jpg", "prompt": t}]}, open(p, "w")); quiet(h3.run, p, o); return self.read("o", "a.mp4")
        a = go("one"); os.remove(os.path.join(o, "a.mp4")); self.assertEqual(go("one"), a); self.assertEqual(Fake.sent, ["sample"])
        os.remove(os.path.join(o, "a.mp4")); self.assertNotEqual(go("two"), a); self.assertEqual(len(Fake.sent), 2)
    def test_only_changed_shot_is_retaken(self):
        quiet(film.shoot, self.film()); first = {s: self.read("clips", s + ".mp4") for s in ("s01", "s02", "s03", "s04")}; self.assertEqual(len(Fake.sent), 4)
        quiet(film.shoot, self.film()); self.assertEqual(len(Fake.sent), 4)
        quiet(film.shoot, self.film(lambda d: d["shots"][1].update(take=2))); self.assertEqual(len(Fake.sent), 5)
        self.assertNotEqual(self.read("clips", "s02.mp4"), first["s02"]); self.assertEqual(self.read("clips", "old", "s02_1.mp4"), first["s02"]); self.assertEqual(self.read("clips", "s01.mp4"), first["s01"])


@unittest.skipUnless(FF, "沒有 ffmpeg")
class Edit(Base):
    def test_review_and_cut(self):
        F = self.film(lambda d: d.update(music={"file": "m.wav"}) or d["shots"][1].update({"in": .25})); os.makedirs(os.path.join(self.d, "clips"))
        for n, s in enumerate(F.shots): subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=1920x1088:r=24", "-f", "lavfi", "-i", f"sine={300 + 200 * n}:r=32000", "-frames:v", str(F.frames(s)[0]), "-shortest", "-preset", "ultrafast", "-pix_fmt", "yuv420p", os.path.join(self.d, "clips", s["id"] + ".mp4")], check=True)
        subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "sine=100:d=30", os.path.join(self.d, "m.wav")], check=True)
        quiet(film.review, F); self.assertEqual(len(os.listdir(os.path.join(self.d, "review"))), 4); quiet(film.cut, F); self.assertEqual(film.probe(os.path.join(self.d, "out", "lantern.mp4")), (1920, 1080, 480, True))


if __name__ == "__main__": unittest.main()
