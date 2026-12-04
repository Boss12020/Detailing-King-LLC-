#!/usr/bin/env python3
"""
night_shift_part1.py - "Night Shift" horror series, PART 1, drawn entirely with code (same engine as the 7C videos).

    python3 night_shift_part1.py             # full render -> night_shift_part1.mp4
    python3 night_shift_part1.py --previews  # one PNG per scene in previews_night_shift_part1/ (fast check)

Pillow draws every frame, numpy synthesizes the drone + sound effects,
edge-tts reads the narration (falls back to the system voice offline),
ffmpeg encodes and muxes.

To make Part 2-4: copy this file, edit OUTPUT / PREVIEW_DIR and the STORY list, then rerun.
"""
import asyncio
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import wave

HERE = os.path.dirname(os.path.abspath(__file__))

# =====================================================================
#  STORY - EDIT ME
# =====================================================================
OUTPUT = "night_shift_part1.mp4"
PREVIEW_DIR = "previews_night_shift_part1"
STORE = "GAS & GO"
COUNTDOWN_LABEL = "SHIFT ENDS IN"
SHIFT_START = 7 * 3600 + 2 * 60             # "07:02:00", ticks every real second
VOICE = "en-US-AriaNeural"                  # narrator (Maya)
RATE = "-8%"
PITCH = "+0Hz"
VOICE2 = "en-US-DavisNeural"                # the man in the yellow raincoat
VOICE2_FALLBACK = "en-US-EricNeural"        # used if edge-tts no longer offers Davis
RATE2 = "-20%"
PITCH2 = "-10Hz"
PAUSE_AFTER_LINE = 0.4                      # silence after each narration line

# Narration notes:
#   <1.0>  inside "say" = 1 second pause in the voice.
#   who="man" = line spoken with VOICE2 (echo added with echo=True).
#   hl     = words to highlight in captions: "y" yellow, "r" red (one per caption chunk).
#   extra  = seconds added after the line + pause (room for effects / holds).
#   Cues ("at", fx times) can be: seconds (1.2), a spoken word ("knocked"),
#   a word plus offset ("knocked+0.8"), "word#2" (2nd time it's said), or "end+0.3" (after the voice ends).
#   fx: boom, hit (shake + red flash + boom), shake, flash (red flash), knock (shake + knock sound),
#       chime (door chime), beep (register), lockbeep, clunk (light going out), drips (seconds between drips),
#       flicker (seed: fluorescent flicker, picture + sound).
#   hum = fluorescent buzz level for the scene (default 1.0 inside, set lower outside).
#   hud=False hides the clock + countdown.  zoom = how far the slow zoom goes (default per scene kind).

MAN = "man"

STORY = [
    dict(clock="10:58 PM", hum=0.25,
         say="My first night working alone at a gas station was supposed to be easy.",
         hl={"ALONE": "y", "EASY.": "r"},
         visual=dict(kind="exterior", sign_flicker=True)),

    dict(clock="11:00 PM",
         say="At eleven, my manager Rick grabbed his keys and said, read the note. Follow it exactly.",
         hl={"RICK": "y", "NOTE.": "y", "EXACTLY.": "r"},
         visual=dict(kind="rick")),

    dict(clock="11:01 PM", say="Then he left. And I read the note.", hl={"LEFT.": "r", "NOTE.": "y"},
         visual=dict(kind="note"), fx=[("chime", "left-0.1")]),

    dict(clock="11:01 PM", say="Rule one. Don't sell anything after three AM.",
         hl={"ONE.": "y", "THREE": "r"},
         visual=dict(kind="rule", text="1. DON'T SELL ANYTHING AFTER 3 AM.", write_from="don't", tilt=-3)),

    dict(clock="11:01 PM", say="Rule two. Ignore the customer in the yellow raincoat.",
         hl={"TWO.": "y", "YELLOW": "y", "IGNORE": "r"},
         visual=dict(kind="rule", text="2. IGNORE THE CUSTOMER IN THE YELLOW RAINCOAT.", write_from="ignore", tilt=2.5)),

    dict(clock="11:01 PM", say="Rule three. Never go into the walk-in freezer.",
         hl={"THREE.": "y", "FREEZER.": "r"},
         visual=dict(kind="rule", text="3. NEVER GO INTO THE WALK-IN FREEZER.", write_from="never", tilt=-2)),

    dict(clock="12:34 AM", say="The first few hours were boring. A trucker. Two kids buying slushies.",
         hl={"BORING.": "y", "SLUSHIES.": "y"},
         visual=dict(kind="bored", kids="two"), fx=[("beep", "trucker+0.3")]),

    dict(clock="2:14 AM", say="At 2:14, I noticed the freezer camera. The window was fogged up... from the inside.",
         hl={"FREEZER": "y", "FOGGED": "y", "INSIDE.": "r"},
         visual=dict(kind="monitor", mode="fog", hand="inside"), zoom=2.05, fx=[("boom", "inside")]),

    dict(clock="2:15 AM", say="Then something knocked. <2.3> Three times.",
         hl={"KNOCKED.": "r", "THREE": "r"},
         captions=[("knocked+0.75", "[KNOCK.]"), ("knocked+1.4", "[KNOCK.] [KNOCK.]"),
                   ("knocked+2.05", "[KNOCK.] [KNOCK.] [KNOCK.]")],
         visual=dict(kind="frozen"),
         fx=[("knock", "knocked+0.75"), ("knock", "knocked+1.4"), ("knock", "knocked+2.05"), ("flicker", 9)]),

    dict(clock="2:59 AM", hum=0.25, say="At 2:59, the lights over the pumps started going out.",
         hl={"LIGHTS": "y", "OUT.": "r"}, extra=0.4,
         visual=dict(kind="exterior", lights_out=["pumps", "started", "going", "out+0.25"]),
         fx=[("clunk", "pumps"), ("clunk", "started"), ("clunk", "going"), ("clunk", "out+0.25")]),

    dict(clock="3:00 AM", say="At exactly three, the register locked itself.",
         hl={"THREE,": "y", "LOCKED": "r"},
         visual=dict(kind="register", lock="locked"), fx=[("lockbeep", "locked"), ("hit", "locked")]),

    dict(clock="3:01 AM", say="Then the door chimed. A man in a yellow raincoat walked in. It wasn't raining.",
         hl={"CHIMED.": "y", "YELLOW": "y", "RAINING.": "r"},
         visual=dict(kind="door", enter="chimed"),
         fx=[("chime", "chimed-0.15"), ("drips", 0.45), ("hit", "wasn't")]),

    dict(clock="3:02 AM", say="On the cameras... he was in every aisle at once.",
         hl={"CAMERAS": "y", "EVERY": "r"},
         visual=dict(kind="monitor", mode="everywhere"), fx=[("flash", "every"), ("boom", "every")]),

    dict(clock="3:03 AM", say="He put one thing on the counter. A key. For the freezer.",
         hl={"KEY.": "y", "FREEZER.": "r"},
         visual=dict(kind="key"), fx=[("drips", 0.6), ("softboom", "freezer")]),

    dict(clock="3:03 AM", who=MAN, echo=True, say="Ring me up... Maya.", hl={"MAYA.": "r"}, extra=0.4,
         visual=dict(kind="hood"), fx=[("drips", 0.7), ("boom", "maya")]),

    dict(clock="3:03 AM", say="I wasn't wearing a name tag.", hl={"NAME": "r"}, extra=0.4,
         visual=dict(kind="nametag"), fx=[("hit", "name"), ("flicker", 4)]),

    dict(clock="", hud=False, hum=0.0, drone=0.8,
         say="Rule one says don't sell anything. Rule two says ignore him. But he isn't leaving. "
             "What should I do? A, ring him up. Or B, ignore him. Comment A or B.",
         hl={"SELL": "r", "IGNORE": "y", "LEAVING.": "r", "COMMENT": "y"}, extra=3.0 - PAUSE_AFTER_LINE,
         visual=dict(kind="choice", title="WHAT SHOULD MAYA DO?", a="[A:] RING HIM UP", b="{B:} IGNORE HIM",
                     cta="COMMENT A OR B", cta_emoji="\U0001F447", a_at="a", b_at="b", cta_at="comment"),
         preview="end+1.0"),

    # PART 2 / COMING SOON in neon: hold 4 s after the voice, text + drone fade out together
    dict(clock="", hud=False, captions=False, hum=0.0, drone=0.8, say="Part two... coming soon.",
         extra=4.0 - PAUSE_AFTER_LINE, fade_out=1.5,
         visual=dict(kind="neon", lines=["PART 2", "COMING SOON"], at=0.05), fx=[("hit", 0.05)], preview="end+1.5"),
]
# =====================================================================

W, H, FPS = 1080, 1920, 30
SS = 2
CAPTION_Y = 1565


# ---------------------------------------------------------------- deps
def ensure_deps():
    need = []
    for mod, pkg in (("PIL", "pillow"), ("numpy", "numpy"), ("edge_tts", "edge-tts")):
        try:
            __import__(mod)
        except ImportError:
            need.append(pkg)
    if need:
        print("Installing", *need)
        subprocess.call([sys.executable, "-m", "pip", "install", "--quiet", *need])
    ff = shutil.which("ffmpeg")
    if ff:
        return ff
    print("ffmpeg not found - trying to install ...")
    if sys.platform == "darwin" and shutil.which("brew"):
        subprocess.call(["brew", "install", "ffmpeg"])
    elif sys.platform.startswith("win") and shutil.which("winget"):
        subprocess.call(["winget", "install", "-e", "--id", "Gyan.FFmpeg"])
    elif shutil.which("apt-get"):
        pre = [] if os.geteuid() == 0 else ["sudo"]
        subprocess.call(pre + ["apt-get", "install", "-y", "-qq", "ffmpeg"])
    ff = shutil.which("ffmpeg")
    if ff:
        return ff
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "imageio-ffmpeg"])
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


FFMPEG = ensure_deps()

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402

# ---------------------------------------------------------------- palette
WHITE = (255, 255, 255)
RED = (224, 36, 58)          # #e0243a
YELLOW = (255, 210, 63)      # #ffd23f
LAMP = (255, 179, 71)        # #ffb347
BLUE = (64, 150, 255)
BLACK = (0, 0, 0)


# ---------------------------------------------------------------- fonts
def _font(cands, size):
    for c in cands:
        try:
            return ImageFont.truetype(c, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


_FONTS = {
    "heavy": ["/usr/share/fonts/opentype/inter/Inter-Black.otf", "/usr/share/fonts/opentype/inter/Inter-ExtraBold.otf",
              "/System/Library/Fonts/Supplemental/Arial Black.ttf", "/Library/Fonts/Arial Black.ttf",
              "C:/Windows/Fonts/ariblk.ttf", "DejaVuSans-Bold.ttf"],
    "bold": ["/usr/share/fonts/opentype/inter/Inter-Bold.otf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
             "C:/Windows/Fonts/arialbd.ttf", "DejaVuSans-Bold.ttf"],
    "semi": ["/usr/share/fonts/opentype/inter/Inter-SemiBold.otf", "/System/Library/Fonts/Supplemental/Arial.ttf",
             "C:/Windows/Fonts/arial.ttf", "DejaVuSans.ttf"],
    "italic": ["/usr/share/fonts/opentype/inter/Inter-BlackItalic.otf",
               "/usr/share/fonts/opentype/inter/Inter-ExtraBoldItalic.otf",
               "/System/Library/Fonts/Supplemental/Arial Black Italic.ttf", "C:/Windows/Fonts/arialbi.ttf",
               "/usr/share/fonts/truetype/freefont/FreeSansBoldOblique.ttf", "DejaVuSans-BoldOblique.ttf"],
    "mono": ["/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-ExtraBold.ttf", "/System/Library/Fonts/Menlo.ttc",
             "C:/Windows/Fonts/consolab.ttf", "DejaVuSansMono-Bold.ttf"],
}
_FC = {}


def font(kind, size):
    key = (kind, int(size))
    if key not in _FC:
        _FC[key] = _font(_FONTS[kind], int(size))
    return _FC[key]


def heavy(s): return font("heavy", s)
def bold(s): return font("bold", s)
def semi(s): return font("semi", s)
def mono(s): return font("mono", s)
def italic(s): return font("italic", s)


# ---------------------------------------------------------------- drawing helpers
def grad_img(w, h, top, bottom):
    t = np.linspace(0, 1, max(h, 1))[:, None, None]
    a = np.array(top, float) * (1 - t) + np.array(bottom, float) * t
    return Image.fromarray(np.ascontiguousarray(np.broadcast_to(a, (h, w, 3))).astype(np.uint8))


def glow(img, cx, cy, r, color, strength=0.6):
    """Soft screen-blend light blob, radius ~r (falls off to ~2r)."""
    R = int(r * 2)
    x0, y0, x1, y1 = int(cx - R), int(cy - R), int(cx + R), int(cy + R)
    X0, Y0, X1, Y1 = max(0, x0), max(0, y0), min(img.width, x1), min(img.height, y1)
    if X1 <= X0 or Y1 <= Y0 or strength <= 0:
        return
    sm = max(16, (x1 - x0) // 8)
    m = Image.new("L", (sm, sm), 0)
    rs = sm / 4
    ImageDraw.Draw(m).ellipse((sm / 2 - rs, sm / 2 - rs, sm / 2 + rs, sm / 2 + rs), fill=255)
    m = m.filter(ImageFilter.GaussianBlur(rs * 0.8)).resize((x1 - x0, y1 - y0), Image.BILINEAR)
    m = m.crop((X0 - x0, Y0 - y0, X1 - x0, Y1 - y0))
    mk = np.asarray(m, np.float32)[..., None] / 255 * strength
    reg = np.asarray(img.crop((X0, Y0, X1, Y1)).convert("RGB"), np.float32) / 255
    col = np.array(color, np.float32) / 255
    out = 1 - (1 - reg) * (1 - mk * col)
    img.paste(Image.fromarray((out * 255).clip(0, 255).astype(np.uint8)), (X0, Y0))


class SD:
    """Draw in 1080x1920 coordinates onto a supersampled canvas."""

    def __init__(self, img, s=SS):
        self.img, self.s = img, s
        self.d = ImageDraw.Draw(img, "RGBA")

    def B(self, b): return [v * self.s for v in b]
    def P(self, pts): return [(x * self.s, y * self.s) for x, y in pts]

    def rect(self, b, fill, r=0, outline=None, width=0):
        if r:
            self.d.rounded_rectangle(self.B(b), radius=r * self.s, fill=fill, outline=outline, width=int(width * self.s))
        else:
            self.d.rectangle(self.B(b), fill=fill, outline=outline, width=int(width * self.s))

    def ell(self, b, fill): self.d.ellipse(self.B(b), fill=fill)
    def circ(self, cx, cy, r, fill): self.ell((cx - r, cy - r, cx + r, cy + r), fill)
    def poly(self, pts, fill): self.d.polygon(self.P(pts), fill=fill)

    def line(self, pts, fill, w):
        self.d.line(self.P(pts), fill=fill, width=max(1, int(w * self.s)), joint="curve")

    def arc(self, b, a0, a1, fill, w):
        self.d.arc(self.B(b), a0, a1, fill=fill, width=max(1, int(w * self.s)))

    def text(self, xy, txt, f, fill, anchor="mm"):
        self.d.text((xy[0] * self.s, xy[1] * self.s), txt, font=font(f[0], f[1] * self.s), fill=fill, anchor=anchor)

    def grad(self, b, top, bottom, shape="rect", r=0):
        x0, y0, x1, y1 = [int(round(v * self.s)) for v in b]
        w, h = x1 - x0, y1 - y0
        g = grad_img(w, h, top, bottom)
        m = Image.new("L", (w, h), 0)
        md = ImageDraw.Draw(m)
        if shape == "ellipse":
            md.ellipse((0, 0, w - 1, h - 1), fill=255)
        elif r:
            md.rounded_rectangle((0, 0, w - 1, h - 1), radius=r * self.s, fill=255)
        else:
            md.rectangle((0, 0, w - 1, h - 1), fill=255)
        self.img.paste(g, (x0, y0), m)

    def glow(self, cx, cy, r, color, strength=0.6):
        glow(self.img, cx * self.s, cy * self.s, r * self.s, color, strength)


def canvas(color=(0, 0, 0), h=H):
    img = Image.new("RGB", (W * SS, h * SS), color)
    return img, SD(img)


def down(img):
    return img.resize((img.width // SS, img.height // SS), Image.LANCZOS)


def heart(d, cx, cy, r, color):
    """Vector heart (used for heart emoji so no emoji font is needed)."""
    d.ellipse((cx - r, cy - r * 0.8, cx, cy + r * 0.1), fill=color)
    d.ellipse((cx, cy - r * 0.8, cx + r, cy + r * 0.1), fill=color)
    d.polygon([(cx - r * 0.98, cy - r * 0.2), (cx + r * 0.98, cy - r * 0.2), (cx, cy + r * 0.95)], fill=color)


HEARTS = {"\U0001F49B": YELLOW, "\u2764": RED, "\U0001F49C": (170, 110, 255), "\U0001F499": BLUE}


# ---------------------------------------------------------------- text sprites
def parse_markup(text, base=WHITE):
    words, col = [[]], base
    for ch in text:
        if ch == "{":
            col = YELLOW
            continue
        if ch == "[":
            col = RED
            continue
        if ch in "}]":
            col = base
            continue
        if ch == " ":
            if words[-1]:
                words.append([])
            continue
        w = words[-1]
        if w and w[-1][1] == col:
            w[-1] = (w[-1][0] + ch, col)
        else:
            w.append((ch, col))
    return [w for w in words if w]


def render_markup(text, size, max_w, stroke=12, base=WHITE, shadow=True, line_h=1.04, font_fn=heavy, max_h=None):
    """Multi-line, centered, per-word colored text sprite (RGBA)."""
    words = parse_markup(text, base)
    while True:
        f = font_fn(size)
        sp = f.getlength(" ")
        if size > 30 and max(sum(f.getlength(t) for t, _ in w) for w in words) > max_w:
            size -= 4
            continue
        lines, cur, cw = [], [], 0
        for w in words:
            wl = sum(f.getlength(t) for t, _ in w)
            if cur and cw + sp + wl > max_w:
                lines.append((cur, cw))
                cur, cw = [w], wl
            else:
                cw = wl if not cur else cw + sp + wl
                cur.append(w)
        if cur:
            lines.append((cur, cw))
        lh = int(size * line_h)
        if max_h and size > 30 and lh * len(lines) > max_h:
            size -= 4
            continue
        break
    cap = -f.getbbox("H", anchor="ls")[1]
    pad = stroke + 18
    tw = int(max(l[1] for l in lines)) + 2 * pad
    th = int(cap + (len(lines) - 1) * lh + size * 0.25) + 2 * pad
    img = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for pas in ((0, 1) if stroke else (1,)):
        y = pad + cap
        for ws, lw in lines:
            x = pad + (tw - 2 * pad - lw) / 2
            for w in ws:
                for t, c in w:
                    if pas == 0:
                        d.text((x, y), t, font=f, fill=BLACK, stroke_width=stroke, stroke_fill=BLACK, anchor="ls")
                    else:
                        d.text((x, y), t, font=f, fill=c, anchor="ls")
                    x += f.getlength(t)
                x += sp
            y += lh
    if shadow:
        a = img.split()[3].filter(ImageFilter.GaussianBlur(10)).point(lambda v: int(v * 0.7))
        sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
        sh.putalpha(a)
        out = Image.new("RGBA", img.size, (0, 0, 0, 0))
        out.paste(sh, (0, 10), sh)
        out.alpha_composite(img)
        img = out
    return img


def tracked(d, cx, y, text, f, fill, track, anchor_left=None):
    widths = [f.getlength(c) for c in text]
    total = sum(widths) + track * (len(text) - 1)
    x = anchor_left if anchor_left is not None else cx - total / 2
    for c, wc in zip(text, widths):
        d.text((x, y), c, font=f, fill=fill, anchor="ls")
        x += wc + track
    return total


def colored_glow(sprite, color, radius=26, strength=1.3):
    pad = int(radius * 2)                       # room so the glow fades out instead of being cut square
    big = Image.new("RGBA", (sprite.width + 2 * pad, sprite.height + 2 * pad), (0, 0, 0, 0))
    big.paste(sprite, (pad, pad))
    sprite = big
    a = sprite.split()[3].filter(ImageFilter.GaussianBlur(radius)).point(lambda v: min(255, int(v * strength)))
    g = Image.new("RGBA", sprite.size, color + (0,))
    g.putalpha(a)
    g.alpha_composite(sprite)
    return g


def with_alpha(sprite, a):
    if a >= 1:
        return sprite
    sp = sprite.copy()
    sp.putalpha(sp.split()[3].point(lambda v: int(v * max(0, a))))
    return sp


POP_SCALE = [0.90, 0.95, 1.00, 1.05, 1.025, 1.00]   # 90% -> 105% -> 100% over 6 frames
POP_ALPHA = [0.35, 0.75, 1, 1, 1, 1]


def paste_pop(img, sprite, cx, cy, k):
    if k < 0:
        return
    sp = sprite
    if k < len(POP_SCALE):
        s = POP_SCALE[k]
        sp = sprite.resize((max(1, int(sprite.width * s)), max(1, int(sprite.height * s))), Image.BILINEAR)
        sp = with_alpha(sp, POP_ALPHA[k])
    img.paste(sp, (int(cx - sp.width / 2), int(cy - sp.height / 2)), sp)


# =====================================================================
#  VOICE (edge-tts with WordBoundary timings, system voice fallback)
# =====================================================================
CACHE = os.path.join(HERE, ".tts_cache")
_EDGE_OK = [True]


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def decode_audio(path, sr=44100):
    raw = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768


def tts_edge(text, mp3, voice=None, rate=None, pitch=None):
    import edge_tts

    async def run():
        kw = dict(rate=rate or RATE, pitch=pitch or PITCH)
        proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
        if proxy:
            kw["proxy"] = proxy
        try:
            com = edge_tts.Communicate(text, voice or VOICE, boundary="WordBoundary", **kw)
        except TypeError:
            com = edge_tts.Communicate(text, voice or VOICE, **kw)
        marks = []
        with open(mp3, "wb") as fh:
            async for ch in com.stream():
                if ch["type"] == "audio":
                    fh.write(ch["data"])
                elif ch["type"] == "WordBoundary":
                    marks.append((ch["offset"] / 1e7, ch["duration"] / 1e7, ch["text"]))
        return marks
    return asyncio.run(run())


def tts_system(text, out):
    """Offline fallback. Returns a path ffmpeg can read, or None."""
    clean = text.replace('"', "")
    if sys.platform == "darwin" and shutil.which("say"):
        p = out + ".aiff"
        subprocess.run(["say", "-r", "160", "-o", p, clean], check=True)
        return p
    if sys.platform.startswith("win"):
        p = out + ".wav"
        ps = ("Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
              f"$s.Rate=-1; $s.SetOutputToWaveFile('{p}'); $s.Speak(\"{clean}\"); $s.Dispose()")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
        return p
    for exe in ("espeak-ng", "espeak"):
        if shutil.which(exe):
            p = out + ".wav"
            subprocess.run([exe, "-s", "150", "-p", "35", "-w", p, clean], check=True)
            return p
    return None


def tts_piece(text, who=None):
    """Returns (audio np.float32 @44.1k, [(start, end, token)]) for one piece of narration."""
    os.makedirs(CACHE, exist_ok=True)
    voice, rate, pitch = (VOICE2, RATE2, PITCH2) if who == MAN else (VOICE, RATE, PITCH)
    tag = f"{voice}|{rate}|{pitch}|{text}"
    key = hashlib.md5(tag.encode()).hexdigest()[:16]
    mp3, js = os.path.join(CACHE, key + ".mp3"), os.path.join(CACHE, key + ".json")
    marks = None
    if os.path.exists(mp3) and os.path.exists(js) and os.path.getsize(mp3) > 0:
        marks = json.load(open(js))
        audio = decode_audio(mp3)
    else:
        audio = None
        for v in ([voice, VOICE2_FALLBACK] if who == MAN else [voice]):
            if not _EDGE_OK[0] or audio is not None:
                break
            try:
                marks = tts_edge(text, mp3, v, rate, pitch)
                if os.path.getsize(mp3) == 0:
                    raise RuntimeError("empty audio")
                json.dump(marks, open(js, "w"))
                audio = decode_audio(mp3)
            except Exception as e:  # noqa: BLE001
                marks = None
                if v != VOICE2_FALLBACK and who == MAN:
                    print(f"  edge-tts voice {v} unavailable ({type(e).__name__}); trying {VOICE2_FALLBACK}")
                    continue
                print(f"  edge-tts failed ({type(e).__name__}: {e}); using system voice")
                _EDGE_OK[0] = False
        if audio is None:
            p = tts_system(text, os.path.join(CACHE, key + "_sys"))
            if p:
                audio = decode_audio(p)
            else:
                print("  no TTS available - narration will be silent")
                n_words = len(text.split())
                audio = np.zeros(int(44100 * (0.4 + 0.38 * n_words)), np.float32)
    # trim the TTS engine's leading/trailing silence (scene timing adds its own pause)
    loud = np.where(np.abs(audio) > 0.02)[0]
    s0, e1 = 0, len(audio)
    if len(loud):
        s0 = max(0, loud[0] - int(0.05 * 44100))
        e1 = min(len(audio), loud[-1] + int(0.12 * 44100))
    units = align_words(text, marks, len(audio) / 44100)
    audio = audio[s0:e1]
    sh = s0 / 44100
    return audio, [(max(0, a - sh), max(0, b - sh), w) for a, b, w in units]


def align_words(text, marks, dur):
    """Map edge-tts word boundaries onto the narration's own tokens (keeps punctuation)."""
    toks = text.split()
    times = [None] * len(toks)
    if marks:
        i = 0
        for off, d, wt in marks:
            target = norm(wt)
            if not target:
                continue
            for j in range(i, min(len(toks), i + 8)):
                acc, k = "", j
                while k < len(toks) and len(acc) < len(target):
                    acc += norm(toks[k])
                    k += 1
                if acc == target or (norm(toks[j]) and norm(toks[j]) == target):
                    k = k if acc == target else j + 1
                    for q in range(j, k):
                        times[q] = (off + (q - j) * d / (k - j), off + (q - j + 1) * d / (k - j))
                    i = k
                    break
    if all(t is None for t in times):     # no timings at all: spread by word length
        weights = [len(t) + 2 for t in toks]
        tot, acc, lead = sum(weights), 0, 0.15
        span = max(0.5, dur - 0.3)
        for q, w in enumerate(weights):
            times[q] = (lead + span * acc / tot, lead + span * (acc + w) / tot)
            acc += w
    # fill tokens edge-tts skipped (e.g. "it's") by interpolation
    for q in range(len(toks)):
        if times[q] is None:
            prev_end = next((times[p][1] for p in range(q - 1, -1, -1) if times[p]), 0.1)
            nxt = next((p for p in range(q + 1, len(toks)) if times[p]), None)
            nxt_start = times[nxt][0] if nxt is not None else min(dur, prev_end + 0.4)
            gap = [p for p in range(q, nxt if nxt is not None else len(toks)) if times[p] is None]
            step = max(0.05, (nxt_start - prev_end) / max(1, len(gap)))
            for n_, p in enumerate(gap):
                times[p] = (prev_end + n_ * step, prev_end + (n_ + 1) * step)
    return [(a, b, tok) for (a, b), tok in zip(times, toks)]


# =====================================================================
#  SCENE TIMING
# =====================================================================
class Scene:
    def __init__(self, idx, cfg):
        self.idx, self.cfg = idx, cfg
        self.visual = cfg["visual"]
        pieces = re.split(r"<(\d+(?:\.\d+)?)>", cfg["say"])
        audio, units, t = [], [], 0.0
        for k, piece in enumerate(pieces):
            if k % 2 == 1:
                n = int(float(piece) * 44100)
                audio.append(np.zeros(n, np.float32))
                t += n / 44100
                continue
            piece = piece.strip()
            if not piece:
                continue
            a, u = tts_piece(piece, cfg.get("who"))
            audio.append(a)
            units += [(s + t, e + t, w) for s, e, w in u]
            t += len(a) / 44100
        self.voice = np.concatenate(audio) if audio else np.zeros(1, np.float32)
        self.units = units
        self.voice_end = len(self.voice) / 44100
        if cfg["say"].strip():
            self.dur = self.voice_end + PAUSE_AFTER_LINE + cfg.get("extra", 0)
        else:                                   # silent beat with a fixed length
            self.voice_end = 0.0
            self.dur = cfg.get("seconds", 2.0)
        self.n = int(round(self.dur * FPS))
        self.dur = self.n / FPS

    def cue(self, spec, default=None):
        if spec is None:
            return default
        if isinstance(spec, (int, float)):
            return float(spec)
        m = re.match(r"^(.*?)([+-]\d+(?:\.\d+)?)?$", str(spec))
        base, off = m.group(1), float(m.group(2) or 0)
        if base == "end":
            return self.voice_end + off
        if base == "start":
            return off
        nth = 1
        if "#" in base:
            base, nth = base.split("#")
            nth = int(nth)
        key, c = norm(base), 0
        for pass_ in (0, 1):
            for s, e, w in self.units:
                if (norm(w) == key) if pass_ == 0 else (key in norm(w)):
                    c += 1
                    if c == nth:
                        return s + off
            c = 0
        print(f"  warning: cue '{spec}' not found in scene {self.idx + 1}")
        return (default if default is not None else self.voice_end * 0.5) + off

    def captions(self):
        """List of (start_time, markup) caption chunks, 2-4 words each, synced to the voice."""
        caps = []
        if self.cfg.get("captions", True):
            hl = {k.upper(): v for k, v in self.cfg.get("hl", {}).items()}
            chunk = []

            def flush():
                if not chunk:
                    return
                used, words = False, []
                for s, e, w in chunk:
                    up = w.upper()
                    core = re.sub(r"[^A-Z0-9':]", "", up).strip("'")
                    if not used and core in hl:
                        o, c = ("{", "}") if hl[core] == "y" else ("[", "]")
                        m = re.match(r"^([^A-Z0-9]*)(.*?)([^A-Z0-9]*)$", up)
                        up = f"{m.group(1)}{o}{m.group(2)}{c}{m.group(3)}"
                        used = True
                    words.append(up)
                caps.append((max(0, chunk[0][0] - 0.05), " ".join(words)))
                chunk.clear()

            for i, u in enumerate(self.units):
                chunk.append(u)
                nxt = self.units[i + 1] if i + 1 < len(self.units) else None
                punct = re.search(r"[.,!?;:\u2026]['\"]?$", u[2]) is not None
                gap = (nxt[0] - u[1]) if nxt else 9
                chars = sum(len(w) for _, _, w in chunk)
                if len(chunk) >= 4 or chars >= 16 or ((punct or gap > 0.35) and len(chunk) >= 2) \
                        or (punct and nxt and len(chunk) == 1 and nxt[0] - u[1] > 0.5):
                    flush()
            flush()
            # merge single-word leftovers into the previous chunk when possible
            merged = []
            for c in caps:
                if merged and len(c[1].split()) == 1 and len(merged[-1][1].split()) < 4 \
                        and not re.search(r"[.!?\u2026]$", merged[-1][1]):
                    merged[-1] = (merged[-1][0], merged[-1][1] + " " + c[1])
                else:
                    merged.append(c)
            caps = merged
            if self.cfg.get("who") == MAN:
                caps = [(c0, "\x02" + txt) for c0, txt in caps]
            if self.cfg.get("italic_from") is not None:
                ti = self.cue(self.cfg["italic_from"]) - 0.1
                caps = [(c0, "\x01" + re.sub(r"[{}\[\]]", "", txt) if c0 >= ti else txt) for c0, txt in caps]
        explicit = self.cfg.get("captions")
        if isinstance(explicit, list):          # extra timed captions, e.g. KNOCK. KNOCK.
            for spec, txt in explicit:
                caps.append((self.cue(spec), txt))
        return sorted(caps)


# ---------------------------------------------------------------- flicker timing
def flicker_windows(dur, seed):
    rng = random.Random(seed)
    out, t = [], 0.5
    while t < dur - 0.4:
        t += rng.uniform(0.35, 1.1)
        n = rng.randint(1, 3)
        for _ in range(n):
            ln = rng.uniform(0.05, 0.14)
            out.append((t, t + ln, rng.choice([0.15, 0.35, 0.5])))
            t += ln + rng.uniform(0.04, 0.1)
    return [w for w in out if w[1] < dur]


def flicker_level(t, wins):
    for a, b, lv in wins:
        if a <= t < b:
            return lv
    return 1.0




# ---------------------------------------------------------------- viewer choice + neon end card (from 7C)
EMOJI_FONTS = [("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf", 109),
               ("/System/Library/Fonts/Apple Color Emoji.ttc", 160),
               ("C:/Windows/Fonts/seguiemj.ttf", 109)]


def emoji_sprite(ch, height):
    """Color emoji from a system emoji font; falls back to a drawn arrow."""
    for path, size in EMOJI_FONTS:
        try:
            f = ImageFont.truetype(path, size)
            im = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
            ImageDraw.Draw(im).text((size, size), ch, font=f, embedded_color=True, anchor="mm")
            bb = im.getbbox()
            if bb:
                im = im.crop(bb)
                return im.resize((int(im.width * height / im.height), height), Image.LANCZOS)
        except Exception:  # noqa: BLE001
            continue
    im = Image.new("RGBA", (height * 2, height * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((height * 0.7, 0, height * 1.3, height * 1.1), fill=YELLOW)
    d.polygon([(0, height), (height * 2, height), (height, height * 2)], fill=YELLOW)
    return im.resize((height, height), Image.LANCZOS)


def choice_card(markup, border):
    CWd, CHt = 920, 230
    card = Image.new("RGBA", (CWd * SS, CHt * SS), (0, 0, 0, 0))
    c = SD(card)
    c.rect((12, 12, CWd - 12, CHt - 12), border, r=40)
    c.rect((22, 22, CWd - 22, CHt - 22), (22, 12, 26), r=32)
    card = card.resize((CWd, CHt), Image.LANCZOS)
    txt = None
    for size in (66, 60, 56):                   # keep short answers on one line
        one = render_markup(markup, size, 99999, stroke=0, shadow=False)
        if one.width <= CWd - 40:
            txt = one
            break
    txt = txt or render_markup(markup, 66, CWd - 80, stroke=0, shadow=False)
    card.paste(txt, (int(CWd / 2 - txt.width / 2), int(CHt / 2 - txt.height / 2)), txt)
    return colored_glow(card, border, radius=24, strength=0.8)


def choice_setup(sc):
    v = sc.visual
    cta_txt = render_markup(v["cta"], 52, 800, stroke=0, shadow=False, font_fn=bold)
    emo = emoji_sprite(v.get("cta_emoji", "\U0001F447"), 62)
    cta = Image.new("RGBA", (cta_txt.width + emo.width + 12, max(cta_txt.height, emo.height)), (0, 0, 0, 0))
    cta.paste(cta_txt, (0, (cta.height - cta_txt.height) // 2), cta_txt)
    cta.paste(emo, (cta_txt.width - 6, (cta.height - emo.height) // 2 - 4), emo)
    return {"title": render_markup(f"[{v['title']}]", 80, 1010, stroke=0, shadow=False),
            "a": choice_card(v["a"], RED), "b": choice_card(v["b"], YELLOW), "cta": cta,
            "t_a": sc.cue(v.get("a_at"), 1.0), "t_b": sc.cue(v.get("b_at"), 2.5),
            "t_cta": sc.cue(v.get("cta_at"), sc.voice_end - 1.5), "focus": (540, 900)}


def choice_frame(st, sc, t, f):
    img = Image.new("RGB", (W, H), (3, 2, 5))
    paste_pop(img, st["title"], W / 2, 330, f - 2)
    for key, cy in (("a", 760), ("b", 1060)):
        k = t - st["t_" + key]
        if k < 0:
            continue
        p = min(1, k / 0.35)
        e = 1 - (1 - p) ** 3
        sp = with_alpha(st[key], e)
        img.paste(sp, (int(W / 2 - sp.width / 2 + (1 - e) * 700), int(cy - sp.height / 2)), sp)
    paste_pop(img, st["cta"], W / 2, 1765, f - int(round(st["t_cta"] * FPS)))
    return img


def neon_setup(sc):
    v = sc.visual
    layer = Image.new("RGBA", (W, 760), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    sizes = [220, 118]
    ys = [300, 520]
    for txt, size, y in zip(v["lines"], sizes, ys):
        f = heavy(size)
        while f.getlength(txt) > 960 and size > 40:
            size -= 6
            f = heavy(size)
        d.text((W / 2, y), txt, font=f, fill=(255, 84, 104), anchor="mm", stroke_width=6, stroke_fill=(255, 150, 162))
    a = layer.split()[3]

    def glow_layer(radius, gain):
        g = Image.new("RGBA", layer.size, RED + (0,))
        g.putalpha(a.filter(ImageFilter.GaussianBlur(radius)).point(lambda x: min(255, int(x * gain))))
        return g
    rng = random.Random(21)
    flick, t = [], 1.2
    while t < sc.dur:
        t += rng.uniform(0.6, 1.8)
        flick.append((t, t + rng.uniform(0.04, 0.1)))
    return {"core": layer, "g1": glow_layer(16, 2.2), "g2": glow_layer(55, 3.0),
            "at": sc.cue(v.get("at"), 0.3), "flick": flick, "focus": (540, 900)}


def neon_frame(st, sc, t, f):
    img = Image.new("RGB", (W, H), BLACK)
    k = t - st["at"]
    if k < 0:
        return img
    on = 1.0
    if k < 0.45 and int(k * 22) % 3 == 1:          # sputters on like a neon tube
        on = 0.25
    if any(a <= t < b for a, b in st["flick"]):
        on = 0.4
    pulse = 0.78 + 0.22 * math.sin(2 * math.pi * 0.55 * k)
    y = int(900 - st["core"].height / 2)
    for key, a in (("g2", 0.9 * pulse * on), ("g1", pulse * on), ("core", 0.55 + 0.45 * on)):
        sp = with_alpha(st[key], a)
        img.paste(sp, (0, y), sp)
    return img



# =====================================================================
#  NIGHT SHIFT ART
# =====================================================================
POLO, POLO_D = (206, 38, 48), (156, 24, 34)
M_SKIN, M_SKIN_D = (150, 98, 70), (120, 76, 54)
M_HAIR, M_HAIR_L = (26, 18, 22), (52, 38, 44)
COAT, COAT_D, COAT_L = YELLOW, (206, 160, 34), (255, 232, 130)
WET_HAND = (168, 182, 172)
INK = (28, 26, 34)
FLUORO = (236, 255, 244)
TOP_Y = 1135                                  # counter top line in the counter scenes


def hand_font(size):
    for p in (os.path.join(HERE, "fonts", "PermanentMarker-Regular.ttf"),):
        if os.path.exists(p):
            return ImageFont.truetype(p, int(size))
    return italic(size)


def layer(draw_fn, h=H, w=W):
    """Draw with SD on a transparent supersampled canvas, return a downsampled RGBA layer."""
    im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    draw_fn(SD(im))
    return im.resize((w, h), Image.LANCZOS)


def blur(img, r):
    return img.filter(ImageFilter.GaussianBlur(r))


def darken(img, k):
    return Image.blend(Image.new("RGB", img.size, BLACK), img.convert("RGB"), k)


def tint(img, col, k):
    return Image.blend(img.convert("RGB"), Image.new("RGB", img.size, col), k)


# ---------------------------------------------------------------- Maya
def draw_maya(d, cx, cy, s=1.0, eyes="normal", look=(0, 0), mouth="flat", arms="counter"):
    S = s

    def P(x, y):
        return (cx + x * S, cy + y * S)

    def R(x0, y0, x1, y1):
        return (cx + x0 * S, cy + y0 * S, cx + x1 * S, cy + y1 * S)
    # hair puff (behind head)
    for x, y, r in ((0, -150, 98), (-74, -118, 62), (74, -118, 62), (-44, -206, 58), (44, -206, 58), (0, -222, 62),
                    (-96, -60, 34), (96, -60, 34)):
        d.circ(*P(x, y), r * S, M_HAIR)
    rng = random.Random(5)
    for _ in range(26):                                             # curl texture
        x, y = rng.uniform(-120, 120), rng.uniform(-270, -110)
        if (x / 125) ** 2 + ((y + 175) / 115) ** 2 < 1:
            d.arc(R(x - 16, y - 16, x + 16, y + 16), rng.randint(180, 260), rng.randint(300, 380), M_HAIR_L, 4 * S)
    d.rect(R(-62, -116, 62, -96), POLO_D, r=10 * S)                  # hair tie
    # body
    d.rect(R(-34, 60, 34, 126), M_SKIN_D)
    d.rect(R(-152, 100, 152, 560), POLO, r=84 * S)
    d.poly([P(-60, 96), P(0, 140), P(-12, 168), P(-80, 128)], POLO_D)  # collar
    d.poly([P(60, 96), P(0, 140), P(12, 168), P(80, 128)], POLO_D)
    d.rect(R(-9, 138, 9, 236), POLO_D, r=4 * S)
    for by in (170, 210):
        d.circ(*P(0, by), 5 * S, (240, 236, 230))
    # arms
    if arms == "counter":
        for sx in (-1, 1):
            d.line([P(sx * 128, 160), P(sx * 160, 330)], M_SKIN, 50 * S)
            d.ell(R(sx * 128 - 58 if sx > 0 else -188, 110, sx * 128 + 58 if sx < 0 else 188, 250), POLO)
            d.circ(*P(sx * 160, 336), 28 * S, M_SKIN)
    elif arms == "phone":
        for sx in (-1, 1):
            d.ell(R(sx * 128 - 58 if sx > 0 else -188, 110, sx * 128 + 58 if sx < 0 else 188, 250), POLO)
            d.line([P(sx * 150, 200), P(sx * 120, 330), P(sx * 46, 290)], M_SKIN, 48 * S)
        d.rect(R(-46, 214, 46, 318), (30, 30, 38), r=12 * S)
        d.rect(R(-38, 224, 38, 306), (170, 214, 255), r=7 * S)
        for i in range(4):
            d.rect(R(-28, 236 + i * 17, 20 - (i % 2) * 18, 245 + i * 17), (90, 140, 220), r=3 * S)
        d.circ(*P(-50, 300), 22 * S, M_SKIN)
        d.circ(*P(50, 300), 22 * S, M_SKIN)
    elif arms == "chest":
        d.ell(R(70, 110, 188, 250), POLO)
        d.line([P(150, 200), P(166, 420)], M_SKIN, 48 * S)
        d.ell(R(-188, 110, -70, 250), POLO)
        d.line([P(-150, 200), P(-120, 360), P(-66, 236)], M_SKIN, 48 * S)
        d.ell(R(-104, 196, -36, 262), M_SKIN)                         # hand flat on her chest
        for k in range(4):
            d.rect(R(-102 + k * 15, 180, -90 + k * 15, 230), M_SKIN, r=6 * S)
    if arms != "counter":
        d.rect(R(14, 172, 112, 210), YELLOW, r=9 * S)                # GAS & GO logo
        d.text(P(63, 191), STORE, ("heavy", 14 * S), POLO_D)
    else:
        d.rect(R(10, 172, 100, 208), YELLOW, r=9 * S)
        d.text(P(55, 190), STORE, ("heavy", 13 * S), POLO_D)
    # head
    for sx in (-1, 1):
        d.circ(*P(sx * 92, 14), 21 * S, M_SKIN_D)
    d.circ(*P(0, 0), 96 * S, M_SKIN)
    d.ell(R(-104, -112, 104, -22), M_HAIR)
    d.ell(R(-90, -64, 90, 98), M_SKIN)
    d.circ(*P(-96, -34), 24 * S, M_HAIR)
    d.circ(*P(96, -34), 24 * S, M_HAIR)
    for sx in (-1, 1):
        d.circ(*P(sx * 58, 46), 17 * S, (196, 96, 86, 70))
    lx, ly = look
    for ex in (-36, 36):
        if eyes == "closed":
            d.arc(R(ex - 18, -4, ex + 18, 22), 20, 160, INK, 5 * S)
            continue
        ew, eh, pr = (24, 29, 8) if eyes == "wide" else (18, 22, 10)
        d.ell(R(ex - ew, 10 - eh, ex + ew, 10 + eh), (248, 248, 250))
        d.circ(*P(ex + lx * 7, 10 + ly * 8), pr * S, INK)
        d.circ(*P(ex + lx * 7 - 3, 6 + ly * 8), 3 * S, WHITE)
        if eyes == "bored":                                          # heavy lids
            d.rect(R(ex - 26, -24, ex + 26, 9), M_SKIN)
            d.line([P(ex - 20, 9), P(ex + 20, 9)], INK, 5 * S)
    by = {"wide": -46, "bored": -20}.get(eyes, -30)
    d.line([P(-56, by + 6), P(-18, by)], M_HAIR, 7 * S)
    d.line([P(18, by), P(56, by + 6)], M_HAIR, 7 * S)
    d.ell(R(-9, 38, 9, 54), M_SKIN_D)
    if mouth == "o":
        d.ell(R(-12, 64, 12, 92), (70, 26, 34))
    elif mouth == "frown":
        d.arc(R(-20, 70, 20, 94), 200, 340, (80, 30, 36), 5 * S)
    else:
        d.line([P(-17, 74), P(17, 74)], (80, 30, 36), 5 * S)


# ---------------------------------------------------------------- the man in the yellow raincoat
def draw_man(d, cx, top, h, eyes=0.0, arms="down"):
    """Tall man, hood up, face in total shadow. top = top of the hood, h = full height."""
    u = h / 1000

    def P(x, y):
        return (cx + x * u, top + y * u)

    def R(x0, y0, x1, y1):
        return (cx + x0 * u, top + y0 * u, cx + x1 * u, top + y1 * u)
    d.rect(R(-70, 900, -14, 1000), (30, 28, 34), r=10 * u)              # boots
    d.rect(R(14, 900, 70, 1000), (30, 28, 34), r=10 * u)
    d.poly([P(-120, 160), P(120, 160), P(200, 920), P(-200, 920)], COAT)  # coat
    d.poly([P(40, 160), P(120, 160), P(200, 920), P(70, 920)], COAT_D)
    d.line([P(0, 230), P(0, 915)], COAT_D, 6 * u)
    for y in (330, 470, 610, 750):
        d.rect(R(-24, y, -6, y + 34), (90, 70, 30), r=4 * u)
    if arms == "down":
        d.poly([P(-118, 170), P(-160, 190), P(-210, 640), P(-150, 650)], COAT)
        d.poly([P(118, 170), P(160, 190), P(210, 640), P(150, 650)], COAT_D)
        d.ell(R(-212, 630, -148, 720), WET_HAND)
        d.ell(R(148, 630, 212, 720), WET_HAND)
    # hood
    d.ell(R(-150, 0, 150, 300), COAT)
    d.poly([P(-150, 150), P(150, 150), P(130, 230), P(-130, 230)], COAT)
    d.ell(R(40, 10, 150, 290), COAT_D)
    d.ell(R(-108, 52, 108, 262), (150, 112, 22))
    d.ell(R(-92, 64, 92, 258), (8, 6, 10))
    for x, y0, y1 in ((-100, 40, 140), (-60, 10, 60), (70, 30, 120), (-170, 300, 520), (150, 360, 600)):
        d.line([P(x, y0), P(x + 4, y1)], (255, 246, 200, 120), 5 * u)  # wet streaks
    if eyes > 0:
        for ex in (-30, 30):
            d.glow(*P(ex, 150), 26 * u, (200, 220, 210), 0.25 * eyes)
            d.circ(*P(ex, 150), 6.5 * u, (215, 225, 220, int(200 * eyes)))


def man_layer(cx, top, h, eyes=0.0):
    return layer(lambda d: draw_man(d, cx, top, h, eyes))


class Drips:
    """Water drops falling from fixed points, drawn at 1x every frame."""

    def __init__(self, points, floor, seed=1, rate=1.6):
        rng = random.Random(seed)
        self.drops = []
        for x, y in points:
            t = rng.uniform(0, 0.8)
            while t < 40:
                self.drops.append((t, x + rng.uniform(-6, 6), y, floor + rng.uniform(-10, 10)))
                t += rng.uniform(0.5, 1.4) / rate

    def draw(self, img, t, alpha=1.0, dx=0, dy=0):
        d = ImageDraw.Draw(img, "RGBA")
        for t0, x, y0, fl in self.drops:
            k = t - t0
            if k < 0 or k > 1.2:
                continue
            grow = min(1, k / 0.25)
            y = y0 + (0 if k < 0.25 else 900 * (k - 0.25) ** 2)
            if y > fl:
                sk = (y - fl) / 140
                if sk < 1:
                    r = 6 + 22 * sk
                    d.ellipse((x + dx - r, fl + dy - r * 0.25, x + dx + r, fl + dy + r * 0.25),
                              outline=(220, 240, 255, int(160 * (1 - sk) * alpha)), width=2)
                continue
            r = 4 + 3 * grow
            d.ellipse((x + dx - r * 0.7, y + dy - r * 1.4, x + dx + r * 0.7, y + dy + r * 0.8),
                      fill=(200, 230, 255, int(210 * alpha)))
            d.ellipse((x + dx - 1.5, y + dy - r * 0.6, x + dx + 1.5, y + dy), fill=(255, 255, 255, int(230 * alpha)))


# ---------------------------------------------------------------- Rick, customers
def draw_rick(d, cx, cy, s=1.0):
    S = s

    def P(x, y):
        return (cx + x * S, cy + y * S)

    def R(x0, y0, x1, y1):
        return (cx + x0 * S, cy + y0 * S, cx + x1 * S, cy + y1 * S)
    skin, skin_d = (230, 184, 150), (196, 148, 118)
    jacket, jacket_d = (112, 78, 50), (84, 56, 36)
    d.rect(R(-170, 100, 190, 900), jacket, r=90 * S)
    d.rect(R(60, 100, 190, 900), jacket_d, r=60 * S)
    d.poly([P(-70, 96), P(10, 150), P(-30, 260), P(-110, 130)], jacket_d)     # collar
    d.poly([P(60, 96), P(10, 150), P(50, 260), P(120, 130)], jacket_d)
    d.line([P(10, 150), P(14, 900)], (60, 40, 26), 6 * S)
    d.rect(R(-40, 60, 40, 120), skin_d)
    d.line([P(-110, 190), P(-190, 330), P(-260, 360)], jacket, 74 * S)          # arm to the counter
    d.circ(*P(-272, 366), 34 * S, skin)
    d.arc(R(-330, 330, -270, 390), 0, 360, (190, 190, 200), 6 * S)              # key ring
    for k, (x, y, a) in enumerate(((-318, 392, 0), (-296, 398, 1), (-336, 384, 2))):
        d.rect(R(x - 7, y, x + 7, y + 46), ((214, 190, 120), (190, 194, 204), (160, 160, 172))[a], r=4 * S)
    # head, turned to the left (toward the door)
    d.circ(*P(70, 10), 26 * S, skin_d)                                         # ear
    d.circ(*P(0, 0), 104 * S, skin)
    d.ell(R(40, -20, 110, 70), (120, 100, 90))                                 # fringe at the back
    d.ell(R(-160, -10, -86, 46), skin)                                          # nose
    d.ell(R(-60, -86, 10, -50), (255, 255, 255, 90))                            # shine
    for ex in (-96, -38):
        d.ell(R(ex - 16, -6, ex + 16, 18), (245, 240, 236))
        d.circ(*P(ex - 8, 10), 7 * S, INK)
        d.rect(R(ex - 20, -14, ex + 20, 5), skin)                                # half-closed, tired
        d.line([P(ex - 18, 5), P(ex + 18, 5)], (90, 60, 46), 5 * S)
        d.arc(R(ex - 16, 12, ex + 16, 34), 20, 160, skin_d, 4 * S)               # bags
    d.line([P(-120, -28), P(-76, -32)], (110, 80, 56), 8 * S)
    d.line([P(-56, -32), P(-18, -28)], (110, 80, 56), 8 * S)
    d.ell(R(-172, 40, -50, 88), (110, 74, 46))                                  # mustache
    d.ell(R(-150, 30, -84, 70), (126, 88, 56))


def draw_trucker(d, cx, cy, s=1.0):
    S = s

    def P(x, y):
        return (cx + x * S, cy + y * S)

    def R(x0, y0, x1, y1):
        return (cx + x0 * S, cy + y0 * S, cx + x1 * S, cy + y1 * S)
    d.rect(R(-220, 110, 220, 900), (150, 40, 44), r=100 * S)                  # plaid back
    for x in range(-200, 220, 70):
        d.rect(R(x, 110, x + 18, 900), (90, 20, 28, 150))
    for y in range(140, 900, 70):
        d.rect(R(-220, y, 220, y + 16), (90, 20, 28, 150))
    d.line([P(170, 180), P(300, 80), P(360, 40)], (150, 40, 44), 80 * S)       # arm paying
    d.circ(*P(372, 30), 36 * S, (210, 160, 124))
    d.rect(R(350, -30, 470, 20), (110, 170, 110), r=4 * S)                     # cash
    d.rect(R(362, -20, 458, 10), (90, 150, 92), r=3 * S)
    d.rect(R(-46, 60, 46, 130), (196, 148, 118))
    d.circ(*P(0, 0), 96 * S, (196, 148, 118))
    d.ell(R(-104, -98, 104, 20), (40, 60, 120))                                # cap (back)
    d.rect(R(-104, -30, 104, 16), (40, 60, 120))
    d.rect(R(-40, -14, 40, 6), (230, 230, 230), r=4 * S)                       # strap


def draw_kid(d, cx, cy, s=1.0, col=(70, 120, 220), cup=(230, 40, 60)):
    S = s

    def P(x, y):
        return (cx + x * S, cy + y * S)

    def R(x0, y0, x1, y1):
        return (cx + x0 * S, cy + y0 * S, cx + x1 * S, cy + y1 * S)
    d.rect(R(-90, 70, 90, 420), col, r=50 * S)
    d.circ(*P(0, 0), 74 * S, (210, 160, 124))
    d.ell(R(-80, -80, 80, -6), (60, 40, 30))
    d.circ(*P(32, 6), 9 * S, INK)                                               # side view, walking right
    d.arc(R(30, 22, 58, 44), 0, 120, (90, 40, 40), 4 * S)
    d.line([P(20, 140), P(90, 200)], col, 40 * S)
    d.rect(R(76, 150, 126, 230), cup, r=8 * S)                                  # slushie
    d.ell(R(72, 136, 130, 166), (255, 255, 255))
    d.line([P(108, 150), P(118, 96)], (255, 255, 255), 6 * S)


# ---------------------------------------------------------------- the store inside
def interior_back():
    img, d = canvas()
    d.grad((0, 0, W, TOP_Y + 40), (204, 228, 214), (166, 192, 180))
    d.rect((0, 0, W, 160), (122, 140, 132))
    for x in (90, 610):
        d.rect((x - 10, 92, x + 390, 134), (96, 110, 104), r=10)
        d.rect((x, 100, x + 380, 126), FLUORO, r=10)
    # back door to the freezer hallway
    d.rect((24, 470, 236, TOP_Y), (120, 132, 130), r=6)
    d.rect((40, 486, 220, TOP_Y), (150, 162, 160), r=4)
    d.rect((60, 560, 200, 610), (250, 250, 240), r=4)
    d.text((130, 576), "EMPLOYEES", ("heavy", 22), (180, 30, 40))
    d.text((130, 598), "ONLY", ("heavy", 22), (180, 30, 40))
    d.rect((186, 800, 206, 860), (90, 96, 100), r=6)
    # cigarette / snack rack
    rng = random.Random(7)
    d.rect((280, 300, 1040, 760), (66, 70, 80), r=10)
    cols = [(220, 50, 50), (240, 240, 236), (40, 90, 200), (250, 200, 40), (40, 150, 90), (30, 30, 34),
            (240, 120, 30), (130, 60, 170)]
    for y in range(320, 740, 84):
        d.rect((290, y + 66, 1030, y + 76), (44, 46, 54))
        x = 300
        while x < 1000:
            c = rng.choice(cols)
            d.rect((x, y, x + 36, y + 64), c, r=3)
            d.rect((x, y + 8, x + 36, y + 18), (255, 255, 255, 120))
            x += 44
    d.rect((860, 780, 1040, 930), (30, 30, 36), r=10)                         # coffee machine
    d.circ(900, 820, 8, (255, 60, 60))
    d.rect((880, 850, 1020, 900), (60, 60, 70), r=6)
    d.rect((240, 930, W, 960), (130, 140, 140))                               # back counter
    d.rect((240, 960, W, TOP_Y), (104, 114, 116))
    img = down(img)
    glow(img, 290, 113, 300, (230, 255, 240), 0.55)
    glow(img, 800, 113, 300, (230, 255, 240), 0.55)
    return img


def counter_front(register=True, candy=True):
    def fn(d):
        d.rect((0, TOP_Y, W, TOP_Y + 50), (226, 230, 222))
        d.rect((0, TOP_Y + 44, W, TOP_Y + 56), (170, 176, 170))
        d.grad((0, TOP_Y + 56, W, H), (70, 76, 92), (40, 44, 58))
        d.rect((0, TOP_Y + 120, W, TOP_Y + 162), POLO)
        d.rect((0, TOP_Y + 162, W, TOP_Y + 172), YELLOW)
        for x in range(0, W, 270):
            d.rect((x, TOP_Y + 172, x + 4, H), (30, 32, 44))
        if candy:
            d.rect((40, TOP_Y - 96, 250, TOP_Y + 4), (200, 60, 60), r=8)
            rng = random.Random(3)
            for x in range(54, 236, 30):
                d.rect((x, TOP_Y - 84, x + 24, TOP_Y - 10),
                       rng.choice([(250, 200, 40), (60, 120, 220), (240, 240, 236), (40, 150, 90)]), r=4)
        if register:
            d.rect((740, TOP_Y - 120, 1010, TOP_Y + 4), (54, 58, 66), r=14)
            d.rect((760, TOP_Y - 96, 990, TOP_Y - 40), (40, 44, 50), r=8)
            for i in range(4):
                for j in range(2):
                    d.rect((770 + i * 54, TOP_Y - 90 + j * 26, 812 + i * 54, TOP_Y - 70 + j * 26),
                           (90, 96, 104), r=4)
            d.rect((850, TOP_Y - 190, 880, TOP_Y - 118), (54, 58, 66))
            d.rect((770, TOP_Y - 330, 980, TOP_Y - 186), (40, 44, 50), r=12)
            d.rect((786, TOP_Y - 316, 964, TOP_Y - 200), (40, 120, 84), r=6)
            d.text((875, TOP_Y - 270), "$0.00", ("mono", 40), (160, 255, 190))
    return layer(fn)


def fluoro_grade(img):
    """Harsh pale green-white fluorescent look."""
    g = Image.blend(img.convert("RGB"), Image.new("RGB", img.size, (210, 255, 225)), 0.07)
    return g


def store_scene(maya=None, front=True, register=True, extra_back=None, extra_front=None):
    """Composite: back wall + Maya + counter + foreground drawings. Returns RGB."""
    img = interior_back()
    if extra_back:
        img.paste(extra_back, (0, 0), extra_back)
    if maya:
        m = layer(lambda d: draw_maya(d, **maya))
        img.paste(m, (0, 0), m)
    if front:
        c = counter_front(register=register)
        img.paste(c, (0, 0), c)
    if extra_front:
        img.paste(extra_front, (0, 0), extra_front)
    return fluoro_grade(img)


def blink_times(dur, seed):
    rng = random.Random(seed)
    out, t = [], rng.uniform(0.8, 1.8)
    while t < dur:
        out.append(t)
        t += rng.uniform(2.2, 3.8)
    return out


# ---------------------------------------------------------------- 1, 10: outside
CANOPY_LIGHTS = [130, 310, 490, 670]


def exterior_parts(lights_on, sign_on=True):
    img, d = canvas()
    rng = random.Random(11)
    d.grad((0, 0, W, 1280), (8, 10, 34), (54, 30, 84))
    for _ in range(80):
        d.circ(rng.uniform(0, W), rng.uniform(0, 820), rng.uniform(1, 2.6), (225, 225, 255, rng.randint(60, 200)))
    d.circ(170, 240, 46, (236, 232, 210))
    d.circ(190, 228, 40, (16, 14, 44))
    for x0, x1, top in ((0, 260, 1040), (230, 520, 1080), (820, W, 1000)):       # far trees
        d.ell((x0, top, x1, top + 300), (20, 18, 46))
    d.rect((0, 1170, W, 1290), (24, 22, 46))
    # store
    d.rect((540, 860, 1080, 1290), (64, 60, 86))
    d.rect((540, 830, 1080, 880), (90, 30, 40))
    d.rect((560, 940, 1060, 1260), (198, 234, 214))
    for x in (690, 820, 950):
        d.rect((x, 940, x + 10, 1260), (64, 60, 86))
    for x0 in (580, 710, 840, 970):
        for y in (1010, 1100, 1190):
            d.rect((x0, y, x0 + 90, y + 12), (120, 150, 140))
            for k in range(5):
                d.rect((x0 + 4 + k * 17, y - 34, x0 + 16 + k * 17, y), (150, 170, 160))
    # sign on the roof
    d.rect((690, 560, 700, 830), (40, 38, 52))
    d.rect((900, 560, 910, 830), (40, 38, 52))
    d.rect((590, 420, 1010, 560), (30, 26, 40), r=18)
    d.rect((600, 430, 1000, 550), (60, 20, 30) if not sign_on else (120, 18, 32), r=14)
    d.text((800, 492), STORE, ("heavy", 76), (255, 120, 120) if sign_on else (110, 50, 60))
    # lot + road
    d.grad((0, 1290, W, 1560), (44, 42, 62), (34, 32, 50))
    d.rect((0, 1560, W, H), (20, 18, 30))
    for x in range(30, W, 220):
        d.rect((x, 1720, x + 120, 1734), (120, 110, 70), r=5)
    # canopy + pumps
    for px in (120, 720):
        d.rect((px - 16, 700, px + 16, 1330), (150, 150, 165))
    for i, px in enumerate((260, 560)):
        d.rect((px - 90, 1300, px + 90, 1340), (110, 110, 124), r=6)
        d.rect((px - 60, 1050, px + 60, 1310), (236, 236, 240), r=12)
        d.rect((px - 60, 1050, px + 60, 1100), POLO, r=12)
        d.rect((px - 40, 1130, px + 40, 1190), (40, 50, 60), r=6)
        d.rect((px - 30, 1140, px + 30, 1180), (90, 200, 140) if lights_on else (40, 70, 60), r=4)
        d.line([(px + 60, 1160), (px + 86, 1200), (px + 80, 1290)], (30, 30, 36), 8)
    d.rect((40, 610, 800, 700), (240, 240, 244))
    d.rect((40, 640, 800, 670), POLO)
    d.rect((40, 690, 800, 712), (150, 150, 160))
    for i, lx in enumerate(CANOPY_LIGHTS):
        on = lights_on[i]
        d.rect((lx - 70, 708, lx + 70, 722), (250, 255, 250) if on else (80, 80, 90), r=6)
    img = down(img)
    glow(img, 820, 1090, 330, (200, 255, 220), 0.35)
    if sign_on:
        glow(img, 800, 490, 240, (255, 60, 80), 0.6)
    for i, lx in enumerate(CANOPY_LIGHTS):
        if lights_on[i]:
            glow(img, lx, 740, 90, (240, 255, 245), 0.6)
            cone = Image.new("L", (W, H), 0)
            ImageDraw.Draw(cone).polygon([(lx - 70, 722), (lx + 70, 722), (lx + 170, 1360), (lx - 170, 1360)], fill=42)
            cone = cone.filter(ImageFilter.GaussianBlur(30))
            img = Image.composite(Image.new("RGB", (W, H), (235, 250, 240)), img, cone)
            glow(img, lx, 1330, 150, (220, 240, 230), 0.28)
    return img


def exterior_setup(sc):
    v = sc.visual
    st = {"focus": (560, 1000)}
    if v.get("lights_out"):
        off = np.asarray(exterior_parts([0, 0, 0, 0]), np.float32)
        diffs = []
        for i in range(4):
            on = [0, 0, 0, 0]
            on[i] = 1
            diffs.append(np.asarray(exterior_parts(on), np.float32) - off)
        st.update(off=off, diffs=diffs, outs=[sc.cue(c) for c in v["lights_out"]])
    else:
        st["on"] = exterior_parts([1, 1, 1, 1])
        if v.get("sign_flicker"):
            st["dim"] = exterior_parts([1, 1, 1, 1], sign_on=False)
            st["wins"] = flicker_windows(sc.dur, 2)
    return st


def exterior_frame(st, sc, t, f):
    if "off" in st:
        a = st["off"].copy()
        for i, d in enumerate(st["diffs"]):
            if t < st["outs"][i]:
                a += d
            elif t < st["outs"][i] + 0.12:                # dies with a tiny stutter
                a += d * (0.5 if f % 2 else 0.15)
        return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    if "dim" in st and flicker_level(t, st["wins"]) < 1:
        return st["dim"].copy()
    return st["on"].copy()


# ---------------------------------------------------------------- 2: Rick leaves
def rick_setup(sc):
    base = store_scene(maya=dict(cx=700, cy=TOP_Y - 330, look=(-1, 0.2), eyes="normal", mouth="flat"))
    rick = layer(lambda d: draw_rick(d, 380, 780, 0.95))
    return {"base": base, "rick": rick, "focus": (480, 900),
            "blinks": blink_times(sc.dur, 2),
            "maya_closed": layer(lambda d: draw_maya(d, 700, TOP_Y - 330, look=(-1, 0.2), eyes="closed"))}


def maya_blink(img, st, t, cy_box):
    for b in st.get("blinks", []):
        if b <= t < b + 0.12:
            m = st["maya_closed"]
            box = cy_box
            img.paste(m.crop(box), box[:2], m.crop(box))


def rick_frame(st, sc, t, f):
    img = st["base"].copy()
    maya_blink(img, st, t, (560, 700, 840, 860))
    dx = -int(50 * min(1, t / sc.dur) ** 1.5)
    img.paste(st["rick"], (dx, 0), st["rick"])
    return img


# ---------------------------------------------------------------- 3, 11: register close-up with the note
def note_sprite(text_lines, w=360, h=360, size=64):
    im = Image.new("RGBA", (w + 40, h + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((26, 30, w + 26, h + 30), fill=(0, 0, 0, 70))
    d.rectangle((20, 20, w + 20, h + 20), fill=(255, 222, 74))
    d.rectangle((20, 20, w + 20, 66), fill=(244, 206, 56))
    f = hand_font(size)
    y = 20 + h / 2 - (len(text_lines) - 1) * size * 0.58
    for ln in text_lines:
        d.text((20 + w / 2, y), ln, font=f, fill=INK, anchor="mm")
        y += size * 1.16
    d.line((60, y - size * 0.45, w - 20, y - size * 0.5), fill=RED, width=6)
    return im.filter(ImageFilter.GaussianBlur(0.4))


def register_closeup(screen):
    img, d = canvas()
    d.grad((0, 0, W, H), (170, 196, 182), (120, 140, 132))
    img = down(img)
    back = interior_back().resize((W, H))
    img = Image.blend(img, blur(back, 18), 0.6)

    def fn(d):
        d.rect((0, 1280, W, H), (226, 230, 222))
        d.rect((0, 1280, W, 1296), (250, 252, 248))
        d.rect((120, 840, 960, 1320), (54, 58, 66), r=30)
        d.rect((120, 1240, 960, 1320), (40, 44, 50), r=20)
        d.rect((150, 1250, 930, 1300), (64, 68, 76), r=10)
        d.rect((500, 1262, 580, 1284), (30, 32, 36), r=6)
        for i in range(4):
            for j in range(4):
                d.rect((600 + i * 82, 880 + j * 82, 668 + i * 82, 946 + j * 82), (96, 102, 112), r=10)
                d.rect((600 + i * 82, 880 + j * 82, 668 + i * 82, 900 + j * 82), (120, 126, 136), r=10)
        d.rect((660, 1210, 900, 1236), (24, 26, 30), r=4)
        d.rect((500, 760, 580, 850), (54, 58, 66))
        d.rect((200, 330, 880, 780), (40, 44, 50), r=26)
        d.rect((232, 362, 848, 748), (20, 24, 26), r=12)
    lay = layer(fn)
    img.paste(lay, (0, 0), lay)
    img = fluoro_grade(img)
    return img


SCREEN = (232, 362, 848, 748)


def screen_img(kind, blink=True):
    x0, y0, x1, y1 = SCREEN
    w, h = x1 - x0, y1 - y0
    if kind == "locked":
        im = grad_img(w, h, (150, 10, 24), (90, 4, 14)).convert("RGBA")
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((w / 2 - 60, 60, w / 2 + 60, 190), 18, fill=(255, 220, 220))
        d.arc((w / 2 - 44, 6, w / 2 + 44, 110), 180, 360, fill=(255, 220, 220), width=20)
        d.ellipse((w / 2 - 14, 104, w / 2 + 14, 132), fill=(150, 10, 24))
        d.rectangle((w / 2 - 6, 120, w / 2 + 6, 160), fill=(150, 10, 24))
        if blink:
            d.text((w / 2, 280), "LOCKED", font=mono(96), fill=(255, 230, 230), anchor="mm")
        d.text((w / 2, 350), "TRANSACTIONS DISABLED", font=mono(28), fill=(255, 160, 170), anchor="mm")
        return im
    im = grad_img(w, h, (30, 110, 76), (18, 80, 54)).convert("RGBA")
    d = ImageDraw.Draw(im)
    d.text((30, 40), "GAS & GO  REG 01", font=mono(30), fill=(170, 255, 200), anchor="ls")
    d.line((30, 58, w - 30, 58), fill=(120, 220, 160), width=3)
    d.text((w / 2, 190), "$0.00", font=mono(110), fill=(190, 255, 210), anchor="mm")
    d.text((w / 2, 300), "READY", font=mono(44), fill=(150, 240, 180), anchor="mm")
    return im


def note_setup(sc):
    base = register_closeup("ready")
    base.paste(screen_img("ready"), SCREEN[:2], screen_img("ready"))
    note = note_sprite(["NIGHT", "SHIFT", "RULES"], 400, 400, 92).rotate(-6, resample=Image.BICUBIC, expand=True)
    base.paste(note, (90, 820), note)
    return {"base": base, "focus": (330, 1050)}


def note_frame(st, sc, t, f):
    return st["base"].copy()


def register_setup(sc):
    base = register_closeup("ready")
    note = note_sprite(["NIGHT", "SHIFT", "RULES"], 400, 400, 92).rotate(-6, resample=Image.BICUBIC, expand=True)
    base.paste(note, (90, 820), note)
    return {"base": base, "ready": screen_img("ready"), "lock": [screen_img("locked", True), screen_img("locked", False)],
            "t_lock": sc.cue(sc.visual.get("lock"), 1.5), "focus": (540, 560)}


def register_frame(st, sc, t, f):
    img = st["base"].copy()
    if t < st["t_lock"]:
        img.paste(st["ready"], SCREEN[:2], st["ready"])
    else:
        k = t - st["t_lock"]
        sp = st["lock"][0 if k < 0.6 or int(k * 2.5) % 2 == 0 else 1]
        img.paste(sp, SCREEN[:2], sp)
        glow(img, 540, 555, 380, (255, 30, 50), 0.35)
    return img


# ---------------------------------------------------------------- 4-6: rule sticky notes
def rule_setup(sc):
    v = sc.visual
    back = store_scene(maya=dict(cx=520, cy=TOP_Y - 330, eyes="normal", look=(0, 1)))
    bg = darken(blur(back, 22), 0.45)
    NW = 900
    note = Image.new("RGBA", (NW + 60, NW + 60), (0, 0, 0, 0))
    nd = ImageDraw.Draw(note)
    nd.rectangle((44, 50, NW + 44, NW + 50), fill=(0, 0, 0, 90))
    note = blur(note, 14)
    nd = ImageDraw.Draw(note)
    nd.rectangle((30, 30, NW + 30, NW + 30), fill=(255, 222, 74))
    nd.rectangle((30, 30, NW + 30, 150), fill=(246, 208, 58))
    nd.polygon([(NW + 30, NW - 40), (NW + 30, NW + 30), (NW - 40, NW + 30)], fill=(232, 192, 50))
    nd.rectangle((NW / 2 - 110, 10, NW / 2 + 170, 74), fill=(255, 255, 255, 120))     # tape
    # handwriting
    f = hand_font(100)
    size = 100
    while True:
        f = hand_font(size)
        words, lines, cur = v["text"].split(), [], ""
        for w in words:
            if cur and f.getlength(cur + " " + w) > NW - 150:
                lines.append(cur)
                cur = w
            else:
                cur = (cur + " " + w).strip()
        lines.append(cur)
        if len(lines) * size * 1.18 <= NW - 260 or size < 60:
            break
        size -= 6
    text = Image.new("RGBA", note.size, (0, 0, 0, 0))
    td = ImageDraw.Draw(text)
    lh = size * 1.2
    y0 = 30 + 150 + (NW - 150 - 80 - len(lines) * lh) / 2 + lh / 2
    spans = []
    for i, ln in enumerate(lines):
        x0 = 30 + 75
        y = y0 + i * lh
        td.text((x0, y), ln, font=f, fill=INK, anchor="lm")
        spans.append((x0, x0 + f.getlength(ln), y - lh / 2, y + lh / 2))
    ul = spans[-1]
    return {"bg": bg, "note": note, "text": text, "spans": spans, "ul": (ul[0], ul[1], ul[3] - 4),
            "t0": sc.cue(v.get("write_from"), 0.6), "t1": max(sc.cue(v.get("write_from"), 0.6) + 0.8,
                                                              sc.voice_end - 0.15),
            "tilt": v.get("tilt", -3), "focus": (540, 860)}


def rule_frame(st, sc, t, f):
    img = st["bg"].copy()
    note = st["note"].copy()
    tot = sum(s[1] - s[0] for s in st["spans"])
    p = min(1, max(0, (t - st["t0"]) / (st["t1"] - st["t0"])))
    ink = p * tot
    mask = Image.new("L", note.size, 0)
    md = ImageDraw.Draw(mask)
    for x0, x1, y0, y1 in st["spans"]:
        wdt = x1 - x0
        if ink <= 0:
            break
        md.rectangle((0, y0 - 30, x0 + min(wdt, ink) + (40 if ink >= wdt else 0), y1 + 30), fill=255)
        ink -= wdt
    note.paste(st["text"], (0, 0), Image.composite(st["text"], Image.new("RGBA", note.size, (0, 0, 0, 0)), mask))
    k = t - st["t1"]
    if k > 0:                                                    # red underline at the end
        x0, x1, y = st["ul"]
        q = min(1, k / 0.35)
        nd = ImageDraw.Draw(note)
        pts = []
        for i in range(41):
            u = i / 40
            if u > q:
                break
            pts.append((x0 - 10 + (x1 - x0 + 20) * u, y + 18 + 5 * math.sin(u * 9)))
        if len(pts) > 1:
            nd.line(pts, fill=RED, width=12, joint="curve")
    pop = min(1, t / 0.25)
    s = 0.9 + 0.1 * (1 - (1 - pop) ** 3)
    rot = note.rotate(st["tilt"], resample=Image.BICUBIC, expand=True)
    rot = rot.resize((int(rot.width * s), int(rot.height * s)), Image.BICUBIC)
    img.paste(rot, (int(540 - rot.width / 2), int(820 - rot.height / 2)), rot)
    return img


# ---------------------------------------------------------------- 7: boring hours
def bored_setup(sc):
    base = store_scene(maya=dict(cx=560, cy=TOP_Y - 330, eyes="bored", look=(0, 1), mouth="flat", arms="phone"))
    glow(base, 560, TOP_Y - 120, 150, (150, 200, 255), 0.35)
    trucker = layer(lambda d: draw_trucker(d, 170, 1180, 0.95))
    kids = [layer(lambda d: draw_kid(d, 0 + 540, 1150, 0.95, (70, 120, 220), (230, 40, 60)), h=H),
            layer(lambda d: draw_kid(d, 0 + 540, 1210, 0.85, (60, 170, 110), (60, 120, 240)), h=H)]
    return {"base": base, "trucker": trucker, "kids": kids, "t_k": sc.cue("two", 2.5), "focus": (560, 900),
            "t_tr": sc.cue("trucker", 1.5)}


def bored_frame(st, sc, t, f):
    img = st["base"].copy()
    k = t - st["t_tr"] + 0.4
    if k > -0.5:
        a = min(1, (k + 0.5) / 0.4) * (1 if t < st["t_k"] + 0.6 else max(0, 1 - (t - st["t_k"] - 0.6) / 0.4))
        if a > 0:
            sp = with_alpha(st["trucker"], a)
            img.paste(sp, (int(-60 * (1 - min(1, (k + 0.5) / 0.6))), 0), sp)
    k = t - st["t_k"] + 0.3
    if k > 0:
        for i, sp in enumerate(st["kids"]):
            x = -620 + 300 * i + k * 520
            img.paste(sp, (int(x), int(-abs(math.sin(k * 7 + i)) * 10)), sp)
    return img


# ---------------------------------------------------------------- 8, 13: security monitor
CAMS = [("CAM 1  PUMPS", (100, 370)), ("CAM 2  AISLE 3", (550, 370)), ("CAM 3  REGISTER", (100, 820)),
        ("CAM 4  FREEZER", (550, 820))]
CW = 430


def cam_view(i, fog=0.0, hand=False, man=False):
    def fn(d):
        if i == 0:
            d.grad((0, 0, CW, CW), (20, 22, 30), (60, 60, 70))
            d.rect((0, 40, CW, 90), (200, 200, 205))
            for px in (110, 300):
                d.rect((px - 40, 190, px + 40, 330), (210, 210, 215), r=8)
                d.rect((px - 40, 190, px + 40, 220), (120, 120, 125), r=8)
            d.rect((0, 340, CW, 350), (110, 110, 120))
            for x in range(20, CW, 90):
                d.line([(x, 360), (x - 40, CW)], (130, 130, 140), 4)
        elif i == 1:
            d.rect((0, 0, CW, CW), (190, 196, 192))
            d.poly([(0, 0), (150, 140), (150, 300), (0, CW)], (120, 126, 124))
            d.poly([(CW, 0), (280, 140), (280, 300), (CW, CW)], (120, 126, 124))
            for k in range(6):
                y = 30 + k * 64
                d.line([(0, y), (150, 140 + k * 26)], (70, 74, 74), 4)
                d.line([(CW, y), (280, 140 + k * 26)], (70, 74, 74), 4)
            d.poly([(150, 300), (280, 300), (CW, CW), (0, CW)], (160, 166, 162))
        elif i == 2:
            d.rect((0, 0, CW, CW), (176, 184, 180))
            d.poly([(0, 230), (CW, 190), (CW, 300), (0, 360)], (220, 224, 220))
            d.rect((280, 150, 380, 230), (60, 64, 70), r=10)
            if not man:
                d.circ(150, 170, 44, (40, 40, 44))
                d.circ(150, 110, 40, (40, 40, 44))
                d.rect((100, 190, 200, 260), (110, 110, 116), r=30)
        else:
            d.rect((0, 0, CW, CW), (150, 156, 156))
            d.poly([(0, 330), (CW, 330), (CW, CW), (0, CW)], (120, 126, 126))
            d.rect((120, 60, 310, 340), (196, 200, 204), r=6)
            d.rect((130, 70, 300, 340), (214, 218, 220), r=4)
            d.rect((280, 180, 296, 250), (110, 110, 116), r=4)
            d.rect((165, 100, 265, 180), (40, 44, 48), r=8)
            for y in (250, 290):
                d.rect((130, y, 300, y + 6), (170, 174, 176))
    im = layer(fn, h=CW, w=CW).convert("RGB")
    g = im.convert("L")
    im = Image.merge("RGB", [g.point(lambda v: int(v * 0.72)), g.point(lambda v: int(v * 0.95)),
                             g.point(lambda v: int(v * 0.82))])
    if i == 3 and fog > 0:                                          # fogged window (from the inside)
        fl = Image.new("L", (CW, CW), 0)
        fd = ImageDraw.Draw(fl)
        fd.rounded_rectangle((165, 100, 265, 180), 8, fill=int(235 * fog))
        fl = fl.filter(ImageFilter.GaussianBlur(3))
        im = Image.composite(Image.new("RGB", (CW, CW), (225, 238, 232)), im, fl)
        dd = ImageDraw.Draw(im)
        rng = random.Random(4)
        for _ in range(5):
            x = rng.uniform(172, 258)
            dd.line((x, rng.uniform(150, 165), x, 180), fill=(150, 170, 160), width=2)
        if hand:
            hm = Image.new("L", (CW, CW), 0)
            hd = ImageDraw.Draw(hm)
            hd.ellipse((198, 128, 232, 166), fill=150)
            for k, (fx, fy) in enumerate(((198, 104), (208, 100), (218, 101), (228, 106))):
                hd.rounded_rectangle((fx, fy, fx + 8, fy + 34), 4, fill=150)
            hm = hm.filter(ImageFilter.GaussianBlur(1.5))
            im = Image.composite(Image.new("RGB", (CW, CW), (70, 84, 80)), im, hm)
    if man:
        pos = {0: (300, 90, 270), 1: (215, 110, 230), 2: (230, 30, 300), 3: (70, 70, 270)}[i]
        ml = layer(lambda d: draw_man(d, pos[0], pos[1], pos[2]), h=CW, w=CW)
        im.paste(ml, (0, 0), ml)
    d = ImageDraw.Draw(im)
    for y in range(0, CW, 4):
        d.line((0, y, CW, y), fill=(0, 0, 0), width=1)
    return Image.blend(im, Image.new("RGB", im.size, (0, 0, 0)), 0.12)


def monitor_frame_base(views):
    img, d = canvas()
    d.grad((0, 0, W, H), (24, 26, 34), (10, 10, 16))
    d.rect((40, 300, 1040, 1320), (44, 46, 54), r=34)
    d.rect((60, 320, 1020, 1300), (30, 32, 38), r=26)
    d.rect((90, 360, 990, 1270), (4, 6, 6), r=10)
    d.rect((470, 1320, 610, 1400), (40, 42, 50))
    d.rect((300, 1390, 780, 1420), (40, 42, 50), r=8)
    d.circ(960, 1286, 6, (60, 255, 120))
    img = down(img)
    for (lab, (x, y)), v in zip(CAMS, views):
        img.paste(v, (x, y))
    return img


def monitor_setup(sc):
    v = sc.visual
    if v["mode"] == "fog":
        a = monitor_frame_base([cam_view(i, fog=0.25) for i in range(4)])
        b = monitor_frame_base([cam_view(i, fog=1.0) for i in range(4)])
        c = monitor_frame_base([cam_view(i, fog=1.0, hand=True) for i in range(4)])
        st = {"a": a, "b": b, "c": c, "focus": (765, 1035), "t_h": sc.cue(v.get("hand"), 99)}
    else:
        st = {"a": monitor_frame_base([cam_view(i, man=True) for i in range(4)]), "focus": (540, 815)}
    rng = np.random.default_rng(1)
    st["noise"] = [Image.fromarray((rng.random((450, 450)) * 255).astype(np.uint8)).resize((900, 900))
                   for _ in range(4)]
    st["clock"] = sc.cfg["clock"]
    return st


def monitor_frame(st, sc, t, f):
    if "b" in st:
        p = min(1, t / max(0.5, sc.voice_end * 0.55))
        img = Image.blend(st["a"], st["b"], p)
        if t >= st["t_h"]:
            img = Image.blend(img, st["c"], min(1, (t - st["t_h"]) / 0.6))
    else:
        img = st["a"].copy()
    nz = st["noise"][f % 4]
    reg = img.crop((90, 360, 990, 1260))
    img.paste(Image.blend(reg, Image.merge("RGB", [nz, nz, nz]), 0.06), (90, 360))
    d = ImageDraw.Draw(img)
    hh, mm = st["clock"].split()[0].split(":")
    secs = 7 + int(t)
    stamp = f"{int(hh):02d}:{mm}:{secs:02d}"
    for lab, (x, y) in CAMS:
        d.text((x + 14, y + 30), lab, font=mono(22), fill=(230, 255, 236), anchor="ls")
        d.text((x + CW - 14, y + CW - 14), stamp, font=mono(22), fill=(230, 255, 236), anchor="rs")
        if (f // 15) % 2 == 0:
            d.ellipse((x + CW - 74, y + 14, x + CW - 58, y + 30), fill=(255, 40, 50))
        d.text((x + CW - 16, y + 30), "REC", font=mono(20), fill=(255, 80, 90), anchor="rs")
    return img


# ---------------------------------------------------------------- 9: frozen at the counter
def frozen_setup(sc):
    base = store_scene(maya=dict(cx=600, cy=TOP_Y - 330, eyes="wide", look=(-1, -0.2), mouth="o"))
    return {"base": base, "focus": (300, 800)}


def frozen_frame(st, sc, t, f):
    return st["base"].copy()


# ---------------------------------------------------------------- 12: he walks in
def door_back():
    img, d = canvas()
    # outside through the glass: dark canopy, dry lot
    d.grad((0, 0, W, 1000), (10, 12, 36), (48, 28, 76))
    d.rect((0, 900, W, 1420), (46, 44, 60))
    for x in range(-40, W, 260):
        d.line([(x, 1420), (x + 120, 960)], (88, 86, 100), 6)
    d.rect((80, 640, 1000, 700), (90, 90, 100))
    for px in (260, 800):
        d.rect((px - 50, 820, px + 50, 980), (120, 120, 130), r=8)
    for px in (120, 960):
        d.rect((px - 10, 700, px + 10, 990), (90, 90, 100))
    # store front frame
    d.rect((0, 0, W, 380), (190, 214, 202))
    d.rect((0, 340, W, 380), (110, 116, 124))
    for x in (130, 640):
        d.rect((x, 120, x + 320, 146), FLUORO, r=10)
    for x0, x1 in ((0, 320), (320, 760), (760, W)):
        d.rect((x0, 380, x0 + 22, 1420), (110, 116, 124))
        d.rect((x1 - 22, 380, x1, 1420), (110, 116, 124))
    d.rect((0, 1400, W, 1440), (110, 116, 124))
    d.rect((60, 450, 260, 520), (240, 240, 236), r=6)
    d.text((160, 485), "OPEN 24/7", ("heavy", 30), POLO)
    # floor
    d.grad((0, 1440, W, H), (186, 198, 190), (150, 160, 154))
    for k in range(1, 8):
        y = 1440 + k * k * 9
        d.line([(0, y), (W, y)], (166, 178, 170), 3)
    for x in range(-600, W + 600, 160):
        d.line([(540 + (x - 540) * 0.45, 1440), (x, H)], (166, 178, 170), 3)
    img = down(img)
    glow(img, 290, 133, 260, (230, 255, 240), 0.55)
    glow(img, 800, 133, 260, (230, 255, 240), 0.55)
    gl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gl)
    for x in (40, 380, 820):                                          # glass reflections
        gd.polygon([(x, 1380), (x + 60, 1380), (x + 220, 420), (x + 160, 420)], fill=(255, 255, 255, 26))
    img.paste(gl, (0, 0), gl)
    return img


def door_panel():
    def fn(d):
        d.rect((320, 380, 760, 1420), (96, 104, 112, 0))
        d.rect((342, 400, 738, 1400), (110, 116, 124), r=4)
        d.rect((362, 420, 718, 1380), (0, 0, 0, 0))
    im = layer(fn)
    d = ImageDraw.Draw(im)
    d.rectangle((362, 420, 718, 1380), fill=(0, 0, 0, 0))
    d.rectangle((370, 860, 710, 886), fill=(170, 176, 184))
    d.rectangle((480, 560, 600, 610), fill=(250, 250, 246))
    d.text((540, 585), "PULL", font=heavy(30), fill=POLO, anchor="mm")
    return im


def door_setup(sc):
    back = door_back()
    man = man_layer(540, 400, 1300)
    return {"back": fluoro_grade(back), "door": door_panel(), "man": man,
            "t_in": sc.cue(sc.visual.get("enter"), 1.0), "focus": (540, 760),
            "drips": Drips([(400, 1060), (680, 1060), (470, 1600), (610, 1600), (540, 1620)], 1690, 3, 1.4)}


def door_frame(st, sc, t, f):
    img = st["back"].copy()
    k = t - st["t_in"]
    openk = 0 if k < 0 else (min(1, k / 0.3) if k < 1.4 else max(0, 1 - (k - 1.4) / 0.4))
    dp = st["door"]
    if openk <= 0:
        img.paste(dp, (0, 0), dp)
    if openk > 0:
        w = max(8, int(440 * (1 - 0.85 * openk)))
        crop = dp.crop((320, 380, 760, 1420)).resize((w, 1040))
        img.paste(crop, (320, 380), crop)
    if k > 0:
        e = min(1, k / 1.3)
        e = 1 - (1 - e) ** 3
        s = 0.72 + 0.28 * e
        man = st["man"]
        sm = man.resize((int(W * s), int(H * s)), Image.BILINEAR)
        x = int(540 - 540 * s)
        y = int(1700 - 1700 * s)
        if e < 1:
            sm = with_alpha(sm, min(1, k / 0.35))
        pud = min(1, k / 3)
        if pud > 0:
            ImageDraw.Draw(img, "RGBA").ellipse((540 - 260 * pud, 1690 - 30 * pud, 540 + 260 * pud, 1690 + 30 * pud),
                                                fill=(200, 225, 235, 90))
        img.paste(sm, (x, y), sm)
        if e >= 1:
            st["drips"].draw(img, k)
    return img


# ---------------------------------------------------------------- 14: the key
def key_back():
    back = interior_back()
    img = darken(blur(back, 16), 0.8)

    def fn(d):
        d.poly([(0, 640), (W, 640), (W, H), (0, H)], (220, 224, 216))
        d.grad((0, 640, W, H), (204, 208, 200), (232, 236, 228))
        d.rect((0, 620, W, 650), (190, 194, 186))
        d.rect((700, 330, 1000, 640), (54, 58, 66), r=20)
        d.rect((730, 360, 970, 520), (40, 120, 84), r=8)
    lay = layer(fn)
    img.paste(lay, (0, 0), lay)
    return fluoro_grade(img)


def key_sprite():
    def fn(d):
        d.line([(80, 80), (130, 160)], (120, 110, 90), 4)               # string
        d.circ(80, 80, 40, (172, 158, 120))
        d.circ(80, 80, 20, (0, 0, 0, 0))
        d.rect((110, 64, 330, 96), (172, 158, 120), r=8)
        for x in (250, 280, 310):
            d.rect((x, 96, x + 16, 126), (172, 158, 120))
        d.rect((120, 70, 320, 76), (210, 196, 160), r=3)
    im = layer(fn, h=360, w=420)
    d = ImageDraw.Draw(im)
    d.circle((80, 80), 20, fill=(0, 0, 0, 0))
    tag = Image.new("RGBA", (260, 130), (0, 0, 0, 0))
    td = ImageDraw.Draw(tag)
    td.rounded_rectangle((0, 0, 259, 129), 14, fill=(236, 224, 190))
    td.ellipse((18, 52, 42, 76), fill=(180, 170, 140))
    td.text((150, 66), "FREEZER", font=hand_font(46), fill=(170, 20, 30), anchor="mm")
    tag = tag.rotate(-14, resample=Image.BICUBIC, expand=True)
    im.paste(tag, (110, 150), tag)
    return im


def arm_sprite():
    def fn(d):
        d.poly([(0, 220), (420, 470), (380, 720), (0, 560)], COAT)            # sleeve
        d.poly([(0, 470), (390, 650), (380, 720), (0, 560)], COAT_D)
        for x, y in ((80, 300), (200, 380), (300, 450)):
            d.line([(x, y), (x + 50, y + 26)], (255, 246, 200, 140), 6)
        d.ell((360, 450, 460, 730), COAT_D)                                  # cuff
        d.ell((410, 510, 630, 700), WET_HAND)
        for k in range(4):
            d.rect((590, 524 + k * 40, 700, 558 + k * 40), WET_HAND, r=16)
        d.rect((470, 650, 600, 688), WET_HAND, r=16)                      # thumb
        for y in (560, 600, 640):
            d.line([(470, y), (550, y - 10)], (255, 255, 255, 110), 3)
    return layer(fn, h=900, w=760)


def key_setup(sc):
    return {"back": key_back(), "key": key_sprite(), "arm": arm_sprite(), "focus": (560, 1000),
            "t_rel": sc.cue("key.", 2.4),
            "drips": Drips([(380, 1100), (420, 1170)], 1260, 5, 1.6)}


def key_frame(st, sc, t, f):
    img = st["back"].copy()
    e = min(1, t / 1.6)
    e = 1 - (1 - e) ** 3
    ax, ay = -640 + 560 * e, 420 + 60 * e
    kx, ky = ax + 560, ay + 600                                     # key sits under the fingers
    if t > st["t_rel"]:
        q = min(1, (t - st["t_rel"]) / 1.4)
        ax -= 90 * q * q
        ay -= 50 * q * q
    pud = min(1, t / 4)
    ImageDraw.Draw(img, "RGBA").ellipse((340 - 140 * pud, 1250 - 30 * pud, 400 + 200 * pud, 1250 + 30 * pud),
                                        fill=(210, 230, 240, 110))
    img.paste(st["key"], (int(kx), int(ky)), st["key"])
    img.paste(st["arm"], (int(ax), int(ay)), st["arm"])
    st["drips"].draw(img, t, dx=int(ax + 80), dy=int(ay - 480))
    return img


# ---------------------------------------------------------------- 15: inside the hood
def hood_setup(sc):
    back = darken(blur(interior_back(), 26), 0.55)

    def fn(d, eyes):
        d.rect((0, 1360, W, H), COAT)
        d.poly([(0, 1300), (300, 1200), (780, 1200), (W, 1300), (W, H), (0, H)], COAT)
        d.poly([(540, 1200), (780, 1200), (W, 1300), (W, H), (700, H)], COAT_D)
        d.line([(540, 1260), (540, H)], COAT_D, 10)
        d.ell((90, 180, 990, 1420), COAT)
        d.ell((560, 220, 990, 1380), COAT_D)
        d.ell((190, 330, 890, 1330), (150, 112, 22))
        d.ell((230, 380, 850, 1320), (6, 5, 8))
        for x, y0, y1 in ((150, 500, 900), (260, 240, 380), (780, 260, 460), (920, 600, 1000), (120, 980, 1200)):
            d.line([(x, y0), (x + 10, y1)], (255, 246, 200, 130), 9)
        if eyes:
            for ex in (468, 612):
                d.glow(ex, 800, 40, (200, 220, 210), 0.28)
                d.circ(ex, 800, 11, (215, 228, 222))
    a = back.copy()
    la = layer(lambda d: fn(d, False))
    a.paste(la, (0, 0), la)
    b = back.copy()
    lb = layer(lambda d: fn(d, True))
    b.paste(lb, (0, 0), lb)
    return {"a": a, "b": b, "focus": (540, 800),
            "drips": Drips([(130, 1180), (300, 1330), (780, 1330), (950, 1180)], 1900, 8, 1.3)}


def hood_frame(st, sc, t, f):
    e = min(1, max(0, (t - 0.25) / 1.3))
    flick = 1.0 if int(t * 13) % 17 else 0.6
    img = Image.blend(st["a"], st["b"], e * flick)
    st["drips"].draw(img, t)
    return img


# ---------------------------------------------------------------- 16: no name tag
def nametag_setup(sc):
    back = darken(blur(store_scene(), 14), 0.85)
    m = layer(lambda d: draw_maya(d, 540, 640, 1.5, eyes="wide", look=(-0.4, 1), mouth="o", arms="chest"))
    back.paste(m, (0, 0), m)
    return {"base": fluoro_grade(back), "focus": (500, 900)}


def nametag_frame(st, sc, t, f):
    return st["base"].copy()


# =====================================================================
#  PIPELINE
# =====================================================================
KINDS = {  # setup, frame, zoom_end
    "exterior": (exterior_setup, exterior_frame, 1.08),
    "rick": (rick_setup, rick_frame, 1.07),
    "note": (note_setup, note_frame, 1.12),
    "rule": (rule_setup, rule_frame, 1.04),
    "bored": (bored_setup, bored_frame, 1.06),
    "monitor": (monitor_setup, monitor_frame, 1.06),
    "frozen": (frozen_setup, frozen_frame, 1.10),
    "register": (register_setup, register_frame, 1.12),
    "door": (door_setup, door_frame, 1.06),
    "key": (key_setup, key_frame, 1.08),
    "hood": (hood_setup, hood_frame, 1.12),
    "nametag": (nametag_setup, nametag_frame, 1.08),
    "choice": (choice_setup, choice_frame, 1.03),
    "neon": (neon_setup, neon_frame, 1.03),
}
INSIDE = {"rick", "note", "rule", "bored", "frozen", "register", "door", "key", "hood", "nametag", "monitor"}


def kenburns(img, prog, z1, focus):
    e = prog * prog * (3 - 2 * prog)
    z = 1 + (z1 - 1) * e
    cw, ch = W / z, H / z
    fx, fy = focus
    cx = W / 2 + (fx - W / 2) * e
    cy = H / 2 + (fy - H / 2) * e
    cx = min(max(cx, cw / 2), W - cw / 2)
    cy = min(max(cy, ch / 2), H - ch / 2)
    return img.resize((W, H), Image.BILINEAR, box=(cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2))


def make_vignette():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    u = (xx - W / 2) / (W / 2)
    v = (yy - H / 2) / (H / 2)
    d = np.sqrt(u * u + v * v * 0.9)
    a = np.clip((d - 0.55) / 0.75, 0, 1) ** 1.5 * 0.9
    return Image.fromarray((a * 255).astype(np.uint8), "L")


_HUD = {}
HUD_BAND = Image.fromarray(np.repeat((np.clip(1 - np.arange(260) / 260, 0, 1) ** 1.6 * 150).astype(np.uint8)[:, None],
                                     W, 1), "L")


def draw_hud(img, clock, secs_left, frac, blink):
    if clock not in _HUD:
        lay = Image.new("RGBA", (W, 230), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        d.text((56, 122), clock, font=heavy(72), fill=WHITE, anchor="ls", stroke_width=4, stroke_fill=BLACK)
        tracked(d, 0, 168, STORE, bold(30), (205, 220, 214), 4, anchor_left=60)
        _HUD[clock] = lay
    lay = _HUD[clock]
    img.paste(lay, (0, 0), lay)
    cl = Image.new("RGBA", (W, 230), (0, 0, 0, 0))
    d = ImageDraw.Draw(cl)
    tw = sum(bold(26).getlength(c) for c in COUNTDOWN_LABEL) + 3 * (len(COUNTDOWN_LABEL) - 1)
    tracked(d, 0, 74, COUNTDOWN_LABEL, bold(26), RED, 3, anchor_left=1028 - tw)
    hh, rem = divmod(max(0, secs_left), 3600)
    mm, ss = divmod(rem, 60)
    txt = f"{hh:02d}:{mm:02d}:{ss:02d}"
    f = mono(58)
    d.text((1028, 136), txt, font=f, fill=RED, anchor="rs", stroke_width=3, stroke_fill=(30, 0, 6))
    if blink:
        d.ellipse((1028 - f.getlength(txt) - 30, 106, 1028 - f.getlength(txt) - 14, 122), fill=RED)
    bx0, bx1, by = 1028 - 270, 1028, 154
    d.rectangle((bx0, by, bx1, by + 5), fill=(90, 16, 28))
    d.rectangle((bx0, by, bx0 + (bx1 - bx0) * frac, by + 5), fill=RED)
    img.paste(cl, (0, 0), cl)


SHAKE = [(26, -18), (-22, 15), (13, -10), (-6, 5)]
FLASH = [0.42, 0.28, 0.15, 0.06]


def build_scenes():
    print("Generating narration ...")
    scenes = []
    t = 0.0
    for i, cfg in enumerate(STORY):
        sc = Scene(i, cfg)
        sc.start = t
        t += sc.dur
        scenes.append(sc)
        print(f"  scene {i + 1:2d}: {sc.dur:5.2f}s  {cfg['say'][:60]}")
    print(f"Total length: {t:.2f}s")
    return scenes


def scene_events(sc):
    """Resolve fx into in-scene events: (time, type, arg)."""
    ev = []
    for item in sc.cfg.get("fx", []):
        typ, spec = item[0], item[1]
        if typ in ("flicker", "drips"):
            ev.append((0, typ, spec))
        else:
            ev.append((sc.cue(spec), typ, None))
    return ev


def render(scenes, write_frame=None, preview_only=False):
    vignette = make_vignette()
    black = Image.new("RGB", (W, H), BLACK)
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    gf = 0
    for sc in scenes:
        setup, framefn, z1 = KINDS[sc.visual["kind"]]
        z1 = sc.cfg.get("zoom", z1)
        st = setup(sc)
        caps = sc.captions()
        cap_sprites = {}
        evs = scene_events(sc)
        shakes = [(t, typ) for t, typ, _ in evs if typ in ("hit", "shake", "knock", "flash")]
        flick = []
        for t0, typ, arg in evs:
            if typ == "flicker":
                flick = flicker_windows(sc.dur, arg)
        prev = sc.cfg.get("preview")
        pt = sc.cue(prev) if prev is not None else sc.dur * 0.82
        pf = min(sc.n - 1, max(0, int(pt * FPS)))
        frames = [pf] if preview_only else range(sc.n)
        for f in frames:
            t = f / FPS
            img = framefn(st, sc, t, f)
            img = kenburns(img, f / max(1, sc.n - 1), z1, st.get("focus", (W / 2, H / 2)))
            if flick:
                lv = flicker_level(t, flick)
                if lv < 1:
                    img = Image.blend(black, img, 0.45 + 0.55 * lv)
            img = Image.composite(black, img, vignette)
            cur = None
            for ci, (ct, txt) in enumerate(caps):
                if t >= ct:
                    cur = ci
            if cur is not None:
                ct, txt = caps[cur]
                if cur not in cap_sprites:
                    if txt.startswith("\x02"):                # the man: pale, cold white
                        cap_sprites[cur] = render_markup(txt[1:], 104, 980, stroke=13, base=(230, 236, 226))
                    else:
                        cap_sprites[cur] = render_markup(txt, 104, 980, stroke=13)
                paste_pop(img, cap_sprites[cur], W / 2, sc.cfg.get("cap_y", CAPTION_Y), f - int(round(ct * FPS)))
            if sc.cfg.get("hud", True):
                img.paste(BLACK, (0, 0, W, 260), HUD_BAND)
                g = gf + f
                secs = SHIFT_START - g // FPS
                draw_hud(img, sc.cfg["clock"], secs, 1 - (g % FPS) / FPS, (g // 15) % 2 == 0)
            for ts, typ in shakes:
                k = f - int(round(ts * FPS))
                if 0 <= k < 4:
                    if typ in ("hit", "flash"):
                        img = Image.blend(img, Image.new("RGB", (W, H), RED), FLASH[k])
                    if typ == "flash":
                        continue
                    amp = 1.0 if typ == "hit" else 0.6
                    dx, dy = SHAKE[k]
                    out = Image.new("RGB", (W, H), BLACK)
                    out.paste(img, (int(dx * amp), int(dy * amp)))
                    img = out
            g = gf + f
            if g < 8:
                img = Image.blend(black, img, (g + 1) / 9)
            fo = sc.cfg.get("fade_out", 0)
            if fo and t > sc.dur - fo:
                img = Image.blend(img, black, min(1, (t - (sc.dur - fo)) / fo + 1 / FPS))
            if f == pf:
                img.save(os.path.join(PREVIEW_DIR, f"scene_{sc.idx + 1:02d}_{sc.visual['kind']}.png"))
            if write_frame:
                write_frame(img)
        gf += sc.n
        print(f"  rendered scene {sc.idx + 1}/{len(scenes)}", flush=True)


# ---------------------------------------------------------------- audio
SR = 44100


def synth_audio(scenes, path):
    total = sum(s.dur for s in scenes)
    N = int(SR * total) + SR
    t = np.arange(N) / SR
    rng = np.random.default_rng(3)
    out = np.zeros(N, np.float32)
    sfx = np.zeros(N, np.float32)

    def lowpass(x, k):
        c = np.cumsum(np.insert(x, 0, 0))
        y = (c[k:] - c[:-k]) / k
        return np.concatenate([y, np.zeros(len(x) - len(y))])

    end_sc = scenes[-1]
    fo = end_sc.cfg.get("fade_out", 1.0)
    master = np.minimum(1, t / 2.0) * np.clip((end_sc.start + end_sc.dur - t) / fo, 0, 1)

    def level(key, default_fn):
        lvl = np.ones(N, np.float32)
        for sc in scenes:
            lvl[int(sc.start * SR):int((sc.start + sc.dur) * SR)] = sc.cfg.get(key, default_fn(sc))
        e = int((end_sc.start + end_sc.dur) * SR)
        lvl[e:] = lvl[e - 1]
        k = SR // 2
        c = np.cumsum(np.concatenate([np.full(k // 2, lvl[0]), lvl, np.full(k, lvl[-1])]))
        return ((c[k:] - c[:-k]) / k)[:N]

    # ---- low drone
    lfo = 0.6 + 0.4 * np.sin(2 * np.pi * 0.11 * t)
    drone = (np.sin(2 * np.pi * 43.65 * t) + 0.6 * np.sin(2 * np.pi * 65.4 * t + 1)
             + 0.3 * np.sin(2 * np.pi * 87.3 * t) + 0.18 * np.sin(2 * np.pi * 130.8 * t * (1 + 0.002 * np.sin(t * 0.5))))
    noise = lowpass(rng.standard_normal(N).astype(np.float32), 80) * 3.5
    dr = (0.5 * drone * lfo + 0.35 * noise) * master * level("drone", lambda sc: 1.0)
    out += 0.11 * dr / max(1e-6, np.abs(dr).max())

    # ---- fluorescent light buzz (throughout; quieter outside)
    hum = (np.sign(np.sin(2 * np.pi * 120 * t)) * 0.25 + np.sin(2 * np.pi * 120 * t) * 0.5
           + 0.35 * np.sin(2 * np.pi * 240 * t) + 0.2 * np.sin(2 * np.pi * 360 * t))
    hum = lowpass(hum, 4) * (0.85 + 0.15 * np.sin(2 * np.pi * 0.7 * t))
    out += 0.022 * hum * master * level("hum", lambda sc: 1.0 if sc.visual["kind"] in INSIDE else 0.25)

    def add(sig, at, gain=1.0):
        i = int(at * SR)
        j = min(N, i + len(sig))
        if 0 <= i < N:
            sfx[i:j] += gain * sig[: j - i]

    def tt(d):
        return np.arange(int(d * SR)) / SR

    def knock():                                          # heavy door knock
        x = tt(0.55)
        th = (np.sin(2 * np.pi * 62 * x) + 0.6 * np.sin(2 * np.pi * 124 * x) + 0.3 * np.sin(2 * np.pi * 190 * x))
        th *= np.exp(-x * 14)
        cl = lowpass(rng.standard_normal(len(x)), 5) * np.exp(-x * 60)
        return th + 0.8 * cl

    def bell(f0, d=1.6):
        x = tt(d)
        s = (np.sin(2 * np.pi * f0 * x) + 0.4 * np.sin(2 * np.pi * f0 * 2.76 * x) * np.exp(-x * 4)
             + 0.2 * np.sin(2 * np.pi * f0 * 5.4 * x) * np.exp(-x * 8))
        return s * np.exp(-x * 2.6) * np.minimum(1, x / 0.003)

    def chime():                                          # two-tone door chime
        a, b = bell(1318.5), bell(1046.5)
        s = np.zeros(len(a) + int(0.28 * SR))
        s[:len(a)] += a
        s[int(0.28 * SR):] += b
        return s

    def beep(f0=2000, d=0.12):
        x = tt(d)
        return (np.sign(np.sin(2 * np.pi * f0 * x)) * 0.5 + 0.5 * np.sin(2 * np.pi * f0 * x)) * \
            np.minimum(1, x / 0.004) * np.minimum(1, (d - x) / 0.01)

    def lockbeep():
        b = beep(620, 0.5)
        return np.concatenate([beep(1400, 0.09), np.zeros(int(0.06 * SR)), b])

    def boom():
        x = tt(2.4)
        s = np.sin(2 * np.pi * (52 - 18 * x) * x) * np.exp(-x * 1.8)
        s += 0.5 * lowpass(rng.standard_normal(len(x)), 40) * 4 * np.exp(-x * 3)
        hit = lowpass(rng.standard_normal(len(x)), 3) * np.exp(-x * 40)
        return s + 0.5 * hit

    def clunk():                                          # big breaker switch + hum cut
        x = tt(0.7)
        th = np.sin(2 * np.pi * (70 - 20 * x) * x) * np.exp(-x * 12)
        click = lowpass(rng.standard_normal(len(x)), 2) * np.exp(-x * 90)
        ring = np.sin(2 * np.pi * 820 * x) * np.exp(-x * 30) * 0.2
        return th + 0.9 * click + ring

    def drip():
        d = rng.uniform(0.06, 0.09)
        x = tt(d + 0.15)
        f0 = rng.uniform(900, 1500)
        fr = f0 * (1 + 1.4 * np.exp(-x * 60))
        ph = np.cumsum(fr) / SR
        return np.sin(2 * np.pi * ph) * np.exp(-x * 38) * np.minimum(1, x / 0.002)

    def flick(length, lv):
        x = tt(length)
        h = np.sign(np.sin(2 * np.pi * 120 * x)) * 0.4 + np.sin(2 * np.pi * 240 * x) * 0.3
        crack = rng.standard_normal(len(x)) * 0.5
        return (h + crack) * (1.2 - lv) * np.minimum(1, x / 0.005)

    for sc in scenes:
        for ts, typ, arg in scene_events(sc):
            at = sc.start + ts
            if typ == "knock":
                add(knock(), at, 0.95)
            elif typ == "chime":
                add(chime(), at, 0.20)
            elif typ == "beep":
                add(beep(), at, 0.06)
            elif typ == "lockbeep":
                add(lockbeep(), at, 0.08)
            elif typ in ("boom", "hit"):
                add(boom(), at, 0.55)
            elif typ == "softboom":
                add(boom(), at, 0.28)
            elif typ == "clunk":
                add(clunk(), at, 0.6)
            elif typ == "drips":
                tt0 = 0.2
                while tt0 < sc.dur - 0.1:
                    add(drip(), sc.start + tt0, 0.10)
                    tt0 += rng.uniform(0.5, 1.5) * arg
            elif typ == "flicker":
                for a, b, lv in flicker_windows(sc.dur, arg):
                    add(flick(b - a, lv), sc.start + a, 0.05)
        v = sc.voice * 0.95
        if sc.cfg.get("echo"):                           # slight echo on the man's voice
            v = np.concatenate([v, np.zeros(int(0.9 * SR), np.float32)])
            dry = v.copy()
            wet = lowpass(dry, 4)
            for dly, gn in ((0.11, 0.32), (0.23, 0.20), (0.37, 0.11), (0.55, 0.05)):
                k = int(dly * SR)
                v[k:] += gn * wet[:len(v) - k]
        i = int(sc.start * SR)
        j = min(N, i + len(v))
        out[i:j] += v[: j - i]
    out += sfx
    out = np.tanh(out * 1.1) / np.tanh(1.1)
    out = out / max(1e-6, np.abs(out).max()) * 0.95
    pcm = (out[: int(SR * total)] * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


# ---------------------------------------------------------------- main
def main():
    os.chdir(HERE)
    scenes = build_scenes()
    if "--previews" in sys.argv:
        render(scenes, preview_only=True)
        print(f"Previews saved in {PREVIEW_DIR}/")
        return
    tmp = tempfile.mkdtemp()
    wav = os.path.join(tmp, "mix.wav")
    synth_audio(scenes, wav)
    cmd = [FFMPEG, "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", wav, "-c:a", "aac", "-b:a", "192k",
           "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", "-shortest", OUTPUT]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    render(scenes, lambda im: p.stdin.write(im.tobytes()))
    p.stdin.close()
    if p.wait() != 0:
        sys.exit("ffmpeg failed")
    shutil.rmtree(tmp, ignore_errors=True)
    total = sum(s.dur for s in scenes)
    print(f"Done -> {OUTPUT}  length {total:.1f}s  (previews in {PREVIEW_DIR}/)")


if __name__ == "__main__":
    main()
