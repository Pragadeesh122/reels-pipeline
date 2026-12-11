# Reel Production System v2 — from prototype to pipeline

Grounded in live research (Nov 20, 2026): LTX official prompt/camera/multi-shot guides,
Instagram/Mosseri ranking signals (watch time, likes/reach, sends/reach), short-form
retention editing guides, EBU R128 loudness recipes, AI-video grading workflows, CC0 SFX
libraries, and a fresh inventory of our own LiteLLM gateway (15 models).

Current state (v1) = working prototype: scripts drafted by me, qwen-image keyframes,
ltx-lab i2v clips, TTS VO, ffmpeg xfade+amix. v2 keeps every asset we already know
works (duration-matched renders, ping-pong fill, Maya Tamil VO, resumable scheduler)
and upgrades the six dimensions below.

---

## 0. Gateway inventory we should be using (verified via /v1/models)

| Model | Role in v2 |
|---|---|
| `qwen38-27b` | **Script writer** — we've been writing scripts ourselves; use the on-gateway LLM with a structured brief instead |
| `qwen38-27b-judge` | **Critic** — hook scoring, script QA, best-of-N visual selection |
| `qwen-image` | keyframes (b64 inline, keep) |
| `ltx-lab` | i2v clips (bigger prompts available — see §3) |
| `maya2`, `mithi` | multilingual narration (Tamil proven: Anirban/charvi) |
| `kokoro` | English VO (am_michael / af_heart) |
| `haru` | UNKNOWN — probe before next batch (TTS 500'd; try other endpoints) |

## 1. Script — the biggest lever (research: algorithm + structure)

What the research says:
- Ranking is watch time + likes/reach + **sends/reach** (Mosseri, Jan 2025). Completion
  >50% is the practical bar; 30–90 s is the sweet window; loops/rewatches count.
- Structure that survives the scroll: **hook ≤ 3 s** (open mid-action / contradiction /
  direct question — never "on a day like this…" scene-setting), one idea per reel,
  **re-hook at 7–10 s**, pattern interrupt every 10–15 s, **loop ending** (last line
  grammatically feeds the first).
- ABT arc for explainers: AND (status quo) → BUT (twist/gap) → THEREFORE (payoff).
  Open loops: answer the previous question while opening the next.
- Write for the ear (TTS research): 13–20 word sentences, commas for short pauses,
  new sentence (not ellipsis chains) for long gaps, deliberate punctuation = free pacing.

v2 changes:
1. **Writer→critic loop on-gateway**: brief JSON → qwen38-27b writes 3 hook variants +
   ABT body (with per-line `secs` budget and `sfx` cue column) → judge model scores
   hooks (contradiction? open loop? concrete noun?) and picks; regenerate if judge <7/10.
2. Cold-open rule: line 1 must contain the most shocking noun/number, ≤ 3.5 s.
   Move scene-setting to line 2.
3. Fact-check pass stays (web_search before render — memory is wrong often).
4. Loop script: final line ends so it flows into line 1 ("…and that is why, on the
   night of…" → "September 1, 1859…").

## 2. Narration

Research: loudness must be normalized (-14 LUFS / TP −1.5 for social platforms);
punctuation drives TTS pacing; breath pauses before reveals.

v2 changes:
1. **Per-sentence VO assembly**: render sentence-wise, concat with controlled
   0.25–0.4 s gaps → gives us beat-grid timing (cuts/SFX can land exactly on sentence
   starts) instead of one blob per shot.
2. **Audio mastering chain** (exact, ffmpeg): per-line `acompressor=threshold=-21dB:
   ratio=3:attack=15:release=250:makeup=3` → 2 kHz presence `equalizer=g=2` → mix →
   **two-pass loudnorm** (measure, then linear-gain pass) on the muxed master.
3. Voice consistency: one voice per reel (v1 alternated two across reels — fine; never
   within a reel). Tamil: maya2/Anirban primary, mithi/charvi alternate.
4. Mispronunciation guard: phonetic respell pass on proper nouns before TTS
   ("Carrington"→check, "Antikythera"→"Anti-kih-THAIR-ah").

## 3. Visuals

Research (LTX official): prompts read left-to-right, weight early tokens —
**7-part order: subject, action, setting, camera, lighting, style, audio**. One camera
move per shot ("shot size + angle + movement + relation to subject + final framing").
Present tense, flowing paragraph, not keyword soup. Multi-shot: 2–4 connected shots in
ONE generation, naming each cut ("a hard cut transitions to…", re-establishing framing).
**First+last-frame conditioning pins start AND end of a clip** → make shot N's end frame
match shot N+1's start = invisible match-cuts. Write the audio into the prompt (LTX-2.5
generates synced ambient sound — we currently discard clip audio with `-an`).
Image research: style anchoring — identical style/lighting/palette clause across every
keyframe of a reel; generate 3–5 candidates, pick best; on-screen text unreliable →
titles/poster elements added in post.

v2 changes:
1. **Style anchor string per reel** (one paragraph of palette+light+medium), appended
   verbatim to every keyframe and video prompt → the batch looks like one film.
2. **Best-of-3 keyframes** with `qwen38-27b-judge` scoring (prompt adherence, anatomy,
   text garbling) instead of first-take + manual eyeball.
3. **Probe last-frame support** on ltx-lab `/v1/videos` (`last_frame`/`last_frame_uri`);
   if present → match-cut chain between shots; if not → extract clip end-frame and use
   as next clip's i2v reference (free match-cut, already in our capability set).
4. **Keep clip audio**: probe whether our ltx-lab returns an audio track; if yes, mix
   ambient at −18 dB under VO (research says AI ambience is a huge, under-used win).
5. Multi-shot prompts for 8–10 s clips: 2 beats in one generation = fewer seams.
6. Per-reel **grade pass** (research: one grade across the series unifies AI clips):
   `eq=contrast=1.06:saturation=1.08,vignette=PI/5,noise=alls=12:allf=t,unsharp=3:3:0.5`
   — grain must be temporal (`allf=t`), applied last, kills the "plastic AI" look.

## 4. Transitions

Research: cut every 2–4 s in first half; change something on screen ≤ every ~3 s of
narration attention; music lands on frame 1, not late; risers end 1–2 frames BEFORE
the cut, impacts ON it.

v2 changes:
1. Keep 0.4 s xfade + duration-matched renders + ping-pong (solved the seam complaint).
2. **Shot changes on sentence boundaries** — with per-sentence VO (§2.1) the cut grid
   is already computed; snap every xfade to a sentence start.
3. **Punch-in on holds**: any segment > 6 s gets a slow 104% zoom-punch mid-segment
   (cheap ffmpeg `zoompan`, counts as the research's "pattern interrupt").
4. SFX grammar from the SFX research: `whoosh` on every cut (loudest point aligned to
   cut), `riser` ending on reveals, `impact` on hook payoff, `pop` on any overlay.
   Stock a CC0 pack (videoeditingsfx.com / rastcreative 40-pack / cinematicsfx.com,
   all CC0/CC-BY, Content-ID-safe) in `assets/sfx/` once; reference by cue name from
   the script JSON.

## 5. Flow / edit rhythm

1. Hook visual must be **motion on frame 1** (v1 opens are fine but start static-ish;
   rule: first clip = highest-motion prompt, or start mid-xfade with VO cold-open).
2. Re-hook at 7–10 s: script line 3 is reserved for a twist/question (writer rule).
3. Tighten VO pads: current +1.1 s per shot → +0.6 s with per-sentence timing (dead
   air is the retention killer; cuts every pause >0.3 s).
4. Loop-tail: final 1 s audio duck + visual pullback into the first frame's palette.

## 6. Music bed (new)

- No music model on gateway (verified 15-model list) → CC0 licensed library in
  `assets/music/` (2–3 moods: cinematic-drone, retro-spy, wonder-ambient).
- Sidechain duck (exact chain, verified ffmpeg recipe):
  `[music][vox_sc]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=500:makeup=1[duck]`
  → `amix` with VO → loudnorm LAST on the mux (never on stems).
- Music starts on frame 0 (research: audio lands with the first visible frame).

## 7. QA gates (automated before delivery)

| Gate | Tool | Pass |
|---|---|---|
| Hook strength | judge model score | ≥7/10 |
| LUFS | `ebur128` on master | −14 ±1, TP ≤ −1.5 |
| Silence holes | `silencedetect=-45dB:d=1.2` | none mid-reel |
| Seam check | frame-diff at cut points | no snap-back |
| Visuals | vision contact-sheet, ≥3 frames incl. LAST shot (v1 trap: montage missed final shot) | on-theme, no garble |
| Durations | ffprobe vs script budget | ±15% |
| Language QA (Tamil etc.) | proofread script file BEFORE TTS (mixed-script chars = garbage audio) | clean |

## 8. Architecture (the "proper system" part)

Staged, resumable, config-driven — one `reel_manifest.json` per reel:

```
brief.json → script.json (lines[]: text, secs, sfx, cam, vo_gap)
  → keyframes/(best-of-3 + judge pick)
  → clips/(i2v duration-matched, style anchor, audio-prompt, match-cut chain)
  → vo/(per-sentence mp3s)
  → edit/(xfade grid on sentence starts, punch-ins, grade, grain)
  → mix/(SFX + ducked music + VO → loudnorm master)
  → qa/(gates table) → deliver/(tarball + serve)
```

Each stage idempotent, state per stage (v1 lesson: never re-render finished work;
keep job IDs even on fallback). All prompts carry the reel's style anchor. Language
variants = translate script.json → re-render vo/ + edit/ only (v1 Tamil pass proved this).

## Priority order (impact ÷ effort)

1. **Script writer/critic + hook rules** — pure prompt work, biggest algorithm impact
2. **Loudnorm + music duck + SFX pack** — audio polish, one ffmpeg chain + one download
3. **Per-sentence VO + cut-grid** — flow/rhythm, medium refactor of the builder
4. **Style anchor + best-of-3 keyframes (judge pick)** — visual consistency
5. **Match-cut chain + keep clip ambient audio** — needs a probe of ltx-lab params
6. **Grade+grain series pass** — one filter chain in the builder

## Source list
- ltx.io/blog: ai-video-prompt-guide, camera-motion, scene-coherence (2026)
- asendify.co short-form retention editing (+ TikTok creative best practices, Google ABCDs cited therein)
- usefastlane.ai / clyper.io / creatorflow.so — Reels algorithm 2026 (Mosseri signals)
- ffmpeg-micro.com ducking, dev.to two-pass loudnorm, github audio-edit skill recipes
- openmicrodrama.com / neurocartel.com / omnilabs.studio — AI-video grade+grain
- videoeditingsfx.com, rastcreative.com, cinematicsfx.com — CC0 SFX
- assemblyai.com / dev.to TTS-naturalness, bland.com SSML guides
- zsky.ai / artarch.ai / runway.com — image prompt structure & consistency
