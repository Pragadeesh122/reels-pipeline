# Final audio pass for all 10: full chain with trim inside, then a 4x-oversampled
# true-peak guard as the LAST filter, so AAC starts from <= -1.5 dBTP every time.
import subprocess, re, os

OUT = "/opt/data/profiles/pragadeesh/cache/scratch/out20"
reels = ["demon_core","yoro_fish","baarle","woolpit","blood_falls","azorian",
         "phantom_time","gobekli","rat_king","ourang_medan"]

def measure(fp):
    p = subprocess.run(["ffmpeg","-i",fp,"-af","ebur128=framelog=quiet:peak=true","-f","null","-"],
                       capture_output=True, text=True, timeout=300)
    m = re.search(r"I:\s+(-?\d+\.\d+) LUFS.*?Peak:\s+(-?\d+\.\d+) dBFS", p.stderr, re.S)
    return float(m.group(1)), float(m.group(2))

def build(raw, fin, trim):
    af = (f"acompressor=threshold=-18dB:ratio=3:attack=15:release=250:makeup=4,"
          f"loudnorm=I=-14:TP=-1.5:LRA=11,volume={trim:+.2f}dB,"
          f"aresample=192000:resampler=soxr,alimiter=limit=0.708:attack=5:release=50,aresample=48000,"   # -3 dB pre-trim room
          f"volume={trim:+.2f}dB,"
          f"aresample=192000:resampler=soxr,alimiter=limit=0.841:attack=5:release=50,aresample=48000")   # final -1.5 dBTP guard
    # NB: double-trim is intentional only if the first limiter ate peaks; simpler: trim once BEFORE both limiters
    return None

def run_final(raw, fin, trim):
    af = ("acompressor=threshold=-18dB:ratio=3:attack=15:release=250:makeup=4,"
          f"loudnorm=I=-14:TP=-1.5:LRA=11,volume={trim:+.2f}dB,"
          "aresample=192000:resampler=soxr,alimiter=level=false:limit=0.708:attack=5:release=50,aresample=48000,"
          "aresample=192000:resampler=soxr,alimiter=level=false:limit=0.841:attack=5:release=50,aresample=48000")
    # The pre-trim limiter (-3) runs AFTER the trim; final guard (-1.5) last.
    # If trim pushed peaks over -3, the limiter just squashes them — loudness stays at trim target.
    return subprocess.run(["ffmpeg","-y","-v","error","-i",raw,"-c:v","copy","-af",af,
                           "-c:a","aac","-b:a","192k","-movflags","+faststart",fin],
                          capture_output=True, text=True, timeout=900)

for r in reels:
    raw, fin = f"{OUT}/{r}_rawmix.mp4", f"{OUT}/{r}_V2.mp4"
    # pass 1: zero trim, measure
    p = run_final(raw, fin, 0.0)
    if p.returncode: print(r, "FAIL1", p.stderr[-160:]); continue
    lufs, tp = measure(fin)
    trim = -14.0 - lufs
    trim = min(trim, -1.5 - tp)
    if abs(trim) > 0.2:
        p = run_final(raw, fin, trim)
        if p.returncode: print(r, "FAIL2", p.stderr[-160:]); continue
        lufs, tp = measure(fin)
    print(f"{r:<13} -> {lufs:>6} LUFS  TP {tp:>5}  (trim {trim:+.2f})", flush=True)
