import json, os, subprocess
S = "/opt/data/profiles/pragadeesh/cache/scratch"
st = json.load(open(S + "/batch20_state.json"))
cfg = json.load(open(S + "/reels20.json"))
M = cfg["meta"]
SGAP = M.get("sent_gap", 0.35); VOP = M.get("vo_pad", 0.7)

def dur(p):
    try:
        o = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                            "-of", "default=nw=1:nk=1", p], capture_output=True, text=True).stdout.strip()
        return float(o)
    except Exception:
        return 0.0

reels_list = cfg["reels"] if isinstance(cfg["reels"], list) else [dict(r, id=k) for k, r in cfg["reels"].items()]
need = {}
for r in reels_list:
    rid = r["id"]; rr = st["reels"][rid]; shorts = []
    for k, s in enumerate(r["shots"]):
        if s["k"] != "v":
            continue
        stt = rr["shots"][k]
        segd = sum(x["d"] for x in stt["sents"]) + SGAP * (len(stt["sents"]) - 1) + VOP * 2
        c = stt.get("path") or ""
        d = dur(c) if os.path.exists(c) else 0
        if d and segd > d + 0.25:
            shorts.append([k, round(d, 1), round(segd, 1), round(segd - d, 1), c])
    if shorts:
        need[rid] = shorts

for rid, sh in need.items():
    print(f"{rid}: " + ", ".join(f"shot{k}: {c}s clip -> {d}s needed (+{g}s)" for k, c, d, g, _ in sh))
print("TOTAL continuation clips needed:", sum(len(v) for v in need.values()))
json.dump(need, open(S + "/continue_needed.json", "w"), indent=1)
