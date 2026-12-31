# -*- coding: utf-8 -*-
"""Runpod + ComfyUI + MiniMax H3 首尾幀(圖生影)用戶端 V3。單一檔案,只用 Python 標準函式庫(3.9+)。

  python h3.py avail                        查各顯示卡價格與庫存(不花錢)
  python h3.py check jobs.json              檢查任務檔(不花錢)
  python h3.py show  jobs.json id           印出送給 ComfyUI 的工作流(不花錢)
  python h3.py up [小時] [選項]             開機並自動安裝,預設 4 小時後自動停機。開始計費
        --gpu 5090|a6000|a40|6000ada|…      預設 5090;可用逗號列出多個,依序嘗試
        --mode stock|image|inline           stock=官方映像檔+GitHub 腳本(預設,最快);image=自製映像檔;inline=官方映像檔+本機腳本
        --cloud SECURE|COMMUNITY|ANY        預設 SECURE
        --dc CA-MTL-1,EUR-IS-1              限定機房
        --extra lora_v11,lora_fast4,vae_int8 加選模型(見 pod/models.tsv 第一欄)
  python h3.py wait                         等安裝完成,並顯示目前階段
  python h3.py run jobs.json 輸出資料夾 [id ...]   批次生成並下載,可中斷重跑
  python h3.py proof jobs.json 輸出資料夾 [id ...] 試拍:1080P 只跑第一次取樣,看動作用。同一台 Pod 上接著 run 會沿用試拍結果
  python h3.py status | log [行數] [setup|comfy] | sh "指令" | url | extend 小時
  python h3.py down                         終止 Pod(停止計費,資料全刪)
  python h3.py list                         列出帳戶裡所有 Pod
  python h3.py template [stock|image]       在你的 Runpod 帳戶建立私人範本,之後網頁上一鍵開機

金鑰:RUNPOD_API_KEY,或 RUNPOD_KEY_FILE 指向只含金鑰的文字檔。H3_STATE 可指定狀態檔(同時開多台時每台一個)。"""
import base64, hashlib, io, json, os, sys, tarfile, time, urllib.error, urllib.parse, urllib.request, uuid
from datetime import datetime, timedelta, timezone

if hasattr(sys.stdout, "reconfigure"): sys.stdout.reconfigure(encoding="utf-8")
REPO = os.environ.get("H3_REPO", "marcochen2023/runpod-h3-i2v")
IMAGE = os.environ.get("H3_IMAGE", f"ghcr.io/{REPO.lower()}:latest")
STOCK_IMAGE = "runpod/pytorch:3.1.0-cu1281-torch280-ubuntu2404"
API = os.environ.get("RUNPOD_API_BASE", "https://api.runpod.io/v2")
STATE = os.environ.get("H3_STATE", os.path.join(os.getcwd(), "pod_state.json"))
UA = "Mozilla/5.0 (h3-client)"      # Runpod 代理會擋 Python-urllib 預設 UA(403)
DISK_GB, FPS, OVER, DATA = 90, 24, 39, "/workspace/h3"
GPUS = {"5090": "NVIDIA GeForce RTX 5090", "a6000": "NVIDIA RTX A6000", "a40": "NVIDIA A40", "6000ada": "NVIDIA RTX 6000 Ada Generation",
        "l40s": "NVIDIA L40S", "pro5000": "NVIDIA RTX PRO 5000 Blackwell", "pro6000": "NVIDIA RTX PRO 6000 Blackwell Server Edition"}
M = {"unet": ("diffusion_models", "minimax_h3_fl2va_pruned_int8_convrot.safetensors"),
     "clip": ("text_encoders", "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"),
     "vae": ("vae", "minimax_h3_video_vae_fp16.safetensors"), "avae": ("vae", "minimax_h3_audio_vae_fp32.safetensors"),
     "lora": ("loras", "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"),
     "up": ("latent_upscale_models", "minimax_h3_latent_upscaler_3d_v1_bf16.safetensors")}
# 加速 LoRA:(檔名, 步數, 影像 shift, 取樣器, 加選組別)。shift 要和該 LoRA 訓練時相同
LORAS = {"v1.0": (M["lora"][1], 8, 12, "res_multistep", ""),
         "v1.1": ("minimax_h3_fl2v_turbo_8step_v1.1_768p_comfyui_bf16.safetensors", 8, 6, "res_multistep", "lora_v11"),
         "fast4": ("minimax_h3_fl2v_turbo_4step_v1.2_768p_comfyui_bf16.safetensors", 4, 6, "euler", "lora_fast4")}
# 第二次取樣的加速:(Sol 稀疏注意力 tau, Hourglass 設定)。只套在放大後的取樣,試拍和構圖不受影響
HG = dict(start_sigma=1.0, end_sigma=0.0, keep_norm=False, detail_percent=0, native_every=0, size_bias=0, light_blocks=0, preserve_audio=0)
HQ = {**HG, "first_blocks": 6, "last_blocks": 14, "face_percent": 9, "adaptive_percent": 16, "hierarchical": True, "temporal_protection": .2, "temporal_consistency": .3}      # 外掛作者的畫質預設
HF = {**HG, "first_blocks": 4, "last_blocks": 16, "face_percent": 20, "adaptive_percent": 0, "hierarchical": False, "temporal_protection": 0, "temporal_consistency": 0}      # 參考影片的設定
ACCEL = {"off": (None, None), "sol": (1.3, None), "hourglass": (None, HQ), "max": (1.3, HF)}
if os.environ.get("H3_VAE") == "int8": M["vae"] = ("vae", "minimax_h3_video_vae_int8_convrot.safetensors")      # 要用 --extra vae_int8 開機
# 尺寸:(第一次取樣, 放大後第二次取樣);第二項是 None 表示不放大。寬高都必須是 32 的倍數
SIZES = {"720p": ((1280, 736), None), "720p-v": ((736, 1280), None), "1080p": ((1184, 672), (1920, 1088)), "1080p-v": ((672, 1184), (1088, 1920)),
         "1080p-21x9": ((1184, 512), (1920, 832))}


# ---------- HTTP ----------
def http(method, url, body=None, headers=None, timeout=60, raw=False, data=None):
    """回傳 (狀態碼, 內容)。連線失敗時狀態碼為 0。"""
    h = {"User-Agent": UA, **(headers or {})}
    if data is None and body is not None: data = json.dumps(body).encode(); h.setdefault("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, method=method, headers=h), timeout=timeout) as r:
            b = r.read(); return r.status, (b if raw else (json.loads(b) if b else None))
    except urllib.error.HTTPError as e: return e.code, e.read().decode("utf-8", "replace")[:3000]
    except Exception as e: return 0, f"{type(e).__name__}: {e}"


def key():
    k = os.environ.get("RUNPOD_API_KEY")
    if not k and os.environ.get("RUNPOD_KEY_FILE"): k = open(os.environ["RUNPOD_KEY_FILE"], encoding="utf-8").read()
    if not k: sys.exit("請設定 RUNPOD_API_KEY 或 RUNPOD_KEY_FILE")
    return k.strip()


def rp(method, path, body=None, timeout=60): return http(method, API + path, body, {"Authorization": "Bearer " + key()}, timeout)


# ---------- Pod ----------
def state(): return json.load(open(STATE, encoding="utf-8")) if os.path.exists(STATE) else {}


def pod_id():
    p = state().get("pod_id")
    if not p: sys.exit("目前沒有 Pod,請先執行 up")
    return p


def site(): return (os.environ.get("H3_COMFY_URL") or f"https://{pod_id()}-8188.proxy.runpod.net").rstrip("/")
def comfy(): return site() + "/api"
def stop_at(hours): return (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def container(mode):
    """三種安裝來源的映像檔與啟動指令。"""
    if mode == "image": return {"image": IMAGE}
    if mode == "stock":
        return {"image": STOCK_IMAGE, "cmd": ["bash", "-c", f"curl -fsSL --retry 5 https://raw.githubusercontent.com/{REPO}/main/pod/bootstrap.sh | bash"]}
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for d in ("pod", "workflows"):
            for f in sorted(os.listdir(os.path.join(root, d))): t.add(os.path.join(root, d, f), f"{d}/{f}")
    return {"image": STOCK_IMAGE, "entrypoint": ["bash", "-c"],
            "cmd": [f"mkdir -p /opt/h3 && echo {base64.b64encode(buf.getvalue()).decode()} | base64 -d | tar xz -C /opt/h3 && exec bash /opt/h3/pod/start.sh"]}


def avail():
    c, r = rp("GET", "/catalog/gpus?include=AVAILABILITY&product=POD")
    if c != 200: sys.exit(f"查詢失敗:{c} {r}")
    G = {g["id"]: g for g in r["gpus"]}; print("代號｜顯示卡｜顯存｜SECURE 每小時｜COMMUNITY 每小時｜庫存｜機房")
    for k, i in GPUS.items():
        g = G.get(i)
        if g: print(k, i.replace("NVIDIA ", ""), f"{g['memory']}GB", g["price"].get("secure"), g["price"].get("community"), g.get("availability"),
                    " ".join(d["id"] for d in g.get("dataCenters", []) if d.get("availability") != "NONE") or "-", sep="｜")


def up(hours=4.0, gpu="5090", mode="stock", cloud="SECURE", dc="", extra=""):
    if state().get("pod_id"): sys.exit(f"已有 Pod {state()['pod_id']},先 status 或 down")
    tsv = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pod", "models.tsv")
    if extra and os.path.exists(tsv) and (bad := set(extra.split(",")) - {l.split("\t")[0] for l in open(tsv, encoding="utf-8")}): sys.exit(f"models.tsv 沒有這些加選組別:{sorted(bad)}")
    for g in gpu.split(","):
        for cl in ("SECURE", "COMMUNITY") if cloud == "ANY" else (cloud,):
            b = {"name": "h3-i2v", **container(mode), "gpu": {"id": GPUS.get(g.lower(), g), "count": 1, "minCudaVersion": "13.0"}, "cloud": cl, "disk": DISK_GB,
                 "ports": ["8188/http"], "stopAt": stop_at(hours)}
            if dc: b["dataCenterIds"] = dc.split(",")
            if extra: b["env"] = {"H3_EXTRA": extra}
            c, r = rp("POST", "/pods", b, 120)
            if c in (200, 201) and isinstance(r, dict) and r.get("id"):
                json.dump({"pod_id": r["id"], "cloud": cl, "gpu": g, "mode": mode, "created": time.time()}, open(STATE, "w", encoding="utf-8"))
                print(f"已建立 Pod {r['id']}({g}/{cl}/{mode}),{hours} 小時後自動停機"); return
            print(f"  {g}/{cl} 無法建立:{c} {str(r)[:300]}")
            if c == 0: sys.exit("連線中斷,Pod 可能已建立:先執行 list 確認,不要直接重試")
    sys.exit("目前沒有空位")


def template(mode="stock"):
    b = {"name": "MiniMax H3 首尾幀" + ("(自製映像檔)" if mode == "image" else ""), **container(mode), "disk": DISK_GB, "ports": ["8188/http"], "public": False, "startJupyter": False, "startSsh": True}
    c, r = rp("POST", "/templates", b)
    print(f"已建立私人範本 {r['id']}:https://console.runpod.io/deploy?template={r['id']}" if c in (200, 201) else f"建立失敗:{c} {r}")


def extend(hours):
    c, r = rp("PATCH", f"/pods/{pod_id()}", {"stopAt": stop_at(hours)}); print(f"已改為 {hours} 小時後自動停機" if c == 200 else f"延長失敗:{c} {r}")


def status():
    c, r = rp("GET", f"/pods/{pod_id()}")
    if c != 200: print(f"查詢失敗:{c} {r}"); return
    print(f"Pod {r['id']}｜{state().get('gpu')}｜{r['status']}｜已開 {(time.time() - state()['created']) / 60:.0f} 分鐘｜自動停機 {r.get('stopAt')}｜費用 {r.get('cost')}")


def list_pods():
    c, r = rp("GET", "/pods")
    if c != 200: sys.exit(f"查詢失敗:{c} {r}")
    if not r["pods"]: print("帳戶裡沒有任何 Pod")
    for p in r["pods"]: print(p["id"], p["name"], p["status"])


def sh(cmd, sec=20):
    """在 Pod 內執行指令(官方 exec,最長 25 秒;長工作要自行 nohup)。"""
    c, r = rp("POST", f"/pods/{pod_id()}/exec", {"command": ["bash", "-lc", cmd], "timeoutSeconds": sec}, 60)
    return r["stdout"] + r["stderr"] + ("\n[逾時]" if r.get("timedOut") else "") if c == 200 else f"exec 失敗:{c} {r}"


def missing():
    """回傳 ComfyUI 還看不到的模型;連不上時回傳 None。"""
    out = []
    for d in {v[0] for v in M.values()}:
        c, r = http("GET", f"{comfy()}/models/{d}", timeout=20)
        if c != 200: return None
        out += [n for dd, n in M.values() if dd == d and n not in r]
    return out


def wait(limit_min=30):
    t0 = time.time(); last = ""
    while time.time() - t0 < limit_min * 60:
        if missing() == []: print(f"就緒(開機後 {(time.time() - state()['created']) / 60:.1f} 分鐘):{site()}"); return
        s = sh(f"cat {DATA}/stage; du -sBG {DATA}/models 2>/dev/null | cut -f1").split()
        s = " ".join(s[:4]) if s and not s[0].startswith("exec") else "容器啟動中"
        if s != last: print(f"  {(time.time() - state()['created']) / 60:4.1f} 分 {s}", flush=True); last = s
        if "FAILED" in s: sys.exit("安裝失敗,用 log 查看原因;多半刪掉換一台最快")
        time.sleep(10)
    sys.exit("等待逾時,用 log 查看安裝進度")


def down():
    p = pod_id(); c, r = rp("POST", f"/pods/{p}/action", {"action": "terminate"})
    if c not in (200, 204, 404): sys.exit(f"終止失敗,Pod 仍在計費:{c} {r}")
    h = (time.time() - state()["created"]) / 3600; os.remove(STATE); print(f"已終止 Pod {p},共開 {h:.2f} 小時"); list_pods()


# ---------- 任務檔 ----------
def frames_for(sec):
    """H3 幀數為 17n+5;取不短於 sec 的最小值。"""
    n = 3
    while (17 * n + 5) / FPS < sec: n += 1
    return 17 * n + 5


def load(path, only=None):
    """一般鏡頭:first、last(可省略)、prompt、seconds。長鏡頭:keys(關鍵幀清單)、prompts、frames,一段一項。舊版兩種任務檔都相容。"""
    J = json.load(open(path, encoding="utf-8")); base = os.path.dirname(os.path.abspath(path)); d = J.get("defaults", {}); out, bad, seen = [], [], set()
    for x in J["jobs"]:
        j = {"size": "1080p", "seconds": 4, "lora": "v1.0", "accel": "off", **d, **x}; i = str(j.get("id", "?")); j["id"] = i
        if only and i not in only: continue
        if i in seen or not i.replace("_", "").replace("-", "").isalnum(): bad.append(f"{i}: id 重複或含特殊字元")
        seen.add(i)
        if j.get("refs"): bad.append(f"{i}: 只支援首尾幀,不支援 refs"); continue
        if "prompts" not in j:
            j["prompts"] = [j.get("prompt", "")]; j["keys"] = [k for k in (j.get("first"), j.get("last")) if k]; j["frames"] = [j.get("length") or frames_for(j["seconds"])]
            if j.get("last") and not j.get("first"): bad.append(f"{i}: 有 last 就必須有 first")
        if "width" in j: j["lo"], j["hi"] = (j["width"], j["height"]), None
        elif j["size"] in SIZES: j["lo"], j["hi"] = SIZES[j["size"]]
        else: bad.append(f"{i}: size 只能是 {list(SIZES)}"); continue
        n = len(j["prompts"])
        if any(v % 32 for v in j["lo"] + (j["hi"] or ())): bad.append(f"{i}: 寬高必須是 32 的倍數")
        if not all(str(p).strip() for p in j["prompts"]): bad.append(f"{i}: 缺少 prompt")
        if len(j["frames"]) != n: bad.append(f"{i}: frames 數量要和 prompts 相同")
        if any((f - 5) % 17 or not 56 <= f <= 294 for f in j["frames"]): bad.append(f"{i}: 每段幀數要是 17n+5,介於 56–294")
        if n > 1 and len(j["keys"]) not in (n, n + 1): bad.append(f"{i}: 長鏡頭的 keys 要是段數或段數+1")
        if n == 1 and len(j["keys"]) > 2: bad.append(f"{i}: 一般鏡頭最多首尾兩張圖")
        if j["lora"] == "v1.2": bad.append(f"{i}: 加速 LoRA v1.2 是給未裁剪主模型用的,和這裡的裁剪版不合,請改用 v1.0 或 v1.1"); continue
        if j["lora"] not in LORAS: bad.append(f"{i}: lora 只能是 {list(LORAS)}"); continue
        if j["accel"] not in ACCEL: bad.append(f"{i}: accel 只能是 {list(ACCEL)}"); continue
        if j["accel"] != "off" and not j["hi"]: bad.append(f"{i}: accel 只作用在 1080P 的第二次取樣,這個尺寸用不到")
        if ACCEL[j["accel"]][1] and n > 1: bad.append(f"{i}: 長鏡頭的接續段帶遮罩,Hourglass 不支援;accel 只能用 sol 或 off")
        j.setdefault("steps", LORAS[j["lora"]][1])
        j["keys"] = [os.path.join(base, k) for k in j["keys"]]; bad += [f"{i}: 找不到圖片 {k}" for k in j["keys"] if not os.path.isfile(k)]
        j.setdefault("seed", int(hashlib.sha1((i + j["prompts"][0]).encode()).hexdigest()[:10], 16)); out.append(j)
    if only and set(only) - seen: bad.append(f"任務檔沒有這些 id:{sorted(set(only) - seen)}")
    if bad: sys.exit("任務檔有問題:\n  " + "\n  ".join(bad))
    return out


# ---------- 工作流 ----------
class Graph(dict):
    def add(self, i, t, **kw): self[i] = {"class_type": t, "inputs": kw}; return i


def names(j):
    """(試拍的 latent 名稱, 正片的 latent 名稱)。由內容算出,改過任何會影響畫面的設定就會換名字。"""
    pic = "".join(hashlib.sha1(open(k, "rb").read()).hexdigest() for k in j["keys"]); h = lambda hi: hashlib.sha1((json.dumps([j["prompts"], j["frames"], j["seed"], j["lo"], hi, j["steps"], j["lora"]] + ([j["accel"]] if hi != "proof" and j.get("accel", "off") != "off" else [])) + pic).encode()).hexdigest()[:8]
    return f"{j['id']}_{h('proof')}", f"{j['id']}_{h(j['hi'])}"


def speedup(g, j, m):
    """第二次取樣用的模型。順序固定:稀疏注意力在前,Hourglass 在後。"""
    tau, hg = ACCEL[j.get("accel", "off")]
    if tau: m = [g.add("sol", "BlockSparseAttention", model=m, selection="sol-attn", **{"selection.tau": tau}, start_percent=.2, end_percent=1.0, dense_blocks="", min_tokens=12288, extra_tokens=256, sink_conditioning="exact_kv_and_rows", verbose=True), 0]
    # start_sigma 每個任務略有不同:外掛被 ComfyUI 快取重用時,有人回報第二次會變慢。第二次取樣從 0.96 以下開始,這裡 0.97 以上的差別不影響畫面
    if hg: m = [g.add("hg", "MiniMaxH3TokenHourglass", model=m, **{**hg, "start_sigma": round(.97 + j["seed"] % 299 / 10000, 4)}), 0]
    return m


def sample(g, name, j, imgs, save=True, low=None):
    """取樣。每段:低解析度取樣 → 放大 → 後半段重新取樣 → 存 latent。第 2 段起鎖住上一段最後 39 幀當開頭。
    low 是試拍存好的 latent 名稱;有給就直接讀回,不再跑低解析度取樣。"""
    N = len(j["prompts"]); a = g.add
    a("unet", "UNETLoader", unet_name=M["unet"][1], weight_dtype="default"); a("clip", "CLIPLoader", clip_name=M["clip"][1], type="minimax", device="default")
    a("vae", "VAELoader", vae_name=M["vae"][1]); a("lora", "LoraLoaderModelOnly", model=["unet", 0], lora_name=LORAS[j["lora"]][0], strength_model=1.0)
    a("shift", "MiniMaxH3SigmaShift", model=["lora", 0], shift_video=LORAS[j["lora"]][2], shift_audio=3); m = [a("ck", "ModelAttentionBackend", model=["shift", 0], attention="comfy kitchen attention"), 0]
    a("samp", "KSamplerSelect", sampler_name=LORAS[j["lora"]][3]); a("sig", "BasicScheduler", model=m, scheduler="simple", steps=j["steps"], denoise=1)
    if j["hi"]: a("sig2", "SplitSigmas", sigmas=["sig", 0], step=j["steps"] // 2); a("upm", "LatentUpscaleModelLoader", model_name=M["up"][1])
    if N > 1: a("cfg", "MiniMaxPrefixCacheConfig", cache_mode="Native Masked AV (Recommended)", continuation_frames=str(OVER), audio_tail_carryover="Match Video Handover", audio_feather_ticks=0,
                video_context_denoise=0.0, audio_continuation_mode="Masked Prefix", anchor_sink_mode="Off (Default)", tail_noise_aug=0.0, spectral_clamp_strength=0.0, dit_feature_guard=0.0, ref_lighting_balance=1.0)
    fast = speedup(g, j, m) if j["hi"] else m
    for k, f in enumerate(imgs): a(f"img{k}", "LoadImage", image=f)
    for n in range(N):
        def stage(tag, size, latent, sigmas, prev):
            c = dict(clip=["clip", 0], vae=["vae", 0], prompt=j["prompts"][n], width=size[0], height=size[1], length=j["frames"][n])
            if n < len(imgs): c["first_frame"] = [f"img{n}", 0]
            if n + 1 < len(imgs): c["last_frame"] = [f"img{n + 1}", 0]
            cond = a(f"c{tag}{n}", "MiniMaxH3ImageToVideo", **c); base = fast if tag == "H" else m; mod, con, lat = base, [cond, 0], latent or [cond, 1]
            if prev: p = a(f"p{tag}{n}", "MiniMaxPrefixCacheApplier", model=base, conditioning=con, cache_config=["cfg", 0], context_latent=prev, target_latent=lat); mod, con, lat = [p, 0], [p, 1], [p, 3]
            a(f"g{tag}{n}", "BasicGuider", model=mod, conditioning=con); a(f"n{tag}{n}", "RandomNoise", noise_seed=j["seed"] + 1000 * n)
            return [a(f"s{tag}{n}", "SamplerCustomAdvanced", noise=[f"n{tag}{n}", 0], guider=[f"g{tag}{n}", 0], sampler=["samp", 0], sigmas=sigmas, latent_image=lat), 0]
        r = [a(f"low{n}", "MiniMaxLoadLatent", latent_path=f"h3/{low}", clip_index=n + 1), 0] if low else stage("L", j["lo"], None, ["sig", 0], [f"sL{n - 1}", 0] if n else None)
        if j["hi"]:
            u = [a(f"up{n}", "MiniMaxH3LatentUpscaleWithModel", model=["upm", 0], samples=r, width=j["hi"][0], height=j["hi"][1]), 0]
            r = stage("H", j["hi"], u, ["sig2", 1], [f"sH{n - 1}", 0] if n else None)
        if save: a(f"save{n}", "MiniMaxSaveLatent", latent=r, filename_prefix=f"h3/{name}", clip_index=n + 1)
    return r


def decode(name, N):
    """讀回存好的 latent 再解碼。解碼最吃主機記憶體,和取樣分成兩個任務,失敗時不必重新取樣。"""
    g = Graph(); a = g.add; a("vae", "VAELoader", vae_name=M["vae"][1]); a("avae", "VAELoader", vae_name=M["avae"][1])
    for n in range(N):
        a(f"l{n}", "MiniMaxLoadLatent", latent_path=f"h3/{name}", clip_index=n + 1)
        d = a(f"d{n}", "MiniMaxContextAVVAEDecode", video_vae=["vae", 0], curr_latent=[f"l{n}", 0], audio_vae=["avae", 0], **({"prev_latent": [f"l{n - 1}", 0]} if n else {}))
        vid = [a(f"bv{n}", "ImageBatch", image1=vid, image2=[d, 0]), 0] if n else [d, 0]
        aud = [a(f"ba{n}", "AudioConcat", audio1=aud, audio2=[d, 1], direction="after"), 0] if n else [d, 1]
    a("mk", "CreateVideo", images=vid, fps=FPS, audio=aud); a("sv", "SaveVideo", video=["mk", 0], filename_prefix="video/H3", format="auto", codec="auto")
    return g


def single(j, imgs):
    """介面用的完整工作流:取樣和解碼在同一張圖,只用 ComfyUI 內建節點。"""
    g = Graph(); r = sample(g, j["id"], j, imgs, save=False); a = g.add; a("avae", "VAELoader", vae_name=M["avae"][1])
    a("dv", "VAEDecode", samples=r, vae=["vae", 0]); a("da", "VAEDecodeAudio", samples=r, vae=["avae", 0])
    a("mk", "CreateVideo", images=["dv", 0], fps=FPS, audio=["da", 0]); a("sv", "SaveVideo", video=["mk", 0], filename_prefix="video/H3", format="auto", codec="auto"); return g


# ---------- ComfyUI ----------
def upload(path):
    """以內容雜湊命名,換圖不會撞到舊檔。"""
    b = open(path, "rb").read(); name = hashlib.sha1(b).hexdigest()[:16] + os.path.splitext(path)[1].lower(); bd = "----h3" + uuid.uuid4().hex
    data = (f'--{bd}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode() + b + \
           (f'\r\n--{bd}\r\nContent-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n--{bd}--\r\n').encode()
    for _ in range(6):
        c, r = http("POST", comfy() + "/upload/image", data=data, headers={"Content-Type": "multipart/form-data; boundary=" + bd}, timeout=180)
        if c == 200: return r["name"]
        time.sleep(5)
    raise RuntimeError(f"上傳失敗 {path}: {c} {r}")


def submit(wf):
    for _ in range(6):
        c, r = http("POST", comfy() + "/prompt", {"prompt": wf, "client_id": "h3-client"}, timeout=120)
        if c == 200: return r["prompt_id"]
        if c not in (0, 502, 503, 504, 524): break      # 400 類是工作流錯誤,重試無用
        time.sleep(5)
    raise RuntimeError(f"送出失敗 {c}: {str(r)[:1500]}")


def failure(st):
    for m in st.get("messages", []):
        if m[0] == "execution_error": d = m[1]; return f"{d.get('node_type')}: {d.get('exception_type')}: {str(d.get('exception_message'))[:500]}"
    return "未知錯誤"


def collect(pid, out):
    """回傳 None(未完成)、True(已下載)或錯誤字串。"""
    c, r = http("GET", f"{comfy()}/history/{pid}", timeout=60)
    if c != 200 or not r or pid not in r: return None
    h = r[pid]; st = h.get("status", {})
    if st.get("status_str") == "error": return failure(st)
    for o in h.get("outputs", {}).values():
        for f in (x for v in o.values() if isinstance(v, list) for x in v if isinstance(x, dict) and str(x.get("filename", "")).endswith(".mp4")):
            c, b = http("GET", f"{comfy()}/view?" + urllib.parse.urlencode({"filename": f["filename"], "subfolder": f.get("subfolder", ""), "type": f.get("type", "output")}), timeout=600, raw=True)
            if c != 200 or len(b) < 20000: return None      # 下載不完整,下一輪再試
            with open(out + ".part", "wb") as fp: fp.write(b)
            os.replace(out + ".part", out); return True
    return "已完成但沒有輸出影片" if st.get("completed") else None


def proof(path, out, only=None): run(path, out, only, True)


def run(path, out, only=None, draft=False):
    """可中斷重跑:已有 mp4 就跳過;已送出的會接回;已取樣過的只重新解碼。draft 是試拍,只跑低解析度。"""
    J = load(path, only); os.makedirs(out, exist_ok=True); lp = os.path.join(out, f"_ledger_{pod_id()}.json"); done = []
    led = json.load(open(lp, encoding="utf-8")) if os.path.exists(lp) else {}; host = comfy(); pend, cache, fail, samp = {}, {}, {}, {}
    c, q = http("GET", host + "/queue", timeout=60)
    if c != 200: sys.exit(f"ComfyUI 尚未就緒:{c}")
    for v in {j["lora"] for j in J} - {"v1.0"}:
        c, r = http("GET", host + "/models/loras", timeout=30)
        if c == 200 and LORAS[v][0] not in r: sys.exit(f"這台 Pod 沒有安裝 {v},開機時要加 --extra {LORAS[v][4]}")
    if not draft:
        for hit, node in ((any(ACCEL[j["accel"]][0] for j in J), "BlockSparseAttention"), (any(ACCEL[j["accel"]][1] for j in J), "MiniMaxH3TokenHourglass")):
            if hit and node not in (http("GET", f"{host}/object_info/{node}", timeout=30)[1] or {}): sys.exit(f"這台 Pod 沒有 {node} 節點:安裝腳本是 3.1 以前的版本,或外掛下載失敗。改用 --mode inline 重新開機,或把 accel 設成 off")
    queued = {x[1] for k in ("queue_running", "queue_pending") for x in q[k]}; saved = sh(f"ls {DATA}/output/h3 2>/dev/null")
    for j in J:
        i = j["id"]; e = led.get(i)
        if os.path.exists(os.path.join(out, i + ".mp4")): continue
        N = len(j["prompts"]); lo, name = names(j); low = lo if j["hi"] and not draft and f"{lo}_{N:05d}.safetensors" in saved else None
        if draft and j["hi"]: name, j = lo, {**j, "hi": None}
        if e and e.get("name") == name and e.get("vae", M["vae"][1]) == M["vae"][1]:      # 內容改過(重拍)就不接回,否則會抓到舊影片
            c, r = http("GET", f"{host}/history/{e['pid']}")
            if e["pid"] in queued or (c == 200 and (r or {}).get(e["pid"], {}).get("status", {}).get("status_str") == "success"): pend[i] = e["pid"]; continue
        try:
            if f"{name}_{N:05d}.safetensors" not in saved:
                for k in j["keys"]:
                    if k not in cache: cache[k] = upload(k)
                g = Graph(); sample(g, name, j, [cache[k] for k in j["keys"]], low=low); samp[i] = submit(g)
            pend[i] = submit(decode(name, N))
        except RuntimeError as x: fail[i] = str(x); print("失敗", i, x, flush=True); continue
        led[i] = {"pid": pend[i], "seed": j["seed"], "name": name, "vae": M["vae"][1]}; json.dump(led, open(lp, "w", encoding="utf-8"))
    print(f"待完成 {len(pend)} 個", flush=True); t0 = chk = time.time()
    while pend:
        for i, p in list(pend.items()):
            r = collect(p, os.path.join(out, i + ".mp4"))
            if r is None: continue
            if r is not True and i in samp:      # 解碼失敗多半是取樣先失敗,回報真正的原因
                c, h = http("GET", f"{host}/history/{samp[i]}"); st = (h or {}).get(samp[i], {}).get("status", {}) if c == 200 else {}
                if st.get("status_str") == "error": r = failure(st)
            del pend[i]; done += [i] if r is True else []; print("完成" if r is True else "失敗", i, "" if r is True else r, f"{(time.time() - t0) / 60:.1f} 分", flush=True)
            if r is not True: fail[i] = r
        if pend: time.sleep(float(os.environ.get("H3_POLL", "6")))
        if pend and time.time() - chk > 60:      # ComfyUI 重啟會清空佇列;發現任務不見就停下,不空等計費
            chk = time.time(); c, q = http("GET", host + "/queue", timeout=60)
            if c == 200:
                qs = {x[1] for k in ("queue_running", "queue_pending") for x in q[k]}; lost = [i for i, p in pend.items() if p not in qs and http("GET", f"{host}/history/{p}")[1] == {}]
                if lost: sys.exit(f"ComfyUI 重啟過,任務遺失:{lost}。看 log 40 comfy 後重跑同一指令即可接續")
    if fail: sys.exit(f"失敗:{list(fail)}")
    return done


def main():
    a = sys.argv[1:]; cmd = a[0] if a else ""; opt = {a[k][2:]: a[k + 1] for k in range(1, len(a) - 1) if a[k].startswith("--")}
    pos = [x for k, x in enumerate(a[1:], 1) if not x.startswith("--") and not a[k - 1].startswith("--")]
    if cmd == "up": up(float(pos[0]) if pos else 4.0, **opt)
    elif cmd in ("run", "proof"): run(pos[0], pos[1], set(pos[2:]) or None, cmd == "proof")
    elif cmd == "check": print(f"{len(load(pos[0]))} 個任務都沒有問題")
    elif cmd == "show": j = load(pos[0], {pos[1]})[0]; print(json.dumps(single(j, [os.path.basename(k) for k in j["keys"]]), ensure_ascii=False, indent=1))
    elif cmd == "log": print(sh(f"tail -n {int(pos[0]) if pos else 40} {DATA}/logs/{'comfy' if 'comfy' in pos else 'setup'}.log"))
    elif cmd == "sh": print(sh(a[1]))
    elif cmd == "url": print(site())
    elif cmd == "extend": extend(float(pos[0]))
    elif cmd == "template": template(pos[0] if pos else "stock")
    elif cmd in ("avail", "wait", "status", "down"): globals()[cmd]()
    elif cmd == "list": list_pods()
    else: print(__doc__)


if __name__ == "__main__": main()
