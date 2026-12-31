# 離線測試,不需要 Pod、不花錢:python -m unittest discover -s tests
import contextlib, copy, http.server, io, json, os, re, shutil, subprocess, sys, tempfile, threading, unittest, urllib.parse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.join(ROOT, "client"))
os.environ.update(RUNPOD_API_KEY="x", H3_POLL="0.02")
import film, h3
SAMPLE = os.path.join(ROOT, "films", "lantern", "film.json"); FF = shutil.which("ffmpeg")


class Fake(http.server.BaseHTTPRequestHandler):
    """假的 ComfyUI:每個任務立刻完成,影片內容就是任務名稱,可以分辨抓到的是哪一次。"""
    hist, saved, sent, graphs, movie, nodes = {}, set(), [], [], None, ("BlockSparseAttention", "MiniMaxH3TokenHourglass")
    def log_message(self, *a): pass
    def out(self, b, c=200):
        b = b if isinstance(b, bytes) else json.dumps(b).encode(); self.send_response(c); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        u = urllib.parse.urlparse(self.path); p = u.path
        if p.endswith("/queue"): return self.out({"queue_running": [], "queue_pending": []})
        if "/history/" in p: i = p.rsplit("/", 1)[1]; return self.out({i: self.hist[i]} if i in self.hist else {})
        if p.endswith("/models/loras"): return self.out([h3.LORAS["v1.0"][0]])
        if "/object_info/" in p: n = p.rsplit("/", 1)[1]; return self.out({n: {}} if n in self.nodes else {})
        if p.endswith("/view") and self.movie: return self.out(open(self.movie, "rb").read())
        if p.endswith("/view"): return self.out(urllib.parse.parse_qs(u.query)["filename"][0].encode() + b" " * 30000)
        self.out({}, 404)
    def do_POST(self):
        b = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path.endswith("/exec"): return self.out({"stdout": "\n".join(self.saved), "stderr": "", "timedOut": False})
        if self.path.endswith("/upload/image"): return self.out({"name": re.search(rb'filename="([^"]+)"', b)[1].decode()})
        g = json.loads(b)["prompt"]; i = f"p{len(self.hist)}"; o = {}; self.graphs.append(g)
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


    def test_new_fields(self):
        P = [{"at": 0, "do": "She draws the lantern back"}, {"at": 1.2, "do": "She swings it forward"}]
        def S(**k): return lambda d: d["shots"][1].update(k) or [d["shots"][1].pop(x) for x in [x for x, v in k.items() if v is None]]
        for name, edit, want in [
            ("phases 和 action", S(phases=P), "只能寫一個"), ("起點", S(action=None, phases=[{"at": 1, "do": "She waits"}]), "從 0 開始"), ("太晚", S(action=None, phases=P + [{"at": 5, "do": "She stops"}]), "只剪到"),
            ("景別", S(frame="huge"), "frame"), ("模式", S(mode="dance"), "mode"), ("場景", S(place="moon"), "moon"), ("截圖太晚", S(first="@s01:9"), "超過"), ("截圖順序", S(like="@s03:1"), "前面"), ("like 和 first", S(first="@s01", like="@s01:1"), "留一個"), ("lora", lambda d: d.update(lora="v9"), "lora")]:
            with self.subTest(name): self.assertTrue(any(want in x for x in film.check(self.film(edit))[0]), film.check(self.film(edit)))
        self.assertTrue(any("單調" in x for x in film.check(self.film(lambda d: [s.update(frame="close") for s in d["shots"]]))[1]))
        self.assertEqual(film.check(self.film(S(action=None, mode="fight", phases=P)))[0], [])


class Compile(Base):
    def test_places_faces_and_timecodes(self):
        def e(d): d["places"] = {"b": {"look": "An old wooden bridge over a lake", "ref": "lantern_3.jpg"}}; d["cast"]["aya"]["manner"] = "Calm and a little shy"; d["shots"][1].update(place="b", frame="close", mode="talk", face="Her brows relax", like="@s01"); d["shots"][1].pop("action"); d["shots"][1]["phases"] = [{"at": 0, "do": "She breathes in"}, {"at": 2, "do": "She looks down"}]
        F = self.film(e); s = F.shots[1]; p = film.still_prompt(F, s, 0); v = film.video_prompt(F, s, 0); r = [os.path.basename(x) for x in film.refs(F, s)]
        self.assertIn("LOCATION: An old wooden bridge", p); self.assertIn("Close-up of the face", p); self.assertIn("LAST attached picture", p); self.assertEqual((r[0], r[-1]), ("lantern_3.jpg", "s01_0.jpg"))
        for x in ("00:00.000-00:02.000: She breathes in.", f"00:02.000-{141 / 24:09.3f}"[:10], "Her brows relax.", "Calm and a little shy."): self.assertIn(x, v)
    def test_timecodes_skip_the_locked_overlap(self):
        def e(d): d["shots"][2].update(first="lantern_1.jpg", beats=[{"action": "She waits", "last": "lantern_2.jpg", "seconds": 4}, {"phases": [{"at": 0, "do": "She holds still"}, {"at": 1, "do": "She looks up"}], "last": "lantern_3.jpg", "seconds": 4}]); d["shots"][2].pop("last")
        self.assertIn("00:01.625-00:02.625: She holds still.", film.video_prompt(F := self.film(e), F.shots[2], 1))
    def test_scars_and_job_titles_are_not_fire(self):
        def v(look):
            F = self.film(lambda d: (d["cast"].update(ken={"look": look, "tag": "a man in a grey coat"}), d["shots"][0].update(cast=["ken"], scene="A man stands on a wet stone path"))); return film.video_prompt(F, F.shots[0], 0)
        self.assertNotIn("Flames and lights", v("Ken, an adult lantern keeper with faded burn scars on one hand, a grey coat"))
        t = v("Ken, an adult man in a grey coat holding a paper lantern"); self.assertIn("Every paper lantern stays closed", t); self.assertNotIn("Flames", t)      # 實拍:只有燈籠時提到 flame 會憑空噴火
        self.assertIn("Flames and lights", v("Ken, an adult man in a grey coat with a burning torch"))
    def test_tag_override(self):
        F = self.film(lambda d: d["shots"][0].update(tags={"aya": "a woman with short dark-blue hair"})); v = film.video_prompt(F, F.shots[0], 0); self.assertIn("In the picture: a woman with short dark-blue hair.", v)
        self.assertTrue(film.check(self.film(lambda d: d["shots"][0].update(tags={"bob": "x"})))[0])
    def test_official_format(self):
        F = self.film(lambda d: d.update(prompt_format="official") or d["shots"][2].update(line="回家吧")); v = film.video_prompt(F, F.shots[2], 0)
        self.assertTrue(v.startswith("How the reference pictures align")); self.assertIn("aligns with the 8.00-second mark", v); self.assertIn("<d>[Chinese] 回家吧</d>", v)
    def test_lora_profiles(self):
        for n, (f, steps, shift, samp, grp) in h3.LORAS.items():
            json.dump({"jobs": [{"id": "a", "prompt": "x", "lora": n}]}, open(p := os.path.join(self.d, "l.json"), "w")); j = h3.load(p)[0]; g = h3.Graph(); h3.sample(g, "x", j, [])
            self.assertEqual((g["lora"]["inputs"]["lora_name"], g["sig"]["inputs"]["steps"], g["sig2"]["inputs"]["step"], g["shift"]["inputs"]["shift_video"], g["samp"]["inputs"]["sampler_name"]), (f, steps, steps // 2, shift, samp))
            T = [l.split("\t") for l in open(os.path.join(ROOT, "pod", "models.tsv"), encoding="utf-8")]; self.assertTrue(any(l[0] == (grp or "core") and l[2] == f for l in T if len(l) > 5))
        json.dump({"jobs": [{"id": "a", "prompt": "x", "lora": "v1.2"}]}, open(p, "w"))
        with self.assertRaises(SystemExit): h3.load(p)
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
    def test_accel_only_touches_the_second_stage(self):
        p = os.path.join(self.d, "l.json"); N = {}
        def job(**k): json.dump({"jobs": [{"id": "a", "prompt": "x", "seed": 5, **k}]}, open(p, "w")); return h3.load(p)[0]
        for n, (tau, hg) in h3.ACCEL.items():
            j = job(accel=n); g = h3.Graph(); h3.sample(g, "x", j, []); N[n] = h3.names(j); self.assertEqual(g["gL0"]["inputs"]["model"], ["ck", 0]); self.assertEqual(g["sig"]["inputs"]["model"], ["ck", 0])
            self.assertEqual(g["gH0"]["inputs"]["model"], ["hg" if hg else "sol" if tau else "ck", 0]); self.assertEqual(("sol" in g, "hg" in g), (bool(tau), bool(hg)))
            if hg: self.assertEqual(g["hg"]["inputs"]["model"], ["sol" if tau else "ck", 0]); self.assertTrue(.97 <= g["hg"]["inputs"]["start_sigma"] < 1)
        self.assertEqual(h3.names(job()), N["off"]); self.assertEqual(len({v[0] for v in N.values()}), 1); self.assertEqual(len({v[1] for v in N.values()}), 4)      # 試拍共用,正片各自命名
        for k in (dict(accel="fast"), dict(accel="max", size="720p"), dict(accel="hourglass", prompt=None, prompts=["a", "b"], keys=["lantern_1.jpg"] * 2, frames=[124, 124])):
            with self.assertRaises(SystemExit): job(**k)
        j = job(accel="sol", prompt=None, prompts=["a", "b"], keys=["lantern_1.jpg"] * 2, frames=[124, 124]); g = h3.Graph(); h3.sample(g, "x", j, ["a.jpg"] * 2); self.assertEqual((g["pH1"]["inputs"]["model"], g["pL1"]["inputs"]["model"]), (["sol", 0], ["ck", 0]))
        for lo, hi in h3.SIZES.values(): self.assertFalse(hi and any(v % 64 for v in hi))      # Hourglass 要求 64 的倍數
    def test_accel_in_film(self):
        A = lambda e: {j["id"]: j.get("accel", "off") for j in film.jobs(self.film(e), self.d)["jobs"]}
        self.assertEqual(set(A(lambda d: d.update(accel="max")).values()), {"max"}); self.assertEqual(set(A(lambda d: None).values()), {"off"})
        self.assertEqual(A(lambda d: (d.update(accel="max"), d["shots"][1].update(mode="fight"), d["shots"][2].update(accel="off")))["s02"], "sol")      # 武戲自動降級
        self.assertEqual(A(lambda d: (d.update(accel="max"), d["shots"][1].update(mode="fight", accel="max")))["s02"], "max")
        for e in (lambda d: d.update(accel="fast"), lambda d: d["shots"][0].update(accel="fast"), lambda d: d.update(accel="sol", size="720p")): self.assertTrue(any("accel" in x for x in film.check(self.film(e))[0]))
        two = lambda d: d["shots"][3].update(accel="hourglass", beats=[{"action": "She holds still", "end": "x", "seconds": 3}, {"action": "She holds still", "seconds": 2}]); self.assertTrue(any("遮罩" in x for x in film.check(self.film(two))[0]))
    def test_workflow_files_are_wired(self):
        for f in os.listdir(os.path.join(ROOT, "workflows")):
            d = json.load(open(os.path.join(ROOT, "workflows", f), encoding="utf-8")); N = {n["id"]: n for n in d["nodes"]}; self.assertEqual(len({l[0] for l in d["links"]}), len(d["links"]))
            for i, a, x, b, y, t in d["links"]: self.assertIn(i, N[a]["outputs"][x]["links"], f); self.assertEqual(N[b]["inputs"][y]["link"], i, f)
            self.assertEqual({i["link"] for n in d["nodes"] for i in n.get("inputs", []) if i.get("link")}, {l[0] for l in d["links"]}, f); self.assertGreaterEqual(d["last_node_id"], max(N)); self.assertGreaterEqual(d["last_link_id"], max(l[0] for l in d["links"]))
    def test_h3_accepts_jobs_including_long_shot(self):
        def e(d): d["shots"][2].pop("first"); d["shots"][2].pop("last"); d["shots"][2].update(first="lantern_1.jpg", cut=8, beats=[{"action": "She raises the lantern", "last": "lantern_2.jpg", "seconds": 4}, {"action": "She holds still for a beat, then looks to screen right", "last": "lantern_3.jpg", "seconds": 4}]); d.pop("seconds")
        F = self.film(e); quiet(film.build, F); J = {j["id"]: j for j in h3.load(os.path.join(self.d, "build", "jobs.json"))}
        self.assertEqual(len(J["s03"]["keys"]), 3); self.assertGreaterEqual(sum(J["s03"]["frames"]) - 39, 8 * 24)
        for j in J.values(): h3.sample(h3.Graph(), "x", j, ["a.jpg"] * len(j["keys"]))


class Shoot(Base):
    def setUp(self):
        super().setUp(); self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake); threading.Thread(target=self.srv.serve_forever, daemon=True).start(); self.addCleanup(self.srv.server_close); self.addCleanup(self.srv.shutdown)
        u = f"http://127.0.0.1:{self.srv.server_port}"; os.environ["H3_COMFY_URL"] = u; h3.API = u; h3.STATE = os.path.join(self.d, "state.json"); json.dump({"pod_id": "fake", "created": 0}, open(h3.STATE, "w")); Fake.hist.clear(); Fake.saved.clear(); Fake.sent.clear(); Fake.graphs.clear(); Fake.movie = None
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


    def test_proof_is_reused(self):
        quiet(film.proof, self.film(), {"s02"}); self.assertTrue(os.path.exists(os.path.join(self.d, "proof", "s02.mp4"))); self.assertFalse(any(k.startswith("sH") for k in Fake.graphs[0]))
        n = len(Fake.graphs); quiet(film.shoot, self.film(), {"s02"}); g = Fake.graphs[n]; self.assertIn("low0", g); self.assertNotIn("sL0", g); self.assertIn("sH0", g); self.assertEqual(g["up0"]["inputs"]["samples"], ["low0", 0])
        quiet(film.shoot, self.film(lambda d: d["shots"][1].update(take=2)), {"s02"}); self.assertIn("sL0", Fake.graphs[-2])
    def test_accel_retakes_only_the_final(self):
        F = self.film(); quiet(film.proof, F, {"s02"}); quiet(film.shoot, F, {"s02"}); n = len(Fake.graphs); G = self.film(lambda d: d["shots"][1].update(accel="max"))
        quiet(film.proof, G, {"s02"}); self.assertEqual(len(Fake.graphs), n)      # 只改加速,試拍不重跑
        quiet(film.shoot, G, {"s02"}); g = Fake.graphs[n]; self.assertIn("low0", g); self.assertIn("hg", g); self.assertTrue(os.path.exists(os.path.join(self.d, "clips", "old", "s02_1.mp4"))); quiet(film.shoot, G, {"s02"}); self.assertEqual(len(Fake.graphs), n + 2)
    def test_missing_plugin_is_reported(self):
        Fake.nodes, keep = (), Fake.nodes; self.addCleanup(setattr, Fake, "nodes", keep)
        with self.assertRaises(SystemExit) as x: quiet(film.shoot, self.film(lambda d: d.update(accel="max")))
        self.assertIn("inline", str(x.exception)); self.assertEqual(Fake.graphs, []); quiet(film.shoot, self.film())
    def test_missing_lora_is_reported(self):
        with self.assertRaises(SystemExit) as x: quiet(film.shoot, self.film(lambda d: d.update(lora="fast4")))
        self.assertIn("lora_fast4", str(x.exception)); self.assertEqual(Fake.graphs, [])
    def test_pick_and_old_takes_format(self):
        quiet(film.shoot, self.film()); a = self.read("clips", "s02.mp4"); T = os.path.join(self.d, "build", "takes.json"); d = json.load(open(T, encoding="utf-8")); json.dump({k: v["final"] for k, v in d.items()}, open(T, "w"))
        quiet(film.shoot, self.film()); self.assertEqual(len(Fake.sent), 4)      # V2 的 takes.json 照樣認得
        F = self.film(lambda d: d["shots"][1].update(take=2)); quiet(film.shoot, F); b = self.read("clips", "s02.mp4"); quiet(film.pick, F, "s02", 1)
        self.assertEqual(self.read("clips", "s02.mp4"), a); self.assertEqual(self.read("clips", "old", "s02_2.mp4"), b); quiet(film.shoot, F); self.assertEqual(len(Fake.sent), 5)
    @unittest.skipUnless(FF, "沒有 ffmpeg")
    def test_grab_shoots_source_first_and_compare(self):
        Fake.movie = os.path.join(self.d, "m.mp4"); subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=4", "-preset", "ultrafast", "-pix_fmt", "yuv420p", Fake.movie], check=True)
        def e(d): d["shots"][3].update(first="@s03:2.5")
        F = self.film(e); self.assertEqual(film.check(F)[0], []); out = quiet(film.shoot, F); self.assertIn("第 2/2 批", out); self.assertEqual(film.probe(os.path.join(self.d, "stills", "grab_s03_2.50.jpg"))[:2], (1920, 1088))
        def e2(d): e(d); d["shots"][1].update(take=2, action="Her sleeves stir gently, the lantern stays at the same height")
        quiet(film.shoot, F := self.film(e2)); F.log(event="note", id="s02", text="燈籠上浮"); o = quiet(film.compare, F, "s02"); self.assertEqual(len(Fake.sent), 5)
        for x in ("第 1 次", "燈籠上浮", "+Her sleeves stir gently"): self.assertIn(x, o)
        self.assertTrue(all(os.path.getsize(os.path.join(self.d, "review", f"compare_s02.{x}")) > 1000 for x in ("jpg", "mp4")))


@unittest.skipUnless(FF, "沒有 ffmpeg")
class Edit(Base):
    def test_review_and_cut(self):
        F = self.film(lambda d: d.update(music={"file": "m.wav"}) or d["shots"][1].update({"in": .25})); os.makedirs(os.path.join(self.d, "clips"))
        for n, s in enumerate(F.shots): subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=1920x1088:r=24", "-f", "lavfi", "-i", f"sine={300 + 200 * n}:r=32000", "-frames:v", str(F.frames(s)[0]), "-shortest", "-preset", "ultrafast", "-pix_fmt", "yuv420p", os.path.join(self.d, "clips", s["id"] + ".mp4")], check=True)
        subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "sine=100:d=30", os.path.join(self.d, "m.wav")], check=True)
        quiet(film.review, F); self.assertEqual(len(os.listdir(os.path.join(self.d, "review"))), 4); quiet(film.cut, F); self.assertEqual(film.probe(os.path.join(self.d, "out", "lantern.mp4")), (1920, 1080, 480, True))


if __name__ == "__main__": unittest.main()
