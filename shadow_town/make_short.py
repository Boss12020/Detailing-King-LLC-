#!/usr/bin/env python3.13
"""
make_short.py - "In this town..." voxel storytime short, rendered in Blender (bpy) + Pillow + ffmpeg.

    python3.13 make_short.py --test     # 1 frame per scene at 540x960 -> test_frames/
    python3.13 make_short.py            # full render -> shadow_town_part1.mp4
    python3.13 make_short.py --only 3,4 # re-render only those scenes' frames, then rebuild the video

To make Part 2: copy this folder, edit OUTPUT and SCENES below (and add new shots in blender_town.py if needed).
"""
# =====================================================================
#  STORY - EDIT ME
# =====================================================================
OUTPUT = "shadow_town_part1.mp4"
VOICE = "en-US-GuyNeural"         # used when there is no voice.mp3 in this folder
SPEED = 1.35                      # CapCut-style speed-up WITH pitch going up
PAD = 0.7                         # pause after each line
RENDER_SIZE = (720, 1280)         # Blender render size (upscaled to 1080x1920 with captions drawn on top)
SAMPLES = 8                       # EEVEE samples per frame

# shot     = which Blender shot to build (see SHOTS in blender_town.py)
# cues     = named moments used by the shot, each a spoken word (+/- seconds offset)
# sfx      = (sound, cue)   sounds: sparkle, knead, whistle, woof, ching, dong, crickets, ring, tada
# extra    = seconds added after the line
SCENES = [
    dict(say="In this town, your shadow gets a job.", shot="street", extra=1.3),
    dict(say="The day you turn twelve, your shadow peels off the ground... and goes to work.", shot="birthday",
         cues=dict(peel="peels-0.1", standing="ground+0.2"), sfx=[("sparkle", "peels")], extra=1.6, preview="end+0.8"),
    dict(say="Mine got hired at the bakery.", shot="bakery", sfx=[("knead", "start")], extra=1.4),
    dict(say="My best friend's shadow? Crossing guard.", shot="crossing", sfx=[("whistle", "crossing")], extra=1.1),
    dict(say="Even dogs' shadows work. They deliver the mail.", shot="dog", sfx=[("woof", "dogs"), ("woof", "mail")], extra=1.3),
    dict(say="Every Friday, they bring home a paycheck. That's how families here pay rent.", shot="bank",
         cues=dict(paycheck="paycheck"), sfx=[("ching", "paycheck")], extra=1.4, preview="end"),
    dict(say="But there's one rule. Your shadow has to be back by sunset.", shot="sunset",
         sfx=[("dong", "rule"), ("dong", "sunset")], extra=1.6, preview="end"),
    dict(say="Last Friday... mine didn't come home.", shot="night", sfx=[("crickets", "start")], extra=2.0),
    dict(say="This morning, the bakery called. They said I already showed up for my shift.", shot="morning",
         cues=dict(cut="they"), sfx=[("ring", "start")], extra=1.5, preview="end"),
    dict(say="Should I go to the bakery? Or follow the shadow footprints? Comment A or B.", shot="town",
         choice=dict(title="WHAT SHOULD I DO?", a="A: GO TO THE BAKERY", b="B: FOLLOW THE SHADOW FOOTPRINTS",
                     a_at="go", b_at="follow", cta="COMMENT A OR B", cta_at="comment", end="PART 2 COMING SOON"),
         sfx=[("tada", "end+0.3")], extra=4.2, preview="end+1.0"),
]

# =====================================================================
import asyncio  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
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
        a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    return a


def tts_scene(text):
    import edge_tts
    os.makedirs(CACHE, exist_ok=True)
    key = hashlib.md5(f"{VOICE}|{SPEED}|{text}".encode()).hexdigest()[:14]
    mp3, js, wav = (os.path.join(CACHE, key + e) for e in (".mp3", ".json", ".wav"))
    if not (os.path.exists(js) and os.path.exists(wav)):
        async def run():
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
        marks = asyncio.run(run())
        speed_up(mp3, wav)
        json.dump(marks, open(js, "w"))
    marks = json.load(open(js))
    audio = read_wav(wav)
    words = [(a / SPEED, b / SPEED, w) for a, b, w in marks]
    return trim(audio, words)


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
    for k, s in enumerate(SCENES):
        n = len(s["say"].split())
        ws = stream[i:i + n]
        i += n
        if not ws:
            out.append((np.zeros(SR // 2, np.float32), []))
            continue
        a0 = ws[0][0] - 0.05
        a1 = (stream[i][0] - 0.05) if i < len(stream) else len(audio) / SR
        seg = audio[int(max(0, a0) * SR):int(a1 * SR)]
        toks = s["say"].split()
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
        self.voice_end = len(audio) / SR
        self.words = align(cfg["say"], words, self.voice_end)
        self.n = int(round((self.voice_end + PAD + cfg.get("extra", 0)) * FPS))
        self.dur = self.n / FPS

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
        pieces = [tts_scene(s["say"]) for s in SCENES]
    scenes, t = [], 0.0
    for i, (s, (a, w)) in enumerate(zip(SCENES, pieces)):
        sc = Scene(i, s, a, w)
        sc.start = t
        t += sc.dur
        scenes.append(sc)
        print(f"  scene {i + 1:2d}: {sc.dur:5.2f}s  {s['say'][:60]}")
    print(f"Total length: {t:.2f}s")
    return scenes


# =====================================================================  textures for Blender
def make_textures():
    os.makedirs(TEX, exist_ok=True)
    for kind in ("happy", "confused"):
        S = 512
        im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        for ex in (150, 362):                                      # eyes
            d.rounded_rectangle((ex - 42, 170, ex + 42, 290), radius=36, fill=(25, 20, 30, 255))
            d.ellipse((ex - 22, 186, ex + 4, 212), fill=(255, 255, 255, 255))
        for cx in (96, 416):                                       # cheeks
            d.ellipse((cx - 44, 310, cx + 44, 352), fill=(255, 130, 140, 150))
        if kind == "happy":
            d.arc((186, 280, 326, 390), 20, 160, fill=(60, 25, 30, 255), width=18)
        else:
            d.ellipse((232, 330, 280, 384), fill=(60, 25, 30, 255))                     # little "o"
            d.arc((100, 100, 200, 170), 200, 340, fill=(60, 40, 30, 255), width=14)     # one brow raised
            d.line((316, 138, 410, 138), fill=(60, 40, 30, 255), width=14)
        im.save(os.path.join(TEX, f"face_{kind}.png"))
    # phone screen: incoming call from the bakery
    im = Image.new("RGBA", (400, 800), (40, 160, 120, 255))
    d = ImageDraw.Draw(im)
    for y in range(800):
        c = int(40 + 50 * y / 800)
        d.line((0, y, 400, y), fill=(c, 120 + c // 2, 160, 255))
    d.ellipse((130, 150, 270, 290), fill=(250, 214, 160, 255))
    d.text((200, 220), "B", font=font(90), fill=(160, 90, 60), anchor="mm")
    d.text((200, 360), "BAKERY", font=font(64), fill=(255, 255, 255), anchor="mm")
    d.text((200, 420), "calling...", font=font(40), fill=(230, 245, 240), anchor="mm")
    d.ellipse((60, 600, 160, 700), fill=(230, 60, 70, 255))
    d.ellipse((240, 600, 340, 700), fill=(70, 210, 90, 255))
    im.save(os.path.join(TEX, "phone.png"))


def write_plan(scenes):
    plan = dict(frames_dir=FRAMES, test_dir=TEST_DIR, tex_dir=TEX, render_size=list(RENDER_SIZE), samples=SAMPLES,
                scenes=[])
    for sc in scenes:
        cues = {k: sc.frame(v) for k, v in sc.cfg.get("cues", {}).items()}
        pv = sc.cfg.get("preview")
        plan["scenes"].append(dict(id=sc.idx + 1, shot=sc.cfg["shot"], frames=sc.n, cues=cues,
                                   preview_frame=sc.frame(pv) if pv else int(sc.n * 0.6)))
    path = os.path.join(CACHE, "plan.json")
    json.dump(plan, open(path, "w"), indent=1)
    return path


def blender(plan, *args):
    cmd = [PY, os.path.join(HERE, "blender_town.py"), plan, *args]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in p.stdout:
        if "SCENE_DONE" in line or "Error" in line or "Traceback" in line or line.startswith("  File"):
            print("   ", line.rstrip(), flush=True)
    if p.wait() != 0:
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


def emoji(ch, height):
    try:
        f = ImageFont.truetype("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf", 109)
        im = Image.new("RGBA", (240, 240), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((120, 120), ch, font=f, embedded_color=True, anchor="mm")
        im = im.crop(im.getbbox())
        return im.resize((int(im.width * height / im.height), height), Image.LANCZOS)
    except Exception:  # noqa: BLE001
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0))


def card(txt, border):
    cw, ch = 940, 200
    im = Image.new("RGBA", (cw * 2, ch * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((8, 8, cw * 2 - 8, ch * 2 - 8), radius=70, fill=border)
    d.rounded_rectangle((26, 26, cw * 2 - 26, ch * 2 - 26), radius=56, fill=(255, 255, 255))
    im = im.resize((cw, ch), Image.LANCZOS)
    size = 70
    while font(size).getlength(txt) > cw - 80:
        size -= 2
    t = outlined(txt, size, fill=(30, 30, 40), stroke=0, shadow=False)
    im.paste(t, (cw // 2 - t.width // 2, ch // 2 - t.height // 2), t)
    sh = Image.new("RGBA", (cw + 60, ch + 60), (0, 0, 0, 0))
    a = Image.new("L", sh.size, 0)
    a.paste(im.split()[3], (30, 40))
    sh.putalpha(a.filter(ImageFilter.GaussianBlur(14)).point(lambda v: int(v * 0.5)))
    sh.alpha_composite(im, (30, 30))
    return sh


def bloom(img, strength=0.55):
    small = img.resize((img.width // 4, img.height // 4), Image.BILINEAR)
    a = np.asarray(small, np.float32)
    br = np.clip(a - 215, 0, None) * 3.0
    g = Image.fromarray(br.clip(0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(6)).resize(img.size,
                                                                                                    Image.BILINEAR)
    out = np.asarray(img, np.float32) + np.asarray(g, np.float32) * strength
    return Image.fromarray(out.clip(0, 255).astype(np.uint8))


class Overlay:
    """Per-scene captions + the choice screen."""

    def __init__(self, sc):
        self.sc = sc
        self.cache = {}
        ch = sc.cfg.get("choice")
        self.cap_y = 1620 if ch else CAP_Y
        if ch:
            self.title = outlined(ch["title"], 100, fill=(255, 255, 255))
            self.a = card(ch["a"], (255, 90, 95))
            self.b = card(ch["b"], (70, 170, 255))
            cta = outlined(ch["cta"], 56, fill=(255, 255, 255), stroke=6)
            e = emoji("\U0001F447", 70)
            c = Image.new("RGBA", (cta.width + e.width, max(cta.height, e.height)), (0, 0, 0, 0))
            c.paste(cta, (0, (c.height - cta.height) // 2), cta)
            c.paste(e, (cta.width - 24, (c.height - e.height) // 2), e)
            self.cta = c
            self.end = outlined(ch["end"], 96)
            self.t = dict(a=sc.cue(ch["a_at"]), b=sc.cue(ch["b_at"]), cta=sc.cue(ch["cta_at"]), end=sc.voice_end + 0.3)

    def word_sprite(self, w):
        w = re.sub(r"[^A-Za-z0-9'?!]", "", w).upper()
        if w not in self.cache:
            self.cache[w] = outlined(w, 160)
        return self.cache[w]

    def apply(self, img, f):
        sc, t = self.sc, f / FPS
        if sc.cfg.get("choice"):
            img = img.filter(ImageFilter.GaussianBlur(16))
            img = Image.blend(img, Image.new("RGB", img.size, (10, 12, 30)), 0.35)
            paste_pop(img, self.title, W / 2, 300, f - 2)
            for k, y in (("a", 760), ("b", 1010)):
                dt = t - self.t[k]
                if dt >= 0:
                    p = min(1, dt / 0.3)
                    e = 1 - (1 - p) ** 3
                    x = W / 2 + (1 - e) * 900 * (1 if k == "a" else -1)
                    sp = getattr(self, k)
                    img.paste(sp, (int(x - sp.width / 2), int(y - sp.height / 2)), sp)
            paste_pop(img, self.cta, W / 2, 1230, f - int(self.t["cta"] * FPS))
            paste_pop(img, self.end, W / 2, 1520, f - int(self.t["end"] * FPS), [0.6, 0.85, 1.12, 1.18, 1.06, 1.0])
        cur = None
        for i, (a, b, w) in enumerate(sc.words):
            nxt = sc.words[i + 1][0] if i + 1 < len(sc.words) else b + 0.35
            if a <= t < max(nxt, a + 0.12):
                cur = (i, a, w)
        if cur:
            i, a, w = cur
            paste_pop(img, self.word_sprite(w), W / 2, self.cap_y, f - int(round(a * FPS)))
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
        tone = np.sign(np.sin(2 * np.pi * np.cumsum(f) / SR)) * 0.4 + np.sin(2 * np.pi * np.cumsum(f) / SR)
        return tone * env(x, 0.01, 14) * 0.6

    def ching():
        x = tt(1.0)
        return (np.sin(2 * np.pi * 2637 * x) + 0.6 * np.sin(2 * np.pi * 3951 * x) + 0.3 * np.sin(2 * np.pi * 5274 * x)) \
            * env(x, 0.002, 5)

    def dong():
        x = tt(2.2)
        return (np.sin(2 * np.pi * 262 * x) + 0.5 * np.sin(2 * np.pi * 524 * x) + 0.3 * np.sin(2 * np.pi * 787 * x)) \
            * env(x, 0.004, 1.8)

    def crickets(d):
        x = tt(d)
        chirp = (np.sin(2 * np.pi * 4400 * x) * (np.sin(2 * np.pi * 28 * x) > 0)) * ((x % 0.9) < 0.18)
        return chirp * np.minimum(1, x / 0.5)

    def ring(d):
        x = tt(d)
        on = ((x % 1.2) < 0.5) * ((x % 0.1) < 0.05)
        return (np.sin(2 * np.pi * 880 * x) + np.sin(2 * np.pi * 1320 * x)) * 0.5 * on

    def tada():
        s = np.zeros(int(1.4 * SR))
        for k, f in enumerate((523, 659, 784, 1047)):
            x = tt(0.9)
            i = int(k * 0.08 * SR)
            tone = np.sin(2 * np.pi * f * x) + 0.3 * np.sin(2 * np.pi * 2 * f * x)
            s[i:i + len(x)] += tone * env(x, 0.004, 4)
        return s

    for sc in scenes:
        add(pop(), sc.start, 0.22)
        for typ, spec in sc.cfg.get("sfx", []):
            at = sc.start + sc.cue(spec)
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
            elif typ == "crickets":
                add(crickets(sc.dur), at, 0.025)
            elif typ == "ring":
                cut = sc.cue(sc.cfg.get("cues", {}).get("cut", "end"))
                add(ring(max(0.5, cut - 0.1)), at, 0.08)
            elif typ == "tada":
                add(tada(), at, 0.14)
        i = int(sc.start * SR)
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
def composite(scenes, out_path):
    wav = os.path.join(CACHE, "mix.wav")
    synth_audio(scenes, wav)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r",
           str(FPS), "-i", "-", "-i", wav, "-c:a", "aac", "-b:a", "192k", "-c:v", "libx264", "-preset", "medium",
           "-crf", "19", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-shortest", out_path]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for sc in scenes:
        ov = Overlay(sc)
        d = os.path.join(FRAMES, f"s{sc.idx + 1:02d}")
        night = sc.cfg["shot"] == "night"
        for f in range(sc.n):
            fp = os.path.join(d, f"f_{f + 1:04d}.png")
            img = Image.open(fp).convert("RGB")
            img = bloom(img, 0.9 if night else 0.45).resize((W, H), Image.LANCZOS)
            img = ov.apply(img, f)
            if sc.idx == 0 and f < 6:
                img = Image.blend(Image.new("RGB", img.size), img, (f + 1) / 7)
            if sc is scenes[-1] and f > sc.n - 18:
                img = Image.blend(img, Image.new("RGB", img.size), (f - (sc.n - 18)) / 18)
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
        blender(plan, "--test")
        for sc in scenes:                                  # captions on the test frames too
            fp = os.path.join(TEST_DIR, f"scene_{sc.idx + 1:02d}_{sc.cfg['shot']}.png")
            pf = json.load(open(plan))["scenes"][sc.idx]["preview_frame"] - 1
            img = bloom(Image.open(fp).convert("RGB")).resize((W, H), Image.LANCZOS)
            Overlay(sc).apply(img, pf).resize((540, 960), Image.LANCZOS).save(fp)
        print(f"Test frames in {TEST_DIR}/  ({time.time() - t0:.0f}s)")
        return
    args = []
    if "--only" in sys.argv:
        only = sys.argv[sys.argv.index("--only") + 1]
        for s in only.split(","):
            shutil.rmtree(os.path.join(FRAMES, f"s{int(s):02d}"), ignore_errors=True)
        args = ["--only", only]
    else:                                                  # drop frames from a different plan
        for sc in scenes:
            d = os.path.join(FRAMES, f"s{sc.idx + 1:02d}")
            if os.path.isdir(d) and os.path.exists(os.path.join(d, f"f_{sc.n + 1:04d}.png")):
                shutil.rmtree(d)
    t1 = time.time()
    blender(plan, *args)
    t2 = time.time()
    composite(scenes, os.path.join(HERE, OUTPUT))
    t3 = time.time()
    print(f"Done -> {OUTPUT}   Blender {t2 - t1:.0f}s, captions+encode {t3 - t2:.0f}s, total {t3 - t0:.0f}s")


if __name__ == "__main__":
    main()
