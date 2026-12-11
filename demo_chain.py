import json, os, re, subprocess, time, urllib.request, urllib.parse

S = "/opt/data/profiles/pragadeesh/cache/scratch"
OUT = S + "/out20"
B = "http://litellm.default.svc.cluster.local:4000"
KEY = os.environ.get("LITELLM_API_KEY") or open(S + "/.litellm_key").read().strip()

def log(*a): print(time.strftime("%H:%M:%S"), *a, flush=True)
def dur(p):
    try: return float(subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=nw=1:nk=1",p],capture_output=True,text=True).stdout.strip())
    except Exception: return 0.0
def api(path):
    req = urllib.request.Request(B + path); req.add_header("Authorization", "Bearer " + KEY)
    return json.loads(urllib.request.urlopen(req, timeout=60).read())

# jobs already submitted (demon_core shots 0 and 2)
jobs = dict((k, v) for k, v in re.findall(r"SUBMIT (demon_core_\d) (video_\S+)", open(S + "/cont_sched.log").read()).__iter__())
log("waiting on:", jobs)

# 1) poll until complete
pending = dict(jobs)
t0 = time.time()
while pending and time.time() - t0 < 3 * 3600:
    for key, jid in list(pending.items()):
        try: j = api("/v1/videos/" + jid)
        except Exception as e: log("poll err", key, str(e)[:60]); continue
        st = j.get("status")
        if st == "completed":
            enc = urllib.parse.quote(jid, safe="")
            req = urllib.request.Request(B + "/v1/videos/" + enc + "/content")
            req.add_header("Authorization", "Bearer " + KEY)
            raw = urllib.request.urlopen(req, timeout=240).read()
            out = f"{OUT}/{key}_cont.mp4"
            open(out, "wb").write(raw)
            log("GOT", key, dur(out), "s")
            if dur(out) > 1.5: del pending[key]; continue
        elif st in ("failed", "expired"):
            log("BACKEND", key, st); del pending[key]; continue
    time.sleep(20)
log("poll phase done, pending left:", list(pending))

# 2) force segment rebuild for shots with new cont footage
for key in [k for k, v in jobs.items() if os.path.exists(f"{OUT}/{k}_cont.mp4")]:
    rid, k = key.rsplit("_", 1)
    for pat in [f"{OUT}/{rid}_{k}_seg.mp4", f"{OUT}/{rid}_{k}_pp2.mp4"]:
        if os.path.exists(pat): os.remove(pat); log("dropped stale", os.path.basename(pat))

# 3) build all reels (cached segs reused; new bed applied everywhere) + master
r = subprocess.run(["python3", S + "/v2_sched.py", "build"], cwd=S, capture_output=True, text=True, timeout=3600)
log("build rc", r.returncode, r.stdout.strip().splitlines()[-1] if r.stdout else "")
r2 = subprocess.run(["python3", S + "/final_audio.py"], cwd=S, capture_output=True, text=True, timeout=2400)
log("master rc", r2.returncode)

# 4) publish demo sample: demon_core posting encode
post = "/opt/data/profiles/pragadeesh/reels/batch20/post/demon_core.mp4"
src = f"{OUT}/demon_core_V2.mp4"
subprocess.run(["ffmpeg","-y","-v","error","-i",src,"-c:v","libx264","-preset","medium","-crf","28",
                "-vf","hqdn3d=1.2:1.2:2:2","-c:a","copy","-movflags","+faststart",post], check=True, timeout=900)
log("DEMO READY", post, os.path.getsize(post)//1048576, "MB")
log("ALL DONE")
