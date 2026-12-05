#!/usr/bin/env python3.13
"""
make_lonely.py - "Lonely Town", a vertical "In this town..." 3D storytime short.
Blender (bpy, background) renders the picture; Pillow + numpy + ffmpeg add captions, flares, shake and sound.

    python3.13 make_lonely.py --test      # 1 frame per story block at 540x960 -> test_frames/
    python3.13 make_lonely.py             # full render -> lonely_town.mp4 (resumes: finished frames are kept)
    python3.13 make_lonely.py --only 3,4  # re-render just those blocks, then rebuild the video

Edit the story in STORY below.  Each block picks a Blender shot from SHOTS in blender_lonely.py.
"""
# =====================================================================
#  STORY - EDIT ME
# =====================================================================
OUTPUT = "lonely_town.mp4"
VOICE = "en-US-GuyNeural"         # used when there is no voice.mp3 in this folder
SPEED = 1.35                      # sped up WITH the pitch going up (asetrate + aresample)
PAD = 0.8                         # pause after each line
RENDER_SIZE = (720, 1280)         # Blender render size (upscaled to 1080x1920; captions drawn at full size)
SAMPLES = 3                       # EEVEE samples per frame
WORKERS = 2                       # Blender processes rendering in parallel

# time   = day / sunset / dusk / night   (sky + lights)
# say    = narration line                shot = Blender shot (SHOTS in blender_lonely.py)
# cues   = named moments for the shot (c1, c2, c3 = hard cuts): a spoken word, "word#2" (2nd time it is said),
#          "word+0.3", "start", "end+0.5" or seconds
# sfx    = (sound, cue)  bell gasp groan thud patter swish     (footsteps, booms and cut whooshes are automatic)
# extra  = seconds added after the line  preview = frame used for the --test picture
STORY = [
    dict(time="day", say="In this town, nobody ever goes anywhere alone.", shot="intro",
         cues=dict(c1="nobody", c2="alone"), extra=1.8, preview="alone+0.3"),
    dict(time="night", say="Because every night, a monster walks down Main Street. And it only takes people who are alone.",
         shot="monster", cues=dict(c1="monster", c2="and", c3="takes"), extra=1.9, preview="end"),
    dict(time="night", say="Mr. Peters walked home alone once. We never saw him again.", shot="peters",
         cues=dict(c1="alone", c2="we"), extra=1.9, preview="once"),
    dict(time="day", say="So everyone has a buddy. Kids, grandmas, even dogs.", shot="buddies",
         cues=dict(c1="kids", c2="grandmas", c3="even"), extra=1.8, preview="buddy"),
    dict(time="day", say="My buddy was Jay. We did everything together.", shot="jay", cues=dict(c1="we"), extra=1.9,
         preview="jay"),
    dict(time="day", say="Then Jay's family moved away.", shot="moving", cues=dict(c1="moved", c2="away+0.7"),
         extra=2.5, preview="away+0.3"),
    dict(time="sunset", say="And I was the only kid in town without a buddy.", shot="alone", cues=dict(c1="without"),
         extra=2.0, preview="end"),
    dict(time="day", say="The Mayor put up a new rule. Nobody walks alone after sunset.", shot="rule",
         cues=dict(c1="new", c2="after"), extra=1.9, preview="walks"),
    dict(time="day", say="But nobody wanted to be my buddy. They were scared the monster would follow me.",
         shot="nobody", cues=dict(c1="they", c2="follow"), extra=1.9, preview="scared"),
    dict(time="dusk", say="One day I stayed late at school. When I walked out... the sun was already gone.",
         shot="school", cues=dict(c1="when", c2="the"), sfx=[("bell", "when+0.2")], extra=2.0, preview="out"),
    dict(time="night", say="I had to walk home. Alone.", shot="walk_alone", cues=dict(c1="alone"), extra=2.3,
         preview="home"),
    dict(time="night", say="Then I heard footsteps behind me.", shot="footsteps", cues=dict(c1="footsteps", c2="behind"),
         extra=2.7, preview="end+0.8"),
    dict(time="night", say="I ran. Every window I passed just closed its curtains.", shot="run",
         cues=dict(c1="every", c2="just", c3="curtains"), sfx=[("patter", "start"), ("swish", "every+0.3"),
                                                              ("swish", "just+0.25")], extra=2.1, preview="passed"),
    dict(time="night", say="I tripped at the park. And it was right over me.", shot="trip", cues=dict(c1="and"),
         sfx=[("patter", "start"), ("thud", "and-0.3")], extra=2.3, preview="end+0.4"),
    dict(time="night", say="But it didn't grab me. It just... sat down.", shot="sat", cues=dict(c1="sat"),
         sfx=[("groan", "down+0.4")], extra=2.7, preview="grab"),
    dict(time="night", say="That's when I understood. It wasn't hunting lonely people. It was lonely too.",
         shot="understood", cues=dict(c1="it", c2="it#2"), sfx=[("groan", "too+0.2")], extra=2.2, preview="end+0.5"),
    dict(time="night", say="Everyone in town ran from it. Nobody ever stayed.", shot="ran", cues=dict(c1="nobody"),
         extra=2.1, preview="from"),
    dict(time="night", say="So I did the only thing I could. I asked it to be my buddy.", shot="ask",
         cues=dict(c1="asked", c2="buddy"), extra=2.5, preview="end+1.2"),
    dict(time="day", say="The next morning, the whole town saw me walk in with my new buddy.", shot="morning",
         cues=dict(c1="saw", c2="buddy"), sfx=[("gasp", "buddy+0.15")], extra=2.5, preview="end+0.9"),
    dict(time="sunset", say="It hasn't taken anyone since. Turns out it just needed a friend.", shot="friend",
         cues=dict(c1="turns", c2="friend"), extra=2.3, preview="taken"),
    dict(time="night", say="And now I'm the only kid in town who's never scared to walk home alone.", shot="never",
         cues=dict(c1="never", c2="walk"), extra=2.5, fade_out=0.8, preview="end+0.6"),
    dict(time="night", say="", end_card="THE END", seconds=3.0),
]

# =====================================================================
import asyncio  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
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
FONT = os.path.join(HERE, "fonts", "LilitaOne-Regular.ttf")
RED = (255, 36, 36)                          # #ff2424
CAP_Y = 1150                                 # captions a little below the middle
PY = sys.executable


def font(size):
    return ImageFont.truetype(FONT, size)


# =====================================================================  voice
def speed_up(src, dst):
    """1.35x faster AND higher: asetrate + aresample."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-af",
                    f"aresample={SR},asetrate={SR}*{SPEED},aresample={SR}", "-ac", "1", dst], check=True)


def read_wav(path):
    with wave.open(path) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


def tts_block(text):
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
        for attempt in range(4):
            try:
                marks = asyncio.run(go())
                break
            except Exception as e:  # noqa: BLE001
                print("  tts retry:", e)
                time.sleep(2 + attempt * 3)
        else:
            sys.exit("edge-tts failed")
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
    """voice.mp3: speed it up, transcribe with whisper word timestamps, split by block lines."""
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
    for s in STORY:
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
            if norm(toks[k]) and (norm(toks[k]).startswith(norm(w)) or norm(w).startswith(norm(toks[k]))):
                times[k] = (a, b)
                j = k + 1
                break
    for k in range(len(toks)):
        if times[k] is None:
            prev = times[k - 1][1] if k and times[k - 1] else 0.0
            nxt = next((times[m][0] for m in range(k + 1, len(toks)) if times[m]), dur)
            times[k] = (prev, prev + (nxt - prev) / 2)
    return [(a, b, t) for (a, b), t in zip(times, toks)]


# =====================================================================  timing
class Block:
    def __init__(self, idx, cfg, audio, words):
        self.idx, self.cfg, self.audio = idx, cfg, audio
        if cfg["say"]:
            vlen = len(audio) / SR
            self.words = align(cfg["say"], words, vlen)
            self.voice_end = vlen
            self.n = int(round((vlen + PAD + cfg.get("extra", 0)) * FPS))
        else:
            self.words, self.voice_end = [], 0.0
            self.n = int(round(cfg.get("seconds", 2.0) * FPS))
        self.dur = self.n / FPS
        self.meta = {"steps": [], "cuts": [], "eyes": [], "thuds": []}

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
        nth = 1
        if "#" in base:
            base, nth = base.split("#")
            nth = int(nth)
        keyw = re.sub(r"[^a-z0-9']", "", base.lower())
        hits = [a for a, b, w in self.words if re.sub(r"[^a-z0-9']", "", w.lower()) == keyw]
        if len(hits) >= nth:
            return hits[nth - 1] + off
        print(f"  warning: cue '{spec}' not found in block {self.idx + 1}")
        return default + off

    def frame(self, spec, default=0.0):
        return max(1, min(self.n, int(round(self.cue(spec, default) * FPS)) + 1))


def build_blocks():
    print("Narration ...")
    vf = os.path.join(HERE, "voice.mp3")
    if os.path.exists(vf):
        print("  using voice.mp3 (sped up 1.35x with pitch)")
        pieces = voice_from_file(vf)
    else:
        pieces = [tts_block(s["say"]) if s["say"] else (np.zeros(1, np.float32), []) for s in STORY]
    blocks, t = [], 0.0
    for i, (s, (a, w)) in enumerate(zip(STORY, pieces)):
        b = Block(i, s, a, w)
        b.start = t
        t += b.dur
        blocks.append(b)
        print(f"  block {i + 1:2d}: {b.dur:5.2f}s  {s['say'][:64] or s.get('end_card', '')}")
    print(f"Total length: {t:.2f}s  ({int(t // 60)}:{t % 60:04.1f})")
    return blocks


# =====================================================================  textures for Blender
INK = (22, 18, 24, 255)
BROWC = (40, 26, 20, 255)
MOUTH = (60, 18, 26, 255)
PINK = (255, 120, 135, 120)


def make_textures():
    os.makedirs(TEX, exist_ok=True)
    S = 512
    EX, EY = (170, 342), 236

    def canvas():
        im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        for cx in (98, 414):
            d.ellipse((cx - 46, 300, cx + 46, 338), fill=PINK)
        return im, d

    def eyes(d, look=(0, 0), h=86, w=56):
        for ex in EX:
            d.ellipse((ex - w / 2, EY - h / 2, ex + w / 2, EY + h / 2), fill=INK)
            hx, hy = ex - 10 + look[0], EY - 22 + look[1]
            d.ellipse((hx - 11, hy - 11, hx + 11, hy + 11), fill=(255, 255, 255, 255))

    def wide_eyes(d, pupil=(0, 0)):
        for ex in EX:
            d.ellipse((ex - 50, EY - 62, ex + 50, EY + 62), fill=(255, 255, 255, 255), outline=INK, width=9)
            px, py = ex + pupil[0], EY + pupil[1]
            d.ellipse((px - 11, py - 11, px + 11, py + 11), fill=INK)

    def brow(d, x0, y0, x1, y1, w=24):
        d.line((x0, y0, x1, y1), fill=BROWC, width=w)
        for x, y in ((x0, y0), (x1, y1)):
            d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=BROWC)

    kinds = {}
    im, d = canvas()                                           # happy
    eyes(d)
    d.arc((200, 300, 312, 380), 15, 165, fill=MOUTH, width=16)
    kinds["happy"] = im
    im, d = canvas()                                           # smile (open, laughing)
    eyes(d, h=80)
    d.chord((196, 312, 316, 410), 0, 180, fill=MOUTH)
    d.ellipse((226, 362, 286, 404), fill=(235, 95, 115, 255))
    kinds["smile"] = im
    im, d = canvas()                                           # neutral
    eyes(d)
    d.line((226, 350, 286, 350), fill=MOUTH, width=15)
    kinds["neutral"] = im
    im, d = canvas()                                           # worried
    eyes(d, look=(0, 8), h=78)
    brow(d, 128, 168, 200, 146)
    brow(d, 312, 146, 384, 168)
    d.arc((216, 352, 296, 400), 200, 340, fill=MOUTH, width=14)
    kinds["worried"] = im
    im, d = canvas()                                           # angry
    eyes(d, h=70)
    brow(d, 120, 150, 210, 186, 28)
    brow(d, 302, 186, 392, 150, 28)
    d.arc((206, 350, 306, 410), 200, 340, fill=MOUTH, width=16)
    kinds["angry"] = im
    im, d = canvas()                                           # shocked: wide white eyes, tiny pupils
    wide_eyes(d)
    brow(d, 122, 132, 214, 126)
    brow(d, 298, 126, 390, 132)
    d.ellipse((228, 332, 284, 410), fill=MOUTH)
    kinds["shocked"] = im
    im, d = canvas()                                           # sad
    eyes(d, look=(0, 22), h=76)
    brow(d, 128, 172, 204, 152, 20)
    brow(d, 308, 152, 384, 172, 20)
    d.arc((214, 360, 298, 410), 200, 340, fill=MOUTH, width=15)
    d.ellipse((186, 270, 204, 300), fill=(120, 190, 255, 230))
    kinds["sad"] = im
    im, d = canvas()                                           # scared: wide eyes + worried brows + wobbly mouth
    wide_eyes(d, pupil=(0, 4))
    brow(d, 124, 150, 204, 124)
    brow(d, 308, 124, 388, 150)
    pts = [(218 + k * 10, 370 + (8 if k % 2 else -8)) for k in range(9)]
    d.line(pts, fill=MOUTH, width=13, joint="curve")
    kinds["scared"] = im
    im, d = canvas()                                           # determined
    eyes(d, h=74)
    brow(d, 124, 160, 206, 176, 24)
    brow(d, 306, 176, 388, 160, 24)
    d.arc((214, 330, 298, 380), 25, 155, fill=MOUTH, width=15)
    kinds["determined"] = im
    for k, im in kinds.items():
        im.save(os.path.join(TEX, f"face_{k}.png"))
    # glasses
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for ex in EX:
        d.ellipse((ex - 62, EY - 58, ex + 62, EY + 58), fill=(200, 230, 255, 45), outline=(30, 24, 22, 255), width=12)
    d.line((EX[0] + 62, EY - 10, EX[1] - 62, EY - 10), fill=(30, 24, 22, 255), width=12)
    im.save(os.path.join(TEX, "glasses.png"))

    # clothing patterns (tile, box-projected)
    def polka(name, base, dot):
        im = Image.new("RGB", (256, 256), base)
        d = ImageDraw.Draw(im)
        for cx, cy in ((64, 64), (192, 192), (192, -64), (-64, 192), (320, 192), (192, 320)):
            d.ellipse((cx - 26, cy - 26, cx + 26, cy + 26), fill=dot)
        im.save(os.path.join(TEX, name))

    def plaid(name, base, c1, c2):
        a = np.zeros((256, 256, 3), np.float32) + np.array(base, np.float32)
        for (p, w, c, al) in ((40, 60, c1, 0.55), (170, 30, c2, 0.6), (120, 8, (255, 255, 255), 0.35)):
            a[p:p + w, :, :] = a[p:p + w, :, :] * (1 - al) + np.array(c) * al
            a[:, p:p + w, :] = a[:, p:p + w, :] * (1 - al) + np.array(c) * al
        Image.fromarray(a.clip(0, 255).astype(np.uint8)).save(os.path.join(TEX, name))

    def stripes(name, c1, c2):
        im = Image.new("RGB", (256, 256), c1)
        ImageDraw.Draw(im).rectangle((0, 128, 256, 256), fill=c2)
        im.save(os.path.join(TEX, name))
    polka("polka_pink.png", (240, 120, 160), (255, 245, 240))
    polka("polka_teal.png", (60, 170, 170), (255, 250, 235))
    plaid("plaid_green.png", (60, 140, 80), (20, 60, 40), (230, 200, 60))
    plaid("plaid_red.png", (200, 40, 40), (60, 20, 20), (30, 30, 30))
    plaid("plaid_brown.png", (150, 105, 70), (80, 50, 30), (210, 180, 120))
    stripes("stripes_red.png", (215, 30, 35), (250, 248, 242))
    stripes("stripes_navy.png", (35, 50, 100), (245, 245, 240))
    stripes("stripes_yellow.png", (250, 200, 50), (240, 110, 40))
    # dark brown siding boards
    a = np.zeros((256, 256, 3), np.float32)
    for k in range(10):
        y0 = int(k * 25.6)
        for y in range(y0, min(256, int(y0 + 25.6))):
            t = (y - y0) / 25.6
            a[y, :, :] = np.array((98, 62, 40)) * (1.08 - 0.25 * t)
        a[y0:y0 + 3, :, :] = (50, 30, 20)
    rng = np.random.default_rng(1)
    a += rng.normal(0, 3, a.shape)
    Image.fromarray(a.clip(0, 255).astype(np.uint8)).save(os.path.join(TEX, "siding.png"))
    # glowing clock face (corners = rim colour)
    im = Image.new("RGB", (512, 512), (38, 33, 30))
    d = ImageDraw.Draw(im)
    d.ellipse((6, 6, 506, 506), fill=(250, 248, 238))
    d.ellipse((6, 6, 506, 506), outline=(60, 52, 46), width=10)
    f = font(56)
    for h in range(1, 13):
        a_ = math.radians(h * 30)
        x, y = 256 + 190 * math.sin(a_), 256 - 190 * math.cos(a_)
        d.text((x, y), str(h), font=f, fill=(30, 26, 24), anchor="mm")
    for k in range(60):
        a_ = math.radians(k * 6)
        r0 = 228 if k % 5 else 216
        d.line((256 + r0 * math.sin(a_), 256 - r0 * math.cos(a_), 256 + 240 * math.sin(a_), 256 - 240 * math.cos(a_)),
               fill=(30, 26, 24), width=4 if k % 5 else 8)
    im.save(os.path.join(TEX, "clock.png"))
    # the Mayor's new rule sign
    im = Image.new("RGBA", (1000, 620), (246, 236, 208, 255))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 999, 619), outline=(120, 80, 45), width=14)
    d.rectangle((24, 24, 975, 595), outline=(200, 40, 40), width=6)
    d.text((500, 130), "NEW RULE", font=font(150), fill=(210, 24, 24), anchor="mm", stroke_width=4,
           stroke_fill=(90, 10, 10))
    d.text((500, 300), "NOBODY WALKS ALONE", font=font(88), fill=(25, 20, 18), anchor="mm")
    d.text((500, 400), "AFTER SUNSET", font=font(88), fill=(25, 20, 18), anchor="mm")
    d.text((960, 530), "- The Mayor", font=font(64), fill=(40, 30, 25), anchor="rm")
    for x, y in ((50, 50), (950, 50), (50, 570), (950, 570)):
        d.ellipse((x - 12, y - 12, x + 12, y + 12), fill=(120, 120, 125))
    im.save(os.path.join(TEX, "sign.png"))


def write_plan(blocks):
    plan = dict(frames_dir=FRAMES, test_dir=TEST_DIR, tex_dir=TEX, render_size=list(RENDER_SIZE), samples=SAMPLES,
                scenes=[])
    for b in blocks:
        if not b.cfg.get("shot"):
            continue
        cues = {k: b.frame(v) for k, v in b.cfg.get("cues", {}).items()}
        pv = b.cfg.get("preview")
        plan["scenes"].append(dict(id=b.idx + 1, shot=b.cfg["shot"], light=b.cfg["time"], frames=b.n, cues=cues,
                                   preview_frame=b.frame(pv) if pv is not None else int(b.n * 0.6)))
    path = os.path.join(CACHE, "plan.json")
    json.dump(plan, open(path, "w"), indent=1)
    return path


def blender(plan, ids=None, test=False):
    """Render with WORKERS Blender processes, each taking a share of the blocks."""
    data = json.load(open(plan))
    todo = [s for s in data["scenes"] if ids is None or s["id"] in ids]
    groups = [[] for _ in range(WORKERS)]
    loads = [0] * len(groups)
    for s in sorted(todo, key=lambda s: -s["frames"]):
        g = loads.index(min(loads))
        groups[g].append(s["id"])
        loads[g] += 1 if test else s["frames"]
    procs = []
    for g in groups:
        if not g:
            continue
        cmd = [PY, os.path.join(HERE, "blender_lonely.py"), plan, "--only", ",".join(map(str, g))]
        if test:
            cmd.append("--test")
        procs.append(subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True))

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


# =====================================================================  captions + picture effects
POP = [0.85, 1.10, 1.05, 1.00]          # 85% -> 110% -> 100% over 4 frames


def outlined(text, size, fill=RED):
    """Lilita One, red, black outline ~10% of the letter height, soft drop shadow."""
    f = font(size)
    cap_h = f.getbbox("H")[3] - f.getbbox("H")[1]
    stroke = max(4, int(round(cap_h * 0.10)))
    bb = f.getbbox(text, stroke_width=stroke)
    pad = stroke + 40
    im = Image.new("RGBA", (bb[2] - bb[0] + 2 * pad, bb[3] - bb[1] + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((pad - bb[0], pad - bb[1]), text, font=f, fill=fill, stroke_width=stroke,
                            stroke_fill=(0, 0, 0))
    a = im.split()[3].filter(ImageFilter.GaussianBlur(12)).point(lambda v: int(v * 0.7))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    sh.putalpha(a)
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    out.paste(sh, (0, 14), sh)
    out.alpha_composite(im)
    return out


def paste_pop(img, sp, cx, cy, k, scales=POP):
    if k < 0:
        return
    if k < len(scales):
        s = scales[k]
        sp = sp.resize((max(1, int(sp.width * s)), max(1, int(sp.height * s))), Image.BILINEAR)
    img.paste(sp, (int(cx - sp.width / 2), int(cy - sp.height / 2)), sp)


def bloom(img, strength=0.55, thresh=200):
    small = img.resize((img.width // 4, img.height // 4), Image.BILINEAR)
    a = np.asarray(small, np.float32)
    br = np.clip(a - thresh, 0, None) * 2.6
    g1 = Image.fromarray(br.clip(0, 255).astype(np.uint8))
    g = np.asarray(g1.filter(ImageFilter.GaussianBlur(5)), np.float32) * 0.6 + \
        np.asarray(g1.filter(ImageFilter.GaussianBlur(16)), np.float32) * 0.8
    g = Image.fromarray(g.clip(0, 255).astype(np.uint8)).resize(img.size, Image.BILINEAR)
    out = np.asarray(img, np.float32) + np.asarray(g, np.float32) * strength
    return Image.fromarray(out.clip(0, 255).astype(np.uint8))


def _flare_sprite(R_=520):
    y, x = np.mgrid[-R_:R_ + 1, -R_:R_ + 1].astype(np.float32)
    r = np.sqrt(x * x + y * y) + 1e-3
    core = np.exp(-(r / 16) ** 2)
    glow = np.exp(-r / 70) * 0.55 + np.exp(-r / 220) * 0.18
    rays = np.zeros_like(r)
    for ang, length, width in ((0, 470, 2.2), (90, 300, 2.0), (45, 170, 1.6), (135, 170, 1.6)):
        a = math.radians(ang)
        u = x * math.cos(a) + y * math.sin(a)
        v = -x * math.sin(a) + y * math.cos(a)
        rays += np.exp(-np.abs(v) / width) * np.exp(-np.abs(u) / (length * 0.45)) * 0.9
    ring = np.exp(-((r - 120) / 6) ** 2) * 0.06
    white = core * 1.6 + rays * 0.55
    red = glow + rays * 0.8 + ring
    spr = np.zeros(r.shape + (3,), np.float32)
    spr[..., 0] = red * 1.0 + white
    spr[..., 1] = red * 0.12 + white * 0.85
    spr[..., 2] = red * 0.08 + white * 0.8
    return spr


FLARE = None


def add_flares(img, eyes, scale_px):
    """Big red lens-flare star on each monster eye (stronger the closer the camera is)."""
    global FLARE
    if not eyes:
        return img
    if FLARE is None:
        FLARE = _flare_sprite()
    a = np.asarray(img, np.float32) / 255.0
    for x, y, depth in eyes:
        k = max(0.0, min(1.0, (130.0 - depth) / 100.0))
        if k <= 0.02:
            k = 0.12                                             # far away: just a small glow
            size = 0.22
        else:
            size = 0.35 + 0.65 * k + max(0.0, (30.0 - depth) / 30.0) * 0.6
        spr = FLARE
        s = max(0.08, size * scale_px)
        if abs(s - 1.0) > 0.02:
            n = int(spr.shape[0] * s) | 1
            spr = np.asarray(Image.fromarray((spr.clip(0, 4) * 60).astype(np.uint8)).resize((n, n), Image.BILINEAR),
                             np.float32) / 60.0
        h = spr.shape[0] // 2
        cx, cy = int(x * W), int(y * H)
        x0, y0, x1, y1 = cx - h, cy - h, cx + h + 1, cy + h + 1
        sx0, sy0 = max(0, -x0), max(0, -y0)
        x0c, y0c, x1c, y1c = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        if x1c <= x0c or y1c <= y0c:
            continue
        a[y0c:y1c, x0c:x1c] += spr[sy0:sy0 + (y1c - y0c), sx0:sx0 + (x1c - x0c)] * (0.35 + 0.65 * k)
    return Image.fromarray((a.clip(0, 1) * 255).astype(np.uint8))


VIGNETTE = None


def vignette(img, amount=0.22):
    global VIGNETTE
    if VIGNETTE is None:
        y, x = np.mgrid[0:H, 0:W].astype(np.float32)
        r = np.sqrt(((x - W / 2) / (W / 2)) ** 2 + ((y - H / 2) / (H / 2)) ** 2) / math.sqrt(2)
        VIGNETTE = (1 - amount * np.clip(r - 0.35, 0, 1) ** 1.4 / 0.65 ** 1.4)[..., None]
    return Image.fromarray((np.asarray(img, np.float32) * VIGNETTE).clip(0, 255).astype(np.uint8))


def shake_offset(b, f):
    """Camera shake from monster footsteps (+ a tiny handheld drift so the camera is never still)."""
    dx = 3.0 * math.sin(f * 0.07 + b.idx) + 2.0 * math.sin(f * 0.13 + 2 * b.idx)
    dy = 3.0 * math.cos(f * 0.05 + b.idx) + 2.0 * math.sin(f * 0.11 + 3 * b.idx)
    for s, strength in b.meta["steps"]:
        k = f - s
        if 0 <= k < 16:
            amp = 26 * strength * math.exp(-k / 4.0)
            dx += amp * math.sin(k * 2.1 + s)
            dy += amp * math.cos(k * 2.7 + s * 0.5) * 1.3
    return dx, dy


def apply_shake(img, dx, dy, zoom=1.035, focus=(W / 2, H / 2)):
    w2, h2 = W / zoom, H / zoom
    cx = min(W - w2 / 2, max(w2 / 2, focus[0])) + dx
    cy = min(H - h2 / 2, max(h2 / 2, focus[1])) + dy
    return img.transform((W, H), Image.EXTENT, (cx - w2 / 2, cy - h2 / 2, cx + w2 / 2, cy + h2 / 2), Image.BILINEAR)


class Captions:
    """One word at a time (+ the end card)."""

    def __init__(self, b):
        self.b = b
        self.cache = {}
        self.end = outlined(b.cfg["end_card"], 210) if b.cfg.get("end_card") else None

    def word_sprite(self, w):
        w = re.sub(r"[^A-Za-z0-9'?!]", "", w).upper()
        if w not in self.cache:
            size = 150
            while font(size).getlength(w) > W - 160:
                size -= 6
            self.cache[w] = outlined(w, size)
        return self.cache[w]

    def apply(self, img, f):
        b, t = self.b, f / FPS
        if self.end is not None:
            paste_pop(img, self.end, W / 2, H / 2 - 40, f - 8, [0.6, 0.85, 1.10, 1.14, 1.05, 1.0])
        cur = None
        for i, (a, e, w) in enumerate(b.words):
            nxt = b.words[i + 1][0] if i + 1 < len(b.words) else e + 0.35
            if a <= t < max(nxt, a + 0.12):
                cur = (i, a, w)
        if cur:
            i, a, w = cur
            paste_pop(img, self.word_sprite(w), W / 2, CAP_Y, f - int(round(a * FPS)))
        return img


# =====================================================================  audio
def synth_audio(blocks, path):
    total = sum(b.dur for b in blocks)
    N = int(total * SR) + 4 * SR
    out = np.zeros(N, np.float32)
    rng = np.random.default_rng(7)

    def tt(d):
        return np.arange(int(d * SR)) / SR

    def add(sig, at, gain):
        i = int(at * SR)
        if i < 0:
            sig, i = sig[-i:], 0
        j = min(N, i + len(sig))
        if i < N:
            out[i:j] += gain * sig[:j - i].astype(np.float32)

    def env(x, a=0.005, d=8.0):
        return np.minimum(1, x / a) * np.exp(-x * d)

    def bandpass(sig, bands):
        """FFT filter: sum of gaussian bumps (centre Hz, width Hz, gain)."""
        F = np.fft.rfft(sig)
        fr = np.fft.rfftfreq(len(sig), 1 / SR)
        g = np.zeros_like(fr)
        for c, w, k in bands:
            g += k * np.exp(-((fr - c) / w) ** 2)
        return np.fft.irfft(F * g, len(sig))

    def lowpass(sig, hz):
        return bandpass(sig, [(0, hz, 1.0)])

    def boom(strength=1.0):
        """Heavy footstep: low boom + thump + a little gravel."""
        d = 1.6
        x = tt(d)
        f = 34 + 26 * np.exp(-x * 7)
        low = np.sin(2 * np.pi * np.cumsum(f) / SR) * env(x, 0.004, 2.6)
        sub = np.sin(2 * np.pi * 24 * x) * env(x, 0.02, 2.0) * 0.6
        thump = lowpass(rng.standard_normal(len(x)), 160) * env(x, 0.002, 14) * 3.0
        grit = bandpass(rng.standard_normal(len(x)), [(1800, 900, 1.0)]) * env(x, 0.003, 18) * 0.25
        return (low + sub + thump + grit) * strength

    def whoosh(d=0.42):
        x = tt(d)
        n = rng.standard_normal(len(x))
        sw = bandpass(n, [(900, 700, 1.0), (2400, 900, 0.4)])
        return sw * np.sin(np.pi * x / d) ** 2 * 1.4

    def bell():
        """Clock-tower bell: inharmonic partials, long ring, two strikes."""
        s = np.zeros(int(4.5 * SR))
        for k, at in enumerate((0.0, 1.5)):
            x = tt(3.0)
            f0 = 196
            ring_ = sum(a * np.sin(2 * np.pi * f0 * m * x + p) * np.exp(-x * dcy)
                        for m, a, dcy, p in ((0.5, 0.6, 0.6, 0), (1.0, 1.0, 0.9, 0.3), (1.19, 0.5, 1.1, 1.0),
                                             (1.5, 0.45, 1.4, 2.0), (2.0, 0.35, 1.8, 0.5), (2.66, 0.2, 2.4, 1.2)))
            strike = bandpass(rng.standard_normal(len(x)), [(2500, 1500, 1.0)]) * env(x, 0.001, 40) * 0.4
            i = int(at * SR)
            s[i:i + len(x)] += (ring_ + strike) * (1.0 if k == 0 else 0.85)
        return s

    def gasp():
        """Crowd gasp: a dozen breathy 'ah' voices with quick in-breath."""
        d = 1.3
        s = np.zeros(int(d * SR))
        for v in range(14):
            x = tt(1.0)
            sc = rng.uniform(0.85, 1.25)
            breath = bandpass(rng.standard_normal(len(x)), [(750 * sc, 220, 1.0), (1250 * sc, 300, 0.7),
                                                            (2600 * sc, 500, 0.35)])
            f0 = rng.uniform(170, 320) * (1 + 0.25 * np.minimum(1, x / 0.15))
            voice = np.sign(np.sin(2 * np.pi * np.cumsum(f0) / SR)) * 0.25
            voice = bandpass(voice, [(750 * sc, 200, 1.0), (1250 * sc, 260, 0.6)])
            e = np.minimum(1, x / 0.07) * np.exp(-np.maximum(0, x - 0.18) * 5.5)
            i = int(rng.uniform(0, 0.12) * SR)
            s[i:i + len(x)] += (breath * 0.8 + voice * 0.5) * e
        return s / 4

    def groan():
        """Deep, sad monster groan (falling pitch, slow vibrato, 'ohh' formants)."""
        d = 3.0
        x = tt(d)
        f0 = (78 - 22 * (x / d)) * (1 + 0.025 * np.sin(2 * np.pi * 4.5 * x))
        ph = 2 * np.pi * np.cumsum(f0) / SR
        saw = sum(np.sin(k * ph) / k for k in range(1, 30))
        saw += 0.5 * np.sin(0.5 * ph)
        v = bandpass(saw, [(420, 140, 1.0), (780, 180, 0.6), (110, 60, 0.8), (2400, 400, 0.08)])
        growl = 1 + 0.25 * np.sin(2 * np.pi * 27 * x)
        e = np.minimum(1, x / 0.4) * np.minimum(1, (d - x) / 0.9)
        return v * growl * e

    def thud():
        x = tt(0.4)
        return (np.sin(2 * np.pi * 90 * x) * env(x, 0.002, 18) + lowpass(rng.standard_normal(len(x)), 400)
                * env(x, 0.001, 30) * 1.5)

    def patter(d, period=0.33):
        s = np.zeros(int(d * SR) + SR)
        for k, at in enumerate(np.arange(0, d, period / 2)):
            x = tt(0.07)
            th = np.sin(2 * np.pi * (140 if k % 2 else 120) * x) * env(x, 0.002, 50)
            th += lowpass(rng.standard_normal(len(x)), 2500) * env(x, 0.001, 70) * 0.5
            i = int(at * SR)
            s[i:i + len(x)] += th
        return s

    def swish():
        x = tt(0.45)
        return bandpass(rng.standard_normal(len(x)), [(3000, 1800, 1.0)]) * np.sin(np.pi * x / 0.45) ** 2 * 0.9

    def crickets(d):
        x = tt(d)
        chirp = (np.sin(2 * np.pi * 4300 * x) * (np.sin(2 * np.pi * 26 * x) > 0)) * ((x % 1.1) < 0.2)
        return chirp * np.minimum(1, x / 0.6) * np.minimum(1, (d - x) / 0.3)

    for b in blocks:
        add(whoosh(), b.start - 0.12, 0.10 if b.idx else 0.0)
        for cf in b.meta["cuts"] + [a for a, e in getattr(b, "punch", [])]:
            add(whoosh(), b.start + (cf - 1) / FPS - 0.12, 0.09)
        for s, strength in b.meta["steps"]:
            add(boom(strength), b.start + (s - 1) / FPS, 0.55)
        if b.cfg["time"] == "night" and b.cfg["say"]:
            add(crickets(b.dur), b.start, 0.008)
        for typ, spec in b.cfg.get("sfx", []):
            at = b.start + b.cue(spec)
            left = b.start + b.dur - at
            if typ == "bell":
                add(bell(), at, 0.16)
            elif typ == "gasp":
                add(gasp(), at, 0.5)
            elif typ == "groan":
                add(groan(), at, 0.35)
            elif typ == "thud":
                add(thud(), at, 0.3)
            elif typ == "patter":
                add(patter(left - 0.5), at, 0.06)
            elif typ == "swish":
                add(swish(), at, 0.06)
        if b.cfg.get("end_card"):
            add(boom(0.8), b.start + 8 / FPS, 0.45)
        if b.cfg["say"]:
            i = int(b.start * SR)
            out[i:i + len(b.audio)] += b.audio * 0.95
    out = np.tanh(out * 1.1) / np.tanh(1.1)
    out = out / max(1e-6, np.abs(out).max()) * 0.95
    pcm = (out[:int(total * SR)] * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


# =====================================================================  main
MAX_HOLD = 2.6                                  # longer than this without a cut -> punch-in zoom cut


def load_meta(b, d):
    p = os.path.join(d, f"s{b.idx + 1:02d}.json")
    if os.path.exists(p):
        b.meta = json.load(open(p))
    b.eyes = {f: row for f, row in b.meta.get("eyes", [])}
    edges = sorted(set([1] + [c for c in b.meta["cuts"] if 1 < c <= b.n]))
    b.punch = []
    for k, e0 in enumerate(edges):
        e1 = edges[k + 1] if k + 1 < len(edges) else b.n + 1
        if b.cfg.get("shot") and (e1 - e0) > MAX_HOLD * FPS:
            b.punch.append((e0 + (e1 - e0) // 2, e1))


def picture(b, f, src):
    """Final picture for frame f (0-based) of block b at 1080x1920, before captions."""
    if not b.cfg.get("shot"):
        return Image.new("RGB", (W, H), (0, 0, 0))
    night = b.cfg["time"] in ("night", "dusk")
    img = Image.open(src).convert("RGB")
    img = bloom(img, 1.0 if night else 0.28, 190 if night else 215)
    img = img.resize((W, H), Image.LANCZOS)
    img = add_flares(img, b.eyes.get(f + 1, []), 1.0)
    zoom, focus = 1.035, (W / 2, H / 2)
    if any(a <= f + 1 < e for a, e in getattr(b, "punch", [])):
        zoom, focus = 1.22, (W / 2, H * 0.44)
    img = apply_shake(img, *shake_offset(b, f + 1), zoom=zoom, focus=focus)
    return vignette(img, 0.3 if night else 0.16)


def composite(blocks, out_path):
    wav = os.path.join(CACHE, "mix.wav")
    synth_audio(blocks, wav)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r",
           str(FPS), "-i", "-", "-i", wav, "-c:a", "aac", "-b:a", "192k", "-c:v", "libx264", "-preset", "medium",
           "-crf", "19", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-shortest", out_path]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for b in blocks:
        cap = Captions(b)
        fo = int(b.cfg.get("fade_out", 0) * FPS)
        for f in range(b.n):
            src = os.path.join(FRAMES, f"s{b.idx + 1:02d}", f"f_{f + 1:04d}.png")
            img = picture(b, f, src)
            if b.idx == 0 and f < 8:
                img = Image.blend(Image.new("RGB", img.size), img, (f + 1) / 9)
            if fo and f >= b.n - fo:
                img = Image.blend(img, Image.new("RGB", img.size), (f - (b.n - fo) + 1) / fo)
            img = cap.apply(img, f)
            if b is blocks[-1] and f > b.n - 16:
                img = Image.blend(img, Image.new("RGB", img.size), (f - (b.n - 16)) / 16)
            p.stdin.write(img.tobytes())
        print(f"  composited block {b.idx + 1}", flush=True)
    p.stdin.close()
    if p.wait() != 0:
        sys.exit("ffmpeg failed")


def main():
    t0 = time.time()
    os.chdir(HERE)
    blocks = build_blocks()
    make_textures()
    plan = write_plan(blocks)
    if "--test" in sys.argv:
        os.makedirs(TEST_DIR, exist_ok=True)
        for fn in os.listdir(TEST_DIR):
            os.remove(os.path.join(TEST_DIR, fn))
        ids = None
        if "--only" in sys.argv:
            ids = {int(s) for s in sys.argv[sys.argv.index("--only") + 1].split(",")}
        blender(plan, ids, test=True)
        pv = {s["id"]: s["preview_frame"] for s in json.load(open(plan))["scenes"]}
        for b in blocks:
            if ids and b.idx + 1 not in ids:
                continue
            f = pv.get(b.idx + 1, 1) - 1 if b.cfg.get("shot") else 20
            load_meta(b, TEST_DIR)
            src = os.path.join(TEST_DIR, f"s{b.idx + 1:02d}.png")
            img = Captions(b).apply(picture(b, f, src), f)
            img.resize((540, 960), Image.LANCZOS).save(os.path.join(TEST_DIR, f"block_{b.idx + 1:02d}.png"))
        print(f"Test frames in {TEST_DIR}/  ({time.time() - t0:.0f}s)")
        return
    ids = None
    if "--only" in sys.argv:
        ids = {int(s) for s in sys.argv[sys.argv.index("--only") + 1].split(",")}
        for s in ids:
            d = os.path.join(FRAMES, f"s{s:02d}")
            if os.path.isdir(d):
                for fn in os.listdir(d):
                    os.remove(os.path.join(d, fn))
    else:                                             # skip blocks that are already complete
        done = {b.idx + 1 for b in blocks if b.cfg.get("shot") and
                os.path.exists(os.path.join(FRAMES, f"s{b.idx + 1:02d}", f"f_{b.n:04d}.png")) and
                not os.path.exists(os.path.join(FRAMES, f"s{b.idx + 1:02d}", f"f_{b.n + 1:04d}.png"))}
        ids = {b.idx + 1 for b in blocks if b.cfg.get("shot")} - done
        if done:
            print(f"Already rendered: blocks {sorted(done)}")
    t1 = time.time()
    if ids:
        blender(plan, ids)
    t2 = time.time()
    for b in blocks:
        load_meta(b, FRAMES)
    if "--render-only" in sys.argv:
        print(f"Rendered in {t2 - t1:.0f}s")
        return
    composite(blocks, os.path.join(HERE, OUTPUT))
    t3 = time.time()
    total = sum(b.dur for b in blocks)
    print(f"Done -> {OUTPUT}  length {total:.1f}s   Blender {t2 - t1:.0f}s, captions+encode {t3 - t2:.0f}s, "
          f"total {t3 - t0:.0f}s")


if __name__ == "__main__":
    main()
