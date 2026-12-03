#!/usr/bin/env python3.13
"""
make_short.py - "In this town..." voxel storytime short, rendered in Blender (bpy) + Pillow + ffmpeg.

    python3.13 make_short.py --test     # 1 frame per scene at 540x960 -> test_frames/
    python3.13 make_short.py            # full render -> shadow_town.mp4
    python3.13 make_short.py --only 3,4 # re-render only those scenes' frames, then rebuild the video

New story: edit OUTPUT and SCENES below.  Each scene picks a Blender shot from SHOTS in blender_town.py
(add new shot functions there for new places / actions).
"""
# =====================================================================
#  STORY - EDIT ME
# =====================================================================
OUTPUT = "shadow_town.mp4"
VOICE = "en-US-GuyNeural"         # used when there is no voice.mp3 in this folder
SPEED = 1.35                      # CapCut-style speed-up WITH pitch going up
PAD = 0.8                         # pause after each line
RENDER_SIZE = (720, 1280)         # Blender render size (upscaled to 1080x1920, captions drawn at full size)
SAMPLES = 3                       # EEVEE samples per frame
WORKERS = 2                       # Blender processes rendering in parallel

# say      = narration line ("" = no narration)
# shot     = Blender shot (see SHOTS in blender_town.py);  split=[top, bottom] = split-screen of two shots
# cues     = named moments the shot uses: a spoken word, "word+0.3", "start", "end+0.5" or seconds
# sfx      = (sound, cue)   sounds: sparkle knead whistle woof ching dong crickets ring steps door boing whoosh
#            plop ding shake flour squeak bloop bell tada
# lead     = seconds of action before the narration starts      extra = seconds added after the line
# fade_out = fade to black at the end of the scene               end_card = text on black (no shot)
SCENES = [
    dict(say="In this town, your shadow gets a job.", shot="street", extra=2.4),
    dict(say="The day you turn twelve, your shadow peels off the ground and goes to work.", shot="birthday",
         cues=dict(peel="peels-0.1", standing="ground+0.3"), sfx=[("sparkle", "peels")], extra=2.6, preview="end+0.6"),
    dict(say="Mine got hired at the bakery.", shot="bakery", sfx=[("knead", "start")], extra=2.4),
    dict(say="My best friend's shadow is a crossing guard. Even dogs' shadows deliver the mail.", shot="crossing_dog",
         cues=dict(cut="even-0.2"), sfx=[("whistle", "crossing"), ("woof", "dogs"), ("woof", "mail")], extra=2.2,
         preview="crossing"),
    dict(say="Every Friday they bring home a paycheck. That's how families here pay rent.", shot="bank",
         cues=dict(paycheck="paycheck"), sfx=[("ching", "paycheck")], extra=2.2, preview="end"),
    dict(say="There's only one rule. Your shadow has to be home by sunset.", shot="sunset",
         sfx=[("dong", "rule"), ("dong", "sunset")], extra=2.8, preview="end"),
    dict(say="But last Friday... mine didn't come home.", shot="night", cues=dict(look="didn't"),
         sfx=[("crickets", "start")], extra=3.2, preview="end+1.0"),
    dict(say="The next morning, the bakery called. They said I already showed up for my shift.", shot="phone",
         cues=dict(stop="they"), sfx=[("ring", "start")], extra=1.6, preview=1.0),
    dict(say="So I ran there as fast as I could.", shot="run", sfx=[("steps", "start")], extra=2.8, preview="fast"),
    dict(say="My shadow was wearing my hoodie. And everyone was calling him Milo.", shot="window",
         cues=dict(milo="milo"), sfx=[("bell", "start")], extra=2.4, preview="calling"),
    dict(say="When he saw me, he ran.", shot="chase", cues=dict(saw="saw", ran="ran", cut="ran+1.7"),
         sfx=[("door", "start"), ("boing", "saw+0.1"), ("whoosh", "ran+0.1"), ("steps", "ran+1.7")], extra=5.0,
         preview="ran-0.1"),
    dict(say="I finally caught him at the pond. But he wasn't trying to steal my life.", shot="pond",
         cues=dict(sit="pond"), sfx=[("plop", "caught"), ("plop", "life")], extra=2.6, preview="steal"),
    dict(say="He just wanted one day off. He'd worked every single day since I turned twelve.", shot="point",
         cues=dict(kids="just", self="he'd"), extra=2.4, preview="off"),
    dict(say="So we made a deal.", shot="deal", lead=1.6, cues=dict(smile="deal-0.3", shake="deal+0.2"),
         sfx=[("ding", "deal-0.3"), ("shake", "deal+0.2")], extra=3.4, preview="end+0.8"),
    dict(say="Now on Saturdays, I work at the bakery. And my shadow gets to be a kid.", split=["flour", "swing"],
         sfx=[("flour", "start"), ("squeak", "start")], extra=3.0, preview="bakery"),
    dict(say="And he always makes it home by sunset.", shot="home", cues=dict(six="sunset"),
         sfx=[("dong", "sunset")], extra=3.0, preview="end+0.4"),
    dict(say="Well... almost always.", shot="finale", cues=dict(peek="well", wink="always"),
         sfx=[("bloop", "well"), ("bloop", "well+0.3"), ("bloop", "well+0.6"), ("ding", "always+0.3")],
         extra=4.0, fade_out=0.9, preview="always+0.6"),
    dict(say="", end_card="THE END", seconds=3.2, sfx=[("tada", 0.1)]),
]

# =====================================================================
import asyncio  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
import wave  # noqa: E402

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
W, H, FPS, SR = 1080, 1920, 30, 44100
CACHE = os.path.join(HERE, ".cache")
FRAMES = os.path.join(HERE, "frames")
TEST_DIR = os.path.join(HERE, "test_frames")
TEX = os.path.join(CACHE, "tex")
FONT = os.path.join(HERE, "fonts", "Fredoka-Bold.woff")
LIME = (200, 240, 60)                       # #c8f03c
CAP_Y = 1150                                # captions a bit below the middle
PY = sys.executable


def font(size):
    return ImageFont.truetype(FONT, size)


# =====================================================================  voice
def speed_up(src, dst):
    """1.35x faster AND higher, like CapCut speed with pitch on."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-af",
                    f"aresample={SR},asetrate={SR}*{SPEED},aresample={SR}", "-ac", "1", dst], check=True)


def read_wav(path):
    with wave.open(path) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


def tts_scene(text):
    import edge_tts
    os.makedirs(CACHE, exist_ok=True)
    key = hashlib.md5(f"{VOICE}|{SPEED}|{text}".encode()).hexdigest()[:14]
    mp3, js, wav = (os.path.join(CACHE, key + e) for e in (".mp3", ".json", ".wav"))
    if not (os.path.exists(js) and os.path.exists(wav)):
        async def go():
            kw = {}
            proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
            if proxy:
                kw["proxy"] = proxy
            com = edge_tts.Communicate(text, VOICE, boundary="WordBoundary", **kw)
            marks = []
            with open(mp3, "wb") as fh:
                async for ch in com.stream():
                    if ch["type"] == "audio":
                        fh.write(ch["data"])
                    elif ch["type"] == "WordBoundary":
                        marks.append((ch["offset"] / 1e7, (ch["offset"] + ch["duration"]) / 1e7, ch["text"]))
            return marks
        marks = asyncio.run(go())
        speed_up(mp3, wav)
        json.dump(marks, open(js, "w"))
    marks = json.load(open(js))
    audio = read_wav(wav)
    return trim(audio, [(a / SPEED, b / SPEED, w) for a, b, w in marks])


def trim(audio, words):
    loud = np.where(np.abs(audio) > 0.02)[0]
    s0 = max(0, loud[0] - int(0.03 * SR)) if len(loud) else 0
    e1 = min(len(audio), loud[-1] + int(0.08 * SR)) if len(loud) else len(audio)
    sh = s0 / SR
    return audio[s0:e1], [(max(0, a - sh), max(0, b - sh), w) for a, b, w in words]


def voice_from_file(path):
    """voice.mp3: speed it up, transcribe with whisper word timestamps, split by scene lines."""
    wav = os.path.join(CACHE, "voice_fast.wav")
    os.makedirs(CACHE, exist_ok=True)
    speed_up(path, wav)
    try:
        import whisper
    except ImportError:
        sys.exit("voice.mp3 found: install openai-whisper first  (python3.13 -m pip install openai-whisper)")
    res = whisper.load_model("base").transcribe(wav, word_timestamps=True)
    stream = [(w["start"], w["end"], w["word"].strip()) for seg in res["segments"] for w in seg["words"]]
    audio = read_wav(wav)
    out, i = [], 0
    for s in SCENES:
        toks = s["say"].split()
        ws = stream[i:i + len(toks)]
        i += len(toks)
        if not ws:
            out.append((np.zeros(1, np.float32), []))
            continue
        a0 = ws[0][0] - 0.05
        a1 = (stream[i][0] - 0.05) if i < len(stream) else len(audio) / SR
        seg = audio[int(max(0, a0) * SR):int(a1 * SR)]
        out.append(trim(seg, [(a - a0, b - a0, toks[j] if j < len(toks) else w) for j, (a, b, w) in enumerate(ws)]))
    return out


def align(text, words, dur):
    """Map the TTS word boundaries onto the line's own words (keeps punctuation)."""
    toks = text.split()
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())  # noqa: E731
    times, j = [None] * len(toks), 0
    for a, b, w in words:
        for k in range(j, min(j + 4, len(toks))):
            if norm(toks[k]).startswith(norm(w)) or norm(w).startswith(norm(toks[k])):
                times[k] = (a, b)
                j = k + 1
                break
    for k in range(len(toks)):                  # fill gaps by interpolation
        if times[k] is None:
            prev = times[k - 1][1] if k and times[k - 1] else 0.0
            nxt = next((times[m][0] for m in range(k + 1, len(toks)) if times[m]), dur)
            times[k] = (prev, prev + (nxt - prev) / 2)
    return [(a, b, t) for (a, b), t in zip(times, toks)]


# =====================================================================  timing
class Scene:
    def __init__(self, idx, cfg, audio, words):
        self.idx, self.cfg, self.audio = idx, cfg, audio
        self.lead = cfg.get("lead", 0.0)
        if cfg["say"]:
            vlen = len(audio) / SR
            self.words = [(a + self.lead, b + self.lead, w) for a, b, w in align(cfg["say"], words, vlen)]
            self.voice_end = self.lead + vlen
            self.n = int(round((self.voice_end + PAD + cfg.get("extra", 0)) * FPS))
        else:
            self.words, self.voice_end = [], 0.0
            self.n = int(round(cfg.get("seconds", 2.0) * FPS))
        self.dur = self.n / FPS
        self.shots = cfg.get("split") or ([cfg["shot"]] if cfg.get("shot") else [])

    def cue(self, spec, default=0.0):
        if spec is None:
            return default
        if isinstance(spec, (int, float)):
            return float(spec)
        m = re.match(r"^(.*?)([+-]\d+(?:\.\d+)?)?$", spec)
        base, off = m.group(1), float(m.group(2) or 0)
        if base == "start":
            return off
        if base == "end":
            return self.voice_end + off
        key = re.sub(r"[^a-z0-9']", "", base.lower())
        for a, b, w in self.words:
            if re.sub(r"[^a-z0-9']", "", w.lower()) == key:
                return a + off
        print(f"  warning: cue '{spec}' not found in scene {self.idx + 1}")
        return default + off

    def frame(self, spec, default=0.0):
        return max(1, min(self.n, int(round(self.cue(spec, default) * FPS)) + 1))


def build_scenes():
    print("Narration ...")
    vf = os.path.join(HERE, "voice.mp3")
    if os.path.exists(vf):
        print("  using voice.mp3 (sped up 1.35x with pitch)")
        pieces = voice_from_file(vf)
    else:
        pieces = [tts_scene(s["say"]) if s["say"] else (np.zeros(1, np.float32), []) for s in SCENES]
    scenes, t = [], 0.0
    for i, (s, (a, w)) in enumerate(zip(SCENES, pieces)):
        sc = Scene(i, s, a, w)
        sc.start = t
        t += sc.dur
        scenes.append(sc)
        print(f"  scene {i + 1:2d}: {sc.dur:5.2f}s  {s['say'][:60] or s.get('end_card', '')}")
    print(f"Total length: {t:.2f}s")
    return scenes


# =====================================================================  textures for Blender
DARK = (25, 20, 30, 255)
BROW = (75, 45, 25, 255)
MOUTH = (70, 25, 35, 255)


def big_eyes(d, look=(0, 0), size=1.0):
    for ex in (150, 362):
        w, h = 52 * size, 70 * size
        d.rounded_rectangle((ex - w, 235 - h, ex + w, 235 + h), radius=int(46 * size), fill=DARK)
        hx, hy = ex - 22 + look[0], 196 + look[1]
        d.ellipse((hx - 17, hy - 17, hx + 17, hy + 17), fill=(255, 255, 255, 255))
        d.ellipse((hx + 30, hy + 52, hx + 42, hy + 64), fill=(255, 255, 255, 255))


def make_textures():
    os.makedirs(TEX, exist_ok=True)
    S = 512

    def canvas():
        im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        for cx in (90, 422):
            d.ellipse((cx - 44, 318, cx + 44, 360), fill=(255, 130, 140, 150))
        return im, d
    # townspeople
    im, d = canvas()
    for ex in (150, 362):
        d.rounded_rectangle((ex - 42, 170, ex + 42, 290), radius=36, fill=DARK)
        d.ellipse((ex - 22, 186, ex + 4, 212), fill=(255, 255, 255, 255))
    d.arc((186, 280, 326, 390), 20, 160, fill=MOUTH, width=18)
    im.save(os.path.join(TEX, "face_happy.png"))
    # Milo: big expressive eyes
    for kind in ("m_happy", "m_confused", "m_shock", "m_think", "m_sad", "m_flour", "m_determined"):
        im, d = canvas()
        if kind in ("m_happy", "m_flour"):
            big_eyes(d)
            d.arc((92, 120, 208, 170), 200, 340, fill=BROW, width=14)
            d.arc((304, 120, 420, 170), 200, 340, fill=BROW, width=14)
            d.pieslice((196, 300, 316, 410), 0, 180, fill=MOUTH)
            d.ellipse((226, 360, 286, 404), fill=(240, 110, 130, 255))
        elif kind == "m_confused":
            big_eyes(d, look=(4, 30))
            d.arc((96, 92, 204, 152), 200, 340, fill=BROW, width=14)
            d.line((310, 150, 414, 140), fill=BROW, width=14)
            d.ellipse((236, 336, 280, 384), fill=MOUTH)
        elif kind == "m_shock":
            big_eyes(d, size=1.18)
            d.arc((88, 70, 212, 130), 200, 340, fill=BROW, width=14)
            d.arc((300, 70, 424, 130), 200, 340, fill=BROW, width=14)
            d.ellipse((222, 326, 290, 420), fill=MOUTH)
        elif kind == "m_think":
            big_eyes(d, look=(28, -6))
            d.line((98, 128, 200, 112), fill=BROW, width=14)
            d.line((312, 150, 414, 150), fill=BROW, width=14)
            d.line((226, 366, 296, 352), fill=MOUTH, width=14)
        elif kind == "m_sad":
            big_eyes(d, look=(0, 22), size=0.95)
            d.line((100, 140, 198, 116), fill=BROW, width=14)
            d.line((314, 116, 412, 140), fill=BROW, width=14)
            d.arc((210, 350, 302, 410), 200, 340, fill=MOUTH, width=14)
        elif kind == "m_determined":
            big_eyes(d, size=0.92)
            d.line((100, 116, 198, 146), fill=BROW, width=16)
            d.line((314, 146, 412, 116), fill=BROW, width=16)
            d.line((214, 362, 298, 362), fill=MOUTH, width=14)
        if kind == "m_flour":                                   # flour all over his face
            for box in ((40, 280, 170, 372), (330, 70, 470, 150), (228, 420, 290, 470), (390, 300, 480, 380),
                        (60, 40, 140, 100)):
                d.ellipse(box, fill=(255, 255, 255, 235))
        im.save(os.path.join(TEX, f"face_{kind}.png"))
    # phone screen: incoming call from the bakery
    im = Image.new("RGBA", (400, 800), (40, 160, 120, 255))
    d = ImageDraw.Draw(im)
    for y in range(800):
        c = int(40 + 50 * y / 800)
        d.line((0, y, 400, y), fill=(230, 120 + c // 2, 90 + c, 255))
    d.ellipse((130, 130, 270, 270), fill=(255, 240, 210, 255))
    d.text((200, 200), "R&S", font=font(48), fill=(190, 80, 60), anchor="mm")
    d.text((200, 330), "RISE & SHINE", font=font(46), fill=(255, 255, 255), anchor="mm")
    d.text((200, 385), "BAKERY", font=font(46), fill=(255, 255, 255), anchor="mm")
    d.text((200, 445), "calling...", font=font(36), fill=(255, 245, 235), anchor="mm")
    d.ellipse((60, 600, 160, 700), fill=(230, 60, 70, 255))
    d.ellipse((240, 600, 340, 700), fill=(70, 210, 90, 255))
    im.save(os.path.join(TEX, "phone.png"))


def write_plan(scenes):
    plan = dict(frames_dir=FRAMES, test_dir=TEST_DIR, tex_dir=TEX, render_size=list(RENDER_SIZE), samples=SAMPLES,
                scenes=[])
    for sc in scenes:
        if not sc.shots:
            continue
        cues = {k: sc.frame(v) for k, v in sc.cfg.get("cues", {}).items()}
        pv = sc.cfg.get("preview")
        plan["scenes"].append(dict(id=sc.idx + 1, shots=sc.shots, frames=sc.n, cues=cues,
                                   preview_frame=sc.frame(pv) if pv is not None else int(sc.n * 0.6)))
    path = os.path.join(CACHE, "plan.json")
    json.dump(plan, open(path, "w"), indent=1)
    return path


def blender(plan, ids=None, test=False):
    """Render with WORKERS Blender processes, each taking a share of the scenes."""
    data = json.load(open(plan))
    todo = [s for s in data["scenes"] if ids is None or s["id"] in ids]
    groups = [[] for _ in range(1 if test else WORKERS)]
    loads = [0] * len(groups)
    for s in sorted(todo, key=lambda s: -s["frames"] * len(s["shots"])):
        g = loads.index(min(loads))
        groups[g].append(s["id"])
        loads[g] += s["frames"] * len(s["shots"])
    procs = []
    for g in groups:
        if not g:
            continue
        cmd = [PY, os.path.join(HERE, "blender_town.py"), plan, "--only", ",".join(map(str, g))]
        if test:
            cmd.append("--test")
        procs.append(subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True))
    import threading

    def pump(p):
        for line in p.stdout:
            if "SCENE_DONE" in line or "Error" in line or "Traceback" in line or line.startswith("  File"):
                print("   ", line.rstrip(), flush=True)
    th = [threading.Thread(target=pump, args=(p,)) for p in procs]
    for t in th:
        t.start()
    for t in th:
        t.join()
    if any(p.wait() != 0 for p in procs):
        sys.exit("Blender step failed")


# =====================================================================  captions + overlays
POP = [0.85, 1.10, 1.04, 1.00]          # 85% -> 110% -> 100% over 4 frames


def outlined(text, size, fill=LIME, stroke=None, shadow=True):
    f = font(size)
    stroke = stroke if stroke is not None else max(6, size // 10)
    bb = f.getbbox(text, stroke_width=stroke)
    pad = stroke + 30
    im = Image.new("RGBA", (bb[2] - bb[0] + 2 * pad, bb[3] - bb[1] + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((pad - bb[0], pad - bb[1]), text, font=f, fill=fill, stroke_width=stroke,
                            stroke_fill=(0, 0, 0))
    if shadow:
        a = im.split()[3].filter(ImageFilter.GaussianBlur(10)).point(lambda v: int(v * 0.6))
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        sh.putalpha(a)
        out = Image.new("RGBA", im.size, (0, 0, 0, 0))
        out.paste(sh, (0, 12), sh)
        out.alpha_composite(im)
        im = out
    return im


def paste_pop(img, sp, cx, cy, k, scales=POP):
    if k < 0:
        return
    if k < len(scales):
        s = scales[k]
        sp = sp.resize((max(1, int(sp.width * s)), max(1, int(sp.height * s))), Image.BILINEAR)
    img.paste(sp, (int(cx - sp.width / 2), int(cy - sp.height / 2)), sp)


def bloom(img, strength=0.55):
    small = img.resize((img.width // 4, img.height // 4), Image.BILINEAR)
    a = np.asarray(small, np.float32)
    br = np.clip(a - 215, 0, None) * 3.0
    g = Image.fromarray(br.clip(0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(6)).resize(img.size,
                                                                                                    Image.BILINEAR)
    out = np.asarray(img, np.float32) + np.asarray(g, np.float32) * strength
    return Image.fromarray(out.clip(0, 255).astype(np.uint8))


class Overlay:
    """Per-scene captions (one word at a time) + end card."""

    def __init__(self, sc):
        self.sc = sc
        self.cache = {}
        self.end = outlined(sc.cfg["end_card"], 190) if sc.cfg.get("end_card") else None

    def word_sprite(self, w):
        w = re.sub(r"[^A-Za-z0-9'?!&]", "", w).upper()
        if w not in self.cache:
            size = 160
            while font(size).getlength(w) > W - 140:
                size -= 6
            self.cache[w] = outlined(w, size)
        return self.cache[w]

    def apply(self, img, f):
        sc, t = self.sc, f / FPS
        if self.end is not None:
            paste_pop(img, self.end, W / 2, H / 2, f - 4, [0.6, 0.85, 1.12, 1.18, 1.06, 1.0])
        cur = None
        for i, (a, b, w) in enumerate(sc.words):
            nxt = sc.words[i + 1][0] if i + 1 < len(sc.words) else b + 0.35
            if a <= t < max(nxt, a + 0.12):
                cur = (i, a, w)
        if cur:
            i, a, w = cur
            paste_pop(img, self.word_sprite(w), W / 2, CAP_Y, f - int(round(a * FPS)))
        return img


# =====================================================================  audio
def synth_audio(scenes, path):
    total = sum(s.dur for s in scenes)
    N = int(total * SR) + SR
    out = np.zeros(N, np.float32)
    rng = np.random.default_rng(5)

    def tt(d):
        return np.arange(int(d * SR)) / SR

    def add(sig, at, gain):
        i = int(at * SR)
        j = min(N, i + len(sig))
        if 0 <= i < N:
            out[i:j] += gain * sig[:j - i].astype(np.float32)

    def env(x, a=0.005, d=8.0):
        return np.minimum(1, x / a) * np.exp(-x * d)

    def sweep(f0, f1, d, decay=10.0, a=0.003):
        x = tt(d)
        f = f0 + (f1 - f0) * x / d
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * env(x, a, decay)

    def noise(d, smooth=8):
        n = rng.standard_normal(int(d * SR))
        k = np.ones(smooth) / smooth
        return np.convolve(n, k, mode="same")

    def pop():
        x = tt(0.12)
        f = 900 * np.exp(-x * 18) + 260
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * env(x, 0.002, 30)

    def sparkle():
        s = np.zeros(int(1.0 * SR))
        for k, f in enumerate((1760, 2349, 2637, 3136, 3520)):
            x = tt(0.5)
            i = int(k * 0.09 * SR)
            s[i:i + len(x)] += np.sin(2 * np.pi * f * x) * env(x, 0.003, 9)
        return s

    def squish():
        x = tt(0.18)
        f = 180 + 120 * np.exp(-x * 20)
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * env(x, 0.01, 18)

    def whistle():
        s = np.zeros(int(0.7 * SR))
        for k in range(2):
            x = tt(0.22)
            i = int(k * 0.32 * SR)
            f = 2300 + 90 * np.sin(2 * np.pi * 30 * x)
            s[i:i + len(x)] += np.sin(2 * np.pi * np.cumsum(f) / SR) * np.minimum(1, x / 0.02) * np.minimum(1, (0.22 - x) / 0.03)
        return s

    def woof():
        x = tt(0.22)
        f = 420 * np.exp(-x * 5) + 160
        ph = 2 * np.pi * np.cumsum(f) / SR
        return (np.sign(np.sin(ph)) * 0.4 + np.sin(ph)) * env(x, 0.01, 14) * 0.6

    def ching():
        x = tt(1.0)
        return (np.sin(2 * np.pi * 2637 * x) + 0.6 * np.sin(2 * np.pi * 3951 * x) + 0.3 * np.sin(2 * np.pi * 5274 * x)) \
            * env(x, 0.002, 5)

    def dong():
        x = tt(2.2)
        return (np.sin(2 * np.pi * 262 * x) + 0.5 * np.sin(2 * np.pi * 524 * x) + 0.3 * np.sin(2 * np.pi * 787 * x)) \
            * env(x, 0.004, 1.8)

    def ding():
        x = tt(1.4)
        return (np.sin(2 * np.pi * 1318 * x) + 0.4 * np.sin(2 * np.pi * 2637 * x)) * env(x, 0.003, 3.0)

    def crickets(d):
        x = tt(d)
        chirp = (np.sin(2 * np.pi * 4400 * x) * (np.sin(2 * np.pi * 28 * x) > 0)) * ((x % 0.9) < 0.18)
        return chirp * np.minimum(1, x / 0.5)

    def ring(d):
        x = tt(d)
        on = ((x % 1.2) < 0.5) * ((x % 0.1) < 0.05)
        return (np.sin(2 * np.pi * 880 * x) + np.sin(2 * np.pi * 1320 * x)) * 0.5 * on

    def steps(d, period=0.17):
        s = np.zeros(int(d * SR) + SR)
        for k, at in enumerate(np.arange(0, d, period)):
            x = tt(0.08)
            th = np.sin(2 * np.pi * (110 if k % 2 else 90) * x) * env(x, 0.002, 45) + noise(0.08, 20) * env(x, 0.001, 60) * 0.5
            i = int(at * SR)
            s[i:i + len(x)] += th
        return s

    def door():
        x = tt(0.35)
        bang = np.sin(2 * np.pi * 70 * x) * env(x, 0.002, 12) + noise(0.35, 6) * env(x, 0.001, 25) * 0.7
        cr = sweep(420, 260, 0.3, 6) * 0.25
        s = np.zeros(int(0.7 * SR))
        s[:len(bang)] += bang
        s[int(0.12 * SR):int(0.12 * SR) + len(cr)] += cr
        return s

    def boing():
        x = tt(0.55)
        f = 260 + 160 * np.sin(2 * np.pi * 11 * x) * np.exp(-x * 4) + 120 * x
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * env(x, 0.004, 4)

    def whoosh():
        d = 0.5
        x = tt(d)
        return noise(d, 30) * np.sin(np.pi * x / d) ** 2 * 3.0

    def plop():
        return sweep(900, 240, 0.13, 22)

    def bloop():
        return sweep(300, 760, 0.1, 18)

    def flour(d):
        s = np.zeros(int(d * SR) + SR)
        for at in np.arange(0.1, d, 0.42):
            x = tt(0.25)
            p = noise(0.25, 40) * env(x, 0.02, 12) * 2.5
            i = int((at + rng.uniform(0, 0.1)) * SR)
            s[i:i + len(p)] += p
        return s

    def squeak(d, period=64 / 30):
        s = np.zeros(int(d * SR) + SR)
        for at in np.arange(0.3, d, period / 2):
            q = sweep(1500, 1850, 0.14, 12, 0.02) * 0.6
            i = int(at * SR)
            s[i:i + len(q)] += q
        return s

    def bell():
        return ding() + np.concatenate([np.zeros(int(0.16 * SR)), ding()])[:int(1.4 * SR)]

    def tada():
        s = np.zeros(int(1.4 * SR))
        for k, f in enumerate((523, 659, 784, 1047)):
            x = tt(0.9)
            i = int(k * 0.08 * SR)
            s[i:i + len(x)] += (np.sin(2 * np.pi * f * x) + 0.3 * np.sin(2 * np.pi * 2 * f * x)) * env(x, 0.004, 4)
        return s

    for sc in scenes:
        add(pop(), sc.start, 0.22)
        for typ, spec in sc.cfg.get("sfx", []):
            at = sc.start + sc.cue(spec)
            left = sc.start + sc.dur - at
            if typ == "sparkle":
                add(sparkle(), at, 0.10)
            elif typ == "knead":
                for k in np.arange(0.1, sc.dur - 0.2, 0.53):
                    add(squish(), sc.start + k, 0.12)
            elif typ == "whistle":
                add(whistle(), at, 0.07)
            elif typ == "woof":
                add(woof(), at, 0.14)
            elif typ == "ching":
                add(ching(), at, 0.09)
            elif typ == "dong":
                add(dong(), at, 0.16)
            elif typ == "ding":
                add(ding(), at, 0.08)
            elif typ == "crickets":
                add(crickets(left), at, 0.025)
            elif typ == "ring":
                stop = sc.cue(sc.cfg.get("cues", {}).get("stop", "end"))
                add(ring(max(0.5, stop - sc.cue(spec) - 0.05)), at, 0.08)
            elif typ == "steps":
                add(steps(left - 0.6), at, 0.16)
            elif typ == "door":
                add(door(), at, 0.3)
            elif typ == "boing":
                add(boing(), at, 0.12)
            elif typ == "whoosh":
                add(whoosh(), at, 0.08)
            elif typ in ("plop", "shake"):
                add(plop() if typ == "plop" else pop(), at, 0.14)
            elif typ == "bloop":
                add(bloop(), at, 0.12)
            elif typ == "flour":
                add(flour(left), at, 0.05)
            elif typ == "squeak":
                add(squeak(left), at, 0.03)
            elif typ == "bell":
                add(bell(), at, 0.06)
            elif typ == "tada":
                add(tada(), at, 0.14)
        i = int((sc.start + sc.lead) * SR)
        if sc.cfg["say"]:
            out[i:i + len(sc.audio)] += sc.audio * 0.9
    out = np.tanh(out * 1.05) / np.tanh(1.05)
    out = out / max(1e-6, np.abs(out).max()) * 0.95
    pcm = (out[:int(total * SR)] * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


# =====================================================================  main
def base_frame(sc, f, src):
    """Rendered picture for frame f (0-based) of scene sc, at 1080x1920 (no captions)."""
    if not sc.shots:
        return Image.new("RGB", (W, H), (0, 0, 0))
    night = sc.shots[0] == "night"
    if len(sc.shots) == 1:
        img = Image.open(src(sc.shots[0], 0, f)).convert("RGB")
        return bloom(img, 0.9 if night else 0.45).resize((W, H), Image.LANCZOS)
    img = Image.new("RGB", (W, H), (255, 255, 255))      # split screen: top + bottom, white divider
    for j, shot in enumerate(sc.shots):
        half = bloom(Image.open(src(shot, j, f)).convert("RGB"), 0.45).resize((W, H // 2 - 5), Image.LANCZOS)
        img.paste(half, (0, 0 if j == 0 else H // 2 + 5))
    return img


def composite(scenes, out_path):
    wav = os.path.join(CACHE, "mix.wav")
    synth_audio(scenes, wav)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r",
           str(FPS), "-i", "-", "-i", wav, "-c:a", "aac", "-b:a", "192k", "-c:v", "libx264", "-preset", "medium",
           "-crf", "19", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-shortest", out_path]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for sc in scenes:
        ov = Overlay(sc)
        split = len(sc.shots) > 1

        def src(shot, j, f):
            d = os.path.join(FRAMES, f"s{sc.idx + 1:02d}" + ("ab"[j] if split else ""))
            return os.path.join(d, f"f_{f + 1:04d}.png")
        fo = int(sc.cfg.get("fade_out", 0) * FPS)
        for f in range(sc.n):
            img = base_frame(sc, f, src)
            if sc.idx == 0 and f < 6:
                img = Image.blend(Image.new("RGB", img.size), img, (f + 1) / 7)
            if fo and f >= sc.n - fo:
                img = Image.blend(img, Image.new("RGB", img.size), (f - (sc.n - fo) + 1) / fo)
            img = ov.apply(img, f)
            if sc is scenes[-1] and f > sc.n - 12:
                img = Image.blend(img, Image.new("RGB", img.size), (f - (sc.n - 12)) / 12)
            p.stdin.write(img.tobytes())
        print(f"  composited scene {sc.idx + 1}", flush=True)
    p.stdin.close()
    if p.wait() != 0:
        sys.exit("ffmpeg failed")


def main():
    t0 = time.time()
    os.chdir(HERE)
    scenes = build_scenes()
    make_textures()
    plan = write_plan(scenes)
    if "--test" in sys.argv:
        os.makedirs(TEST_DIR, exist_ok=True)
        for fn in os.listdir(TEST_DIR):
            os.remove(os.path.join(TEST_DIR, fn))
        blender(plan, test=True)
        pv = {s["id"]: s["preview_frame"] for s in json.load(open(plan))["scenes"]}
        for sc in scenes:
            split = len(sc.shots) > 1
            tag = f"s{sc.idx + 1:02d}"

            def src(shot, j, f):
                return os.path.join(TEST_DIR, tag + ("ab"[j] if split else "") + f"_{shot}.png")
            f = pv.get(sc.idx + 1, 1) - 1 if sc.shots else 20
            img = Overlay(sc).apply(base_frame(sc, f, src), f)
            img.resize((540, 960), Image.LANCZOS).save(os.path.join(TEST_DIR, f"scene_{sc.idx + 1:02d}.png"))
        for fn in os.listdir(TEST_DIR):
            if fn.startswith("s") and not fn.startswith("scene_"):
                os.remove(os.path.join(TEST_DIR, fn))
        print(f"Test frames in {TEST_DIR}/  ({time.time() - t0:.0f}s)")
        return
    ids = None
    if "--only" in sys.argv:
        ids = {int(s) for s in sys.argv[sys.argv.index("--only") + 1].split(",")}
        for s in ids:
            for suf in ("", "a", "b"):
                shutil.rmtree(os.path.join(FRAMES, f"s{s:02d}{suf}"), ignore_errors=True)
    else:                                                  # drop frames left over from a different plan
        for sc in scenes:
            for suf in ("", "a", "b"):
                d = os.path.join(FRAMES, f"s{sc.idx + 1:02d}{suf}")
                if os.path.isdir(d) and os.path.exists(os.path.join(d, f"f_{sc.n + 1:04d}.png")):
                    shutil.rmtree(d)
    t1 = time.time()
    blender(plan, ids)
    t2 = time.time()
    composite(scenes, os.path.join(HERE, OUTPUT))
    t3 = time.time()
    total = sum(s.dur for s in scenes)
    print(f"Done -> {OUTPUT}  length {total:.1f}s   Blender {t2 - t1:.0f}s, captions+encode {t3 - t2:.0f}s, "
          f"total {t3 - t0:.0f}s")


if __name__ == "__main__":
    main()
