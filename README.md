# Reels Generation Pipeline (v2.2)

End-to-end generator for 45-55 s vertical reels (1080x1920, 30 fps, -14 LUFS).
Scripts -> fact-checked via live search -> per-sentence TTS -> style-anchored
keyframes (qwen-image) -> image-to-video clips (LTX) -> continuation renders
for any footage shortfall -> ffmpeg edit: xfade cuts, graded segments, VO +
synth SFX + ducked music bed -> two-pass loudnorm master.

## Hard rules (learned the hard way)
- Clip audio is ALWAYS stripped (`-an`). AI ambience from LTX clips = random
  bird/wind noise that changes at every cut. Atmosphere comes only from the
  continuous music bed.
- No ping-pong / reverse fill. Short footage gets a genuine continuation clip
  (`cont_sched.py`: last frame -> i2v continuation), else a brief last-frame freeze.
- Music beds must have no subsonic pump/tick layers ("dig dig dig"). Verify with
  envelope autocorrelation QA before shipping.
- LTX i2v conditioning image must be <= 64 KB base64; qwen-image returns PNG bytes
  under .jpg names -> force mjpeg and verify-and-shrink.
- Video renders: concurrency 2, auto-requeue up to 4 attempts (GPU OOMs instead
  of queueing under load).

## Usage
```
export LITELLM_API_KEY=***            # or a .litellm_key file next to scripts
python3 v2_sched.py kf        # stage A: keyframes
python3 v2_sched.py vo        # stage B: per-sentence TTS
python3 v2_sched.py render    # stage C: i2v clips
python3 cont_sched.py         # stage C+: continuation clips where footage < narration
python3 audit_fill.py         # QA: re-check shortfall before build
python3 v2_sched.py build     # stage D: segments + xfade + mix
python3 final_audio.py        # two-pass loudnorm master
```
Config: `config/reels.example.json` - 10 reels x 5 shots; each shot: kind (i/v),
prompt `p`, narration lines `n`, `sfx` cue; reel: id/title/voice/style anchor.

## Backend endpoints (LiteLLM gateway)
- `POST /v1/images/generations {model:"qwen-image"}` -> b64_json
- `POST /v1/videos {model:"ltx-lab", prompt, seconds<=10, size:"704x1280", image_url?}` -> poll `/v1/videos/{id}` -> `/{id}/content`
- `POST /v1/audio/speech {model:"kokoro", voice, input}` -> mp3 (maya2/mithi for Tamil)

See docs/REELS_SYSTEM_v2.md for the full design rationale.
