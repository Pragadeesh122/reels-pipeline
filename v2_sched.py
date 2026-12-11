"""Reel production system v2 — staged resumable scheduler.
Stages: keyframes (best-of-2 sharpness pick) -> VO (per sentence) -> videos (i2v,
duration-matched, keep ambient audio) -> build (grade+grain, punch-ins, cut grid on
sentence starts) -> mix (SFX cues, ducked music bed, 2-pass loudnorm -14) -> QA.
"""
import json, os, re, subprocess, sys, time, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor

S = "/opt/data/profiles/pragadeesh/cache/scratch"
KEY = open(S + "/.litellm_key").read().strip()
B = "http://litellm.default.svc.cluster.local:4000"
CFG = json.load(open(S + "/reels20.json"))
M = CFG["meta"]
AUD = S + "/assets/audio"
OUT = S + "/out20"
os.makedirs(OUT, exist_ok=True)
STATE = S + "/batch20_state.json"
RES = json.load(open(STATE)) if os.path.exists(STATE) else {"reels": {}}
W, H, FPS = 1080, 1920, 30
T = M["xfade"]; VOP = M["vo_pad"]; SGAP = M["sent_gap"]

def log(*a): print(time.strftime("%H:%M:%S"), *a, flush=True)
def save(): json.dump(RES, open(STATE, "w"), indent=1)
def dur(p):
    try:
        o = subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=nw=1:nk=1",p],
                           capture_output=True,text=True,timeout=30)
        return float(o.stdout.strip())
    except Exception: return 0.0
def run(cmd, timeout=900):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0: log("FFMPEG FAIL:", cmd[-1], p.stderr[-350:]); raise RuntimeError("ffmpeg")
def api(path, body=None, method=None, raw=False, timeout=180):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(B + path, data=data, method=method,
        headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
    r = urllib.request.urlopen(req, timeout=timeout)
    return r.read() if raw else json.load(r)

def sharp(path):  # gradient energy on 256px gray via rawvideo (no deps)
    p = subprocess.run(["ffmpeg","-v","error","-i",path,"-vf","scale=256:256,format=gray","-f","rawvideo","-"],
                       capture_output=True, timeout=60)
    d = p.stdout
    if len(d) < 65536: return 0
    s = 0
    for y in range(0, 254, 2):
        row = y*256
        for x in range(0, 254, 2):
            i = row + x
            s += abs(d[i+1]-d[i]) + abs(d[i+256]-d[i])
    return s

def sentences(text):
    parts = [p.strip() for p in re.split(r'(?<=[.!?])\s+', text) if p.strip()]
    return parts

# ---------- Stage A: keyframes (best-of-2) ----------
def gen_keyframe(rid, i, prompt, n):
    e = RES["reels"][rid]["shots"][i]
    fp = f"{OUT}/{rid}_{i}_k{n}.jpg"
    if os.path.exists(fp) and os.path.getsize(fp) > 10000: return fp
    for att in range(7):
        try:
            r = api("/v1/images/generations", {"model":"qwen-image","prompt":prompt,"size":"1024x1536","n":1})
            import base64
            b = r["data"][0]["b64_json"]
            open(fp,"wb").write(base64.b64decode(b))
            if os.path.getsize(fp) > 10000: return fp
        except Exception as ex:
            log("img err", rid, i, str(ex)[:60]); time.sleep(20 if "429" in str(ex) else 6*(att+1))
    return None

def stage_keys():
    jobs = []
    for reel in CFG["reels"]:
        rid = reel["id"]; RES["reels"].setdefault(rid, {"shots":[]})
        for i, sh in enumerate(reel["shots"]):
            while len(RES["reels"][rid]["shots"]) <= i:
                RES["reels"][rid]["shots"].append({})
            e = RES["reels"][rid]["shots"][i]
            if not e.get("key"): jobs.append((rid, i, sh))
    log("keyframes to make:", len(jobs))
    def do(t):
        rid, i, sh = t
        p = f"{sh['p']}, {CFG['reels'][[r['id'] for r in CFG['reels']].index(rid)]['anchor']}"
        k1 = gen_keyframe(rid, i, p, 1)
        k2 = gen_keyframe(rid, i, p, 2) if sh["k"] == "i" else None  # best-of-2 only for hero stills; vid keys are just i2v refs
        e = RES["reels"][rid]["shots"][i]
        if k1 and k2: e["key"] = k1 if sharp(k1) >= sharp(k2) else k2
        elif k1 or k2: e["key"] = k1 or k2
        log("key", rid, i, "ok" if e.get("key") else "FAIL")
    with ThreadPoolExecutor(2) as ex: list(ex.map(do, jobs))
    save()

# ---------- Stage B: VO per sentence ----------
def tts(text, voice, fp):
    last = None
    for att in range(6):
        v = voice if att < 3 else ("am_michael" if att % 2 else "af_heart")
        try:
            blob = api("/v1/audio/speech", {"model":"kokoro","input":text,"voice":v}, raw=True, timeout=120)
            if len(blob) > 600:
                open(fp,"wb").write(blob)
                if dur(fp) > 0.4: return True
        except Exception as ex: last = ex; time.sleep(3 + att*2)
    log("TTS FAIL", text[:40], str(last)[:60]); return False

def stage_vo():
    for reel in CFG["reels"]:
        rid = reel["id"]
        for i, sh in enumerate(reel["shots"]):
            e = RES["reels"][rid]["shots"][i]
            if e.get("sents"): continue
            out = []
            for j, sent in enumerate(sentences(sh["n"])):
                fp = f"{OUT}/{rid}_{i}_s{j}.mp3"
                if not (os.path.exists(fp) and dur(fp) > 0.4):
                    if not tts(sent, reel["voice"], fp): out = None; break
                out.append({"t": sent, "p": fp, "d": dur(fp)})
            e["sents"] = out; save()
            log("vo", rid, i, "ok" if out else "FAIL", round(sum(x["d"] for x in out or []), 1))

# ---------- Stage C: videos (i2v duration-matched, keep audio) ----------
def ref_b64(img):
    import base64
    sm = img.replace(".jpg", "_sm.jpg")
    # force REAL jpeg (qwen-image returns PNG bytes under .jpg names); verify b64 fits 64 KB
    for w, q in ((360, 5), (320, 6), (280, 7), (240, 8)):
        run(["ffmpeg","-y","-v","error","-i",img,"-vf",f"scale={w}:-2,format=yuvj420p",
             "-frames:v","1","-c:v","mjpeg","-q:v",str(q),sm])
        raw = open(sm,"rb").read()
        b64 = base64.b64encode(raw).decode()
        if len(b64) <= 60000: return "data:image/jpeg;base64," + b64
    raise RuntimeError("cannot fit i2v ref under 64KB")

def shot_want(e):
    ds = [x["d"] for x in e["sents"] if x] if e.get("sents") else []
    n = max(len(ds), 1)
    return min(max(int(sum(ds) + SGAP*(n-1) + 2*VOP + 0.6) + 1, 5), 10)

def stage_vids():
    todo = []
    for reel in CFG["reels"]:
        rid = reel["id"]
        for i, sh in enumerate(reel["shots"]):
            if sh["k"] != "v": continue
            e = RES["reels"][rid]["shots"][i]
            if e.get("kb"): continue   # shot pinned to Ken-Burns-on-keyframe
            if not e.get("sents"): continue
            fp = f"{OUT}/{rid}_{i}.mp4"
            if os.path.exists(fp) and dur(fp) > 3: e["path"] = fp; continue
            todo.append((rid, i, sh, e, fp))
    log("videos:", len(todo))
    lock_cool = [0]
    def do(t):
        rid, i, sh, e, fp = t
        if e.get("job") is None:
            if e.get("job_failed"): e["job"] = ""
            else:
                want = shot_want(e)
                if e.get("fails", 0) >= 2:
                    want = min(want, 6)   # chronic OOM suspect is length: retry shorter
                prompt = f"{sh['p']}, {CFG['reels'][[r['id'] for r in CFG['reels']].index(rid)]['anchor']}"
                body = {"model":"ltx-lab","prompt":prompt,"seconds":want,"size":M["size"]}
                if e.get("key"): body["image_url"] = ref_b64(e["key"])
                for att in range(3):
                    try:
                        time.sleep(max(0, lock_cool[0] - time.time()))
                        r = api("/v1/videos", body)
                        e["job"] = r["id"]; e["want"] = want; save(); break
                    except Exception as ex:
                        log("sub err", rid, i, str(ex)[:70])
                        if "429" in str(ex): lock_cool[0] = time.time() + 45
                        time.sleep(10)
                else:
                    e["job_failed"] = True; save(); return
        jid = e.get("job")
        if not jid: e["path"] = None; save(); return
        t0 = time.time()
        while time.time() - t0 < 1500:
            try:
                d = api(f"/v1/videos/{urllib.parse.quote(jid, safe='')}")
                st = d.get("status")
                if st == "completed":
                    blob = api(f"/v1/videos/{urllib.parse.quote(jid, safe='')}/content", raw=True, timeout=240)
                    open(fp,"wb").write(blob)
                    if dur(fp) > 3:
                        e["path"] = fp
                        streams = subprocess.run(["ffprobe","-v","error","-select_streams","a","-show_entries","stream=codec_name","-of","csv=p=0",fp],
                                                 capture_output=True,text=True).stdout.strip()
                        e["ambient"] = bool(streams); save(); log("vid ok", rid, i, round(dur(fp),1), "amb" if e["ambient"] else "")
                        return
                    e["path"] = None
                    return
                if st not in ("queued","in_progress","pending",None,""):
                    log("vid bad status", rid, i, st)
                    e["fails"] = e.get("fails", 0) + 1
                    if st == "failed" and e["fails"] < 4:
                        e["job"] = None   # requeue on next pass (OOM/infra failures are transient)
                        e["path"] = None; save(); return
                    e["path"] = None; save(); return
            except Exception as ex: log("poll err", rid, i, str(ex)[:50])
            time.sleep(12)
        log("vid timeout", rid, i, "(job kept:", jid[:20], ")")
    with ThreadPoolExecutor(1) as ex: list(ex.map(do, todo))
    save()
    # requeue pass: anything requeued (job=None, fails<4) gets another round after cooldown
    again = []
    for reel in CFG["reels"]:
        rid = reel["id"]
        for i, sh in enumerate(reel["shots"]):
            if sh["k"] != "v": continue
            e = RES["reels"][rid]["shots"][i]
            fp = f"{OUT}/{rid}_{i}.mp4"
            if e.get("sents") and not e.get("kb") and not (os.path.exists(fp) and dur(fp) > 3) and e.get("fails", 0) < 4:
                again.append((rid, i, sh, e, fp))
    if again:
        log("requeue round:", len(again), "clips after 90s cooldown")
        time.sleep(90)
        with ThreadPoolExecutor(1) as ex: list(ex.map(do, again))
        save()

def st_reels(): return RES["reels"]

# ---------- Stage D: build + mix ----------
GRADE = "eq=contrast=1.06:saturation=1.08,vignette=PI/5,noise=alls=12:allf=t,unsharp=3:3:0.5"

def make_seg(rid, i, sh, e):
    ds = [x["d"] for x in e["sents"]]
    d = max(sum(ds) + SGAP*(len(ds)-1) + 2*VOP, 4.5)
    seg = f"{OUT}/{rid}_{i}_seg.mp4"
    if os.path.exists(seg) and abs(dur(seg)-d) < 0.5: return seg, d
    if sh["k"] == "i":
        if not e.get("key") or not os.path.exists(e["key"]): return None, d
        vf = (f"scale=2160:3840:force_original_aspect_ratio=increase,crop=2160:3840,"
              f"zoompan=z='min(zoom+0.0008,1.18)':x='iw/2-(iw/zoom/2)':y='ih/2.4-(ih/zoom/2.4)'"
              f":d={int(d*FPS)}:s={W}x{H}:fps={FPS},{GRADE}")
        run(["ffmpeg","-y","-v","error","-loop","1","-i",e["key"],"-t",f"{d:.2f}","-vf",vf,"-an",seg])
    else:
        src = e.get("path") or e.get("key")
        if not src or not os.path.exists(src): return None, d
        if src.endswith(".jpg"):  # video render missing: fall back to Ken Burns on the keyframe
            vf = (f"scale=2160:3840:force_original_aspect_ratio=increase,crop=2160:3840,"
                  f"zoompan=z='min(zoom+0.0008,1.18)':x='iw/2-(iw/zoom/2)':y='ih/2.4-(ih/zoom/2.4)'"
                  f":d={int(d*FPS)}:s={W}x{H}:fps={FPS},{GRADE}")
            run(["ffmpeg","-y","-v","error","-loop","1","-i",src,"-t",f"{d:.2f}","-vf",vf,"-an",seg])
            return seg, d
        cd = dur(src); loop_src = src
        if cd and cd < d - 0.3:
            cont = f"{OUT}/{rid}_{i}_cont.mp4"
            if os.path.exists(cont) and dur(cont) > 1.0:
                pp = f"{OUT}/{rid}_{i}_pp2.mp4"
                if not os.path.exists(pp):
                    run(["ffmpeg","-y","-v","error","-i",src,"-i",cont,"-filter_complex",
                         "[0:v][1:v]concat=n=2:v=1:a=0,format=yuv420p","-r",str(FPS),"-an",pp], timeout=600)
                loop_src = pp; cd = dur(pp)
        # NO ping-pong / reverse / stream-loop (user: every clip must be new footage).
        # Any remaining shortfall freezes the last frame (subtle, no visible repeat).
        pad = max(0.0, d - cd - 0.05)
        vfx = (f"scale={W*2}:{H*2}:force_original_aspect_ratio=increase,crop={W*2}:{H*2},"
               f"zoompan=z='min(1+0.0004*on,1.06)':x='iw/2-(iw/zoom/2)':y='ih/2-(iw/zoom/2)'"
               f":d=1:s={W}x{H}:fps={FPS}")
        if pad > 0.1: vfx += f",tpad=stop_mode=clone:stop_duration={pad:.2f}"
        vfx += f",{GRADE}"
        run(["ffmpeg","-y","-v","error","-i",loop_src,"-t",f"{d:.2f}","-vf",vfx,"-an",seg])
    return seg, d

def stage_build():
    built = {}
    for reel in CFG["reels"]:
        rid = reel["id"]; shots = RES["reels"][rid]["shots"]
        if not all(s.get("sents") for s in shots): built[rid] = {"error":"vo missing"}; continue
        segs, durs, ok = [], [], True
        for i, sh in enumerate(reel["shots"]):
            fp, d = make_seg(rid, i, sh, shots[i])
            if not fp: ok = False; break
            segs.append(fp); durs.append(d)
        if not ok: built[rid] = {"error":"seg missing"}; continue
        n = len(segs)
        starts, cum = [], 0.0
        for k, d in enumerate(durs):
            starts.append(cum); cum += d - T
        total = cum + 0.4
        # ---- inputs: segments + every sentence mp3 + sfx + bed
        ins, iv, fc_a = [], [], []
        for k in range(n):
            ins += ["-i", segs[k]]
            iv.append(f"[{k}:v]fps={FPS},scale={W}:{H},setsar=1,format=yuv420p[v{k}]")
        ai = n  # audio input index counter
        vo_tracks = []
        for k in range(n):
            off = starts[k] + VOP
            for j, sd in enumerate(reel_shots(reel)[k]["sents"]):
                ins += ["-i", sd["p"]]
                fc_a.append(f"[{ai}:a]adelay={int(off*1000)}|{int(off*1000)},volume=1.8[a{ai}]")
                vo_tracks.append(f"[a{ai}]"); ai += 1
                off += sd["d"] + SGAP
        sfx_tracks = []
        for k in range(n):
            cue = reel_shots(reel)[k].get("sfx")
            cues = []
            if k >= 1: cues.append(("whoosh", max(0.0, starts[k] - T/2 - 0.35)))
            if cue == "impact": cues.append(("impact", starts[k] + 0.15))
            if cue == "riser": cues.append(("riser", max(0.0, starts[k] + durs[k] - 2.5)))
            if cue == "boom": cues.append(("boom", starts[k] + 0.3))
            for name, at in cues:
                ins += ["-i", f"{AUD}/{name}.wav"]
                fc_a.append(f"[{ai}:a]adelay={int(at*1000)}|{int(at*1000)},volume=0.9[a{ai}]")
                sfx_tracks.append(f"[a{ai}]"); ai += 1
        bed = f"{AUD}/bed_dark.wav" if rid in ("demon_core","azorian","ourang_medan","rat_king","phantom_time") else f"{AUD}/bed_wonder.wav"
        ins += ["-i", bed]
        bed_idx = ai; ai += 1
        vojoin = "".join(vo_tracks)
        fc_a.append(f"{vojoin}amix=inputs={len(vo_tracks)}:normalize=0,volume=1.0[vmix]")
        fc_a.append("[vmix]asplit=2[vox][voxsc]")
        fc_a.append(f"[{bed_idx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{total:.2f},volume=0.16[music]")
        fc_a.append(f"[music][voxsc]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=500:makeup=1[duck]")
        # AMBIENT REMOVED (v2.1): AI-generated clip ambience (birds/wind) cut in/out
        # per shot and sounded like random background noise — user rejected it. v1 was clean by dropping clip audio.
        all_a = "[vox]" + "".join(sfx_tracks) + "[duck]"
        fc_a.append(f"{all_a}amix=inputs={1+len(sfx_tracks)+1}:normalize=0:duration=longest,afade=t=out:st={total-0.9:.2f}:d=0.9[premix]")
        # video xfade chain
        parts = []
        if n > 1:
            off = durs[0] - T
            parts.append(f"[v0][v1]xfade=transition=fade:duration={T}:offset={off:.2f}[x1]")
            for k in range(2, n):
                off += durs[k-1] - T
                parts.append(f"[x{k-1}][v{k}]xfade=transition=fade:duration={T}:offset={off:.2f}[x{k}]")
            parts.append(f"[x{n-1}]fade=t=in:st=0:d=0.5,format=yuv420p[vout]")
        else:
            parts.append(f"[v0]format=yuv420p[vout]")
        fc = ";".join(iv + parts + fc_a)
        raw = f"{OUT}/{rid}_rawmix.mp4"
        run(["ffmpeg","-y","-v","error"] + ins + ["-filter_complex", fc,
             "-map","[vout]","-map","[premix]","-c:v","libx264","-preset","medium","-crf","20",
             "-c:a","aac","-b:a","192k","-shortest","-movflags","+faststart", raw])
        # master: compress VO-dense, then adaptive loudnorm (linear-only fails when
        # mix is quiet but peak-heavy; compressor gives loudnorm headroom to hit target)
        ln = ("acompressor=threshold=-18dB:ratio=3:attack=15:release=250:makeup=4,"
              "loudnorm=I=-14:TP=-1.5:LRA=11")
        final = f"{OUT}/{rid}_V2.mp4"
        run(["ffmpeg","-y","-v","error","-i",raw,"-c:v","copy","-af",ln,"-c:a","aac","-b:a","192k","-movflags","+faststart",final])
        built[rid] = {"path": final, "dur": dur(final), "size": os.path.getsize(final)}
        log("BUILT", rid, round(built[rid]["dur"],1))
    json.dump(built, open(S + "/batch20_built.json","w"), indent=1)
    log("BATCH20 BUILD DONE", len([b for b in built.values() if b.get("path")]), "/10")

def reel_shots(reel):
    return RES["reels"][reel["id"]]["shots"]

if __name__ == "__main__":
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"
    if stage in ("all","keys"): stage_keys()
    if stage in ("all","vo"): stage_vo()
    if stage in ("all","vids"): stage_vids()
    if stage in ("all","build"): stage_build()
