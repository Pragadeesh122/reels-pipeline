"""Synthesize SFX + music beds with ffmpeg (self-contained, royalty-free)."""
import os, subprocess

D = "/opt/data/profiles/pragadeesh/cache/scratch/assets/audio"
os.makedirs(D, exist_ok=True)
R = lambda n, d=60: (n, d)

def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if p.returncode != 0: print("FAIL", cmd[-1], p.stderr[-300:]); return False
    return True

# Whoosh: filtered noise, rising-falling envelope, lowpass sweep via bandpass center mod
run(["ffmpeg","-y","-v","error","-f","lavfi","-i",
     "anoisesrc=color=pink:duration=0.7:amplitude=0.9",
     "-af","highpass=f=200,lowpass=f=4000,tremolo=f=14:d=0.6,afade=t=in:st=0:d=0.25,afade=t=out:st=0.4:d=0.3,volume=2.2",
     "-ar","48000", f"{D}/whoosh.wav"])

# Riser: ascending sine sweep + noise bed swell
run(["ffmpeg","-y","-v","error","-f","lavfi","-i",
     "aevalsrc=0.5*sin(2*PI*(120+700*t*t/4)*t):d=2.2:s=48000",
     "-f","lavfi","-i","anoisesrc=color=white:duration=2.2:amplitude=0.35",
     "-filter_complex","[0:a]tremolo=f=6:d=0.3[a];[1:a]highpass=f=2000,volume=0.6,afade=t=in:st=0:d=1.9[n];[a][n]amix=inputs=2:normalize=0,afade=t=out:st=2.05:d=0.15,volume=1.6",
     "-ar","48000", f"{D}/riser.wav"])

# Impact: sub thump + noise crack
run(["ffmpeg","-y","-v","error","-f","lavfi","-i",
     "aevalsrc=exp(-t*7)*sin(2*PI*62*t):d=1.4:s=48000",
     "-f","lavfi","-i","anoisesrc=color=white:duration=0.12:amplitude=1.0",
     "-filter_complex","[1:a]highpass=f=1200,volume=0.5[cr];[0:a][cr]amix=inputs=2:normalize=0,volume=2.6",
     "-ar","48000", f"{D}/impact.wav"])

# Boom: long low swell hit
run(["ffmpeg","-y","-v","error","-f","lavfi","-i",
     "aevalsrc=exp(-t*2.2)*sin(2*PI*41*t):d=2.4:s=48000",
     "-f","lavfi","-i","anoisesrc=color=brown:duration=1.2:amplitude=0.9",
     "-filter_complex","[1:a]lowpass=f=300,volume=0.7[bf];[0:a][bf]amix=inputs=2:normalize=0,volume=2.8",
     "-ar","48000", f"{D}/boom.wav"])

# Pop: UI tick
run(["ffmpeg","-y","-v","error","-f","lavfi","-i",
     "aevalsrc=exp(-t*90)*sin(2*PI*880*t):d=0.12:s=48000","-volume","2.0","-ar","48000", f"{D}/pop.wav"])

# Music bed A: wonder-ambient — stacked detuned sine chord + slow tremolo + air
run(["ffmpeg","-y","-v","error","-f","lavfi","-i",
     "aevalsrc=0.16*sin(2*PI*110*t)+0.13*sin(2*PI*164.8*t)+0.11*sin(2*PI*220*t)+0.08*sin(2*PI*329.6*t)+0.05*sin(2*PI*440*t):d=120:s=48000",
     "-f","lavfi","-i","anoisesrc=color=pink:duration=120:amplitude=0.04",
     "-filter_complex","[0:a]tremolo=f=0.11:d=0.35,lowpass=f=1800[a];[1:a]highpass=f=4000[air];[a][air]amix=inputs=2:normalize=0,afade=t=in:st=0:d=3,afade=t=out:st=116:d=4",
     "-ar","48000", f"{D}/bed_wonder.wav"])

# Music bed B: dark-ops — steady low drone ONLY. v2.2: removed 0.5 Hz sub-bass pump + 2 Hz tick ("dig dig dig" complaint)
run(["ffmpeg","-y","-v","error","-f","lavfi","-i",
     "aevalsrc=0.10*sin(2*PI*55*t)+0.08*sin(2*PI*82.4*t)+0.05*sin(2*PI*110*t)+0.03*sin(2*PI*164.8*t):d=120:s=48000",
     "-filter_complex","[0:a]tremolo=f=0.06:d=0.15,lowpass=f=500,afade=t=in:st=0:d=3,afade=t=out:st=116:d=4[a]",
     "-map","[a]","-ar","48000", f"{D}/bed_dark.wav"])

for f in sorted(os.listdir(D)):
    p = os.path.join(D, f)
    d = subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=nw=1:nk=1",p],
                       capture_output=True, text=True).stdout.strip()
    print(f, os.path.getsize(p)//1024, "KB", d, "s")
