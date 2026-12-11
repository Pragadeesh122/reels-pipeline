import json, os, subprocess, time, base64, urllib.request, urllib.parse

S = "/opt/data/profiles/pragadeesh/cache/scratch"
OUT = S + "/out20"
B = "http://litellm.default.svc.cluster.local:4000"
KEY = os.environ.get("LITELLM_API_KEY") or open(S + "/.litellm_key").read().strip()
CFG = json.load(open(S + "/reels20.json"))
M = CFG["meta"]
STATE = S + "/cont_state.json"
RES = json.load(open(STATE)) if os.path.exists(STATE) else {}

def log(*a): print(time.strftime("%H:%M:%S"), *a, flush=True)
def save(): json.dump(RES, open(STATE, "w"), indent=1)
def dur(p):
    try:
        return float(subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
            "-of","default=nw=1:nk=1",p],capture_output=True,text=True).stdout.strip())
    except Exception: return 0.0

def api(path, payload=None, method=None, timeout=120):
    req = urllib.request.Request(B + path, method=method or ("POST" if payload else "GET"))
    req.add_header("Authorization", "Bearer " + KEY)
    if payload: req.add_header("Content-Type", "application/json")
    data = json.dumps(payload).encode() if payload else None
    return json.loads(urllib.request.urlopen(req, data, timeout=timeout).read())

def ref_b64(img):
    for w, q in [(360,5),(320,5),(280,6),(240,8)]:
        tmp = img + ".c.jpg"
        subprocess.run(["ffmpeg","-y","-v","error","-i",img,"-vf",f"scale={w}:-2","-c:v","mjpeg","-q:v",str(q),tmp],capture_output=True)
        b = base64.b64encode(open(tmp,"rb").read()).decode()
        if len(b) <= 60000: return b
    return b

def last_frame(src, out):
    subprocess.run(["ffmpeg","-y","-v","error","-sseof","-0.15","-i",src,"-frames:v","1","-q:v","2",out],capture_output=True)
    return os.path.exists(out)

def submit(prompt, secs, img=None):
    p = {"model":"ltx-lab","prompt":prompt,"seconds":str(min(10,max(4,round(secs)))) ,"size":"704x1280"}
    if img: p["image_url"] = "data:image/jpeg;base64," + img
    return api("/v1/videos", p)["id"]

def poll(jid, tries=90):
    last = {"status":"queued"}
    for _ in range(tries):
        j = api("/v1/videos/" + jid)
        s = j.get("status")
        if s in ("completed","failed","expired"): return j
        last = j
        time.sleep(15)
    return last   # still queued/waiting/running -> caller keeps it, NOT a failure

need = json.load(open(S + "/continue_needed.json"))
reels_list = CFG["reels"] if isinstance(CFG["reels"],list) else [dict(r,id=k) for k,r in CFG["reels"].items()]
RD = {r["id"]: r for r in reels_list}

# build queue
queue = []
for rid, sh in need.items():
    anchor = RD[rid].get("anchor","")
    for k, c, d, g, src in sh:
        fp = f"{OUT}/{rid}_{k}_last.jpg"
        if not last_frame(src, fp):
            log("NO FRAME", rid, k); continue
        cont_prompt = RD[rid]["shots"][k].get("p","") \
            + ". The shot continues seamlessly from this exact frame: same scene, same lighting, same style, camera motion continues naturally forward, no cuts, no new subjects, no text. " + anchor
        queue.append([rid, k, g, fp, cont_prompt])
log("queue:", len(queue))

# resume: skip already-done, cap attempts per key
ATTEMPTS = {}
queue = [q for q in queue if RES.get(f"{q[0]}_{q[1]}", {}).get("status") != "done"]
log("after resume-skip:", len(queue))

# run at concurrency 2
running = {}
qi = 0
while qi < len(queue) or running:
    while len(running) < 2 and qi < len(queue):
        rid, k, g, fp, pr = queue[qi]; qi += 1
        key = f"{rid}_{k}"
        try:
            jid = submit(pr, g + 0.8, ref_b64(fp))
            running[key] = {"jid": jid, "item": [rid, k, g, fp, pr]}
            log("SUBMIT", key, jid, f"+{g}s")
        except Exception as e:
            log("SUBMIT FAIL", key, str(e)[:120])
            ATTEMPTS[key] = ATTEMPTS.get(key, 0) + 1
            if ATTEMPTS[key] < 4: queue.append([rid, k, g, fp, pr]); qi -= 1
            else: RES[key] = {"status":"submit_fail","err":str(e)[:200]}; save()
    time.sleep(10)
    for key in list(running):
        jid = running[key]["jid"]; rid, k, g, fp, pr = running[key]["item"]
        try: j = poll(jid, 1)
        except Exception as e:
            log("poll err", key, str(e)[:80]); continue
        if j.get("status") == "completed":
            try:
                raw = urllib.request.urlopen(B + "/v1/videos/" + urllib.parse.quote(jid, safe="") + "/content", timeout=240).read()
                out = f"{OUT}/{rid}_{k}_cont.mp4"
                open(out,"wb").write(raw)
                if dur(out) > 1.5:
                    RES[key] = {"status":"done","path":out,"d":dur(out)}; log("DONE", key, round(dur(out),1),"s")
                    del running[key]
                else: raise Exception("tiny")
            except Exception as e:
                log("DL FAIL", key, str(e)[:100])
                del running[key]
                ATTEMPTS[key] = ATTEMPTS.get(key, 0) + 1
                if ATTEMPTS[key] < 4: queue.append([rid, k, g, fp, pr]); qi -= 1
                else: RES[key] = {"status":"dl_fail"}; save()
        elif j.get("status") in ("failed","expired","timeout"):
            log("RENDER", key, j.get("status"))
            del running[key]
            ATTEMPTS[key] = ATTEMPTS.get(key, 0) + 1
            if ATTEMPTS[key] < 4: queue.append([rid, k, g, fp, pr]); qi -= 1
            else: RES[key] = {"status":"render_fail","tries":ATTEMPTS[key]}; save()
save()
log("ALL DONE. ok:", sum(1 for v in RES.values() if v.get("status")=="done"), "/", len(need) and sum(len(v) for v in need.values()))
