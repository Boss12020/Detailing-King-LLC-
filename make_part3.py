#!/usr/bin/env python3
"""
make_part3.py - "7C" horror series, PART 3, drawn entirely with code (same engine as Parts 1 and 2).

    python3 make_part3.py             # full render -> 7C_part3.mp4
    python3 make_part3.py --previews  # one PNG per scene in previews_7c_part3/ (fast check)

Pillow draws every frame, numpy synthesizes the drone + sound effects,
edge-tts reads the narration (falls back to the system voice offline),
ffmpeg encodes and muxes.

To make the final part: copy this file, edit OUTPUT and the STORY list, then rerun.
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

# =====================================================================
#  STORY - EDIT ME
# =====================================================================
OUTPUT = "7C_part3.mp4"
PREVIEW_DIR = "previews_7c_part3"
APT = "APT 4A"
NIGHTFALL_LABEL = "NIGHTFALL IN"            # scene 1: this countdown hits 00:00:00 and flashes red
COUNTDOWN_LABEL = "SUNRISE IN"              # from scene 2 on
SUNRISE_START = 12 * 3600 + 15 * 60         # "12:15:00", ticks every real second
VOICE = "en-US-ChristopherNeural"
RATE = "-8%"
PAUSE_AFTER_LINE = 0.2                      # silence after each narration line

# Narration notes:
#   <1.0>  inside "say" = 1 second pause in the voice.  say="" + seconds=N = silent beat.
#   hl     = words to highlight in captions: "y" yellow, "r" red (one per caption chunk).
#   extra  = seconds added after the line (room for effects).
#   Cues ("at", fx times) can be: seconds (1.2), a spoken word ("seven"),
#   a word plus offset ("wrote+0.4"), or "end+0.3" (after the voice ends).
#   fx: buzz, knock (shake), ding, boom, shake, flash (red flash), hit (shake + red flash + boom),
#       flicker (seed), steps (seconds between footsteps), heartbeat (seconds between beats),
#       alarm, creak.
#   italic_from = cue: captions from here on are white italics (a voice from somewhere else).
#   echo_from   = cue: the voice echoes from here on.
#   nightfall_zero = cue: the NIGHTFALL countdown hits 00:00:00 here (scene 1 only).

GROUP = dict(title="Maple Court Residents", sub="22 members", avatar=("MC", (90, 70, 150)))
GROUP_HISTORY = [
    dict(type="divider", text="Today 6:19 AM"),
    dict(type="7c", text="NEW RULES FOR TONIGHT"),
    dict(type="7c", text="4. Don't say her name out loud."),
    dict(type="7c", text="5. If the stairs go past 6, stop climbing."),
    dict(type="divider", text="Today 6:04 PM"),
]
NEW_RULE = dict(type="7c", text="NEW RULE")
RULE_BUBBLE = dict(type="7c", text="6. Nobody leaves after nightfall.")

STORY = [
    dict(clock="5:57 PM", say="You chose B. Leave the building tonight.",
         hl={"B.": "y", "B": "y", "TONIGHT.": "r", "TONIGHT": "r"}, extra=0.7,
         visual=dict(kind="title", text="[YOU CHOSE B.]"),
         nightfall_zero="end+0.15",
         fx=[("hit", 0.1), ("flash", "end+0.15"), ("alarm", "end+0.15")], preview="end+0.5"),

    dict(clock="5:58 PM", say="I packed a bag the second it got dark.", hl={"BAG": "y", "DARK.": "r", "DARK": "r"},
         visual=dict(kind="packing")),

    dict(clock="5:59 PM", say="The out of order sign was gone. And the elevator was waiting on seven.",
         hl={"GONE.": "y", "GONE": "y", "SEVEN.": "r", "SEVEN": "r"}, extra=0.1,
         visual=dict(kind="elevator3", seven="seven"),
         fx=[("ding", "seven"), ("shake", "seven")]),

    dict(clock="6:00 PM", say="Rule one. Don't use the elevator. So I took the stairs.",
         hl={"ELEVATOR.": "r", "ELEVATOR": "r", "STAIRS.": "y", "STAIRS": "y"},
         visual=dict(kind="backaway")),

    dict(clock="6:01 PM", say="Three. Two. One. Then... six.", hl={"THREE.": "y", "TWO.": "y", "ONE.": "y", "SIX.": "r"},
         extra=0.4,
         visual=dict(kind="stairs", floors=[3, 2, 1, 6], cues=["three", "two", "one", "six"], night=True, hot=6),
         fx=[("flicker", 4), ("steps", 0.36), ("boom", "six"), ("shake", "six")]),

    dict(clock="6:02 PM", say="I was walking down. But the numbers were going up.",
         hl={"DOWN.": "y", "DOWN": "y", "UP.": "r", "UP": "r"}, extra=0.2,
         visual=dict(kind="frozen", start="numbers", done="up"),
         fx=[("shake", "up")]),

    dict(clock="6:03 PM", say="Then I heard Mrs. Okafor's voice from below. Sam, down here. It's okay.",
         hl={"BELOW.": "y", "BELOW": "y"}, extra=0.3,
         italic_from="sam", echo_from="sam",
         visual=dict(kind="below", voice="sam")),

    dict(clock="6:03 PM", say="I almost called her name. Then I remembered rule four.",
         hl={"NAME.": "r", "NAME": "r", "FOUR.": "y", "FOUR": "y"}, extra=0.3,
         visual=dict(kind="hush", big="DON'T SAY HER [NAME.]", big_at="remembered"),
         fx=[("heartbeat", 0.8)]),

    # rule six, exactly like Parts 1 and 2: NEW RULE -> typing... -> bubble -> full-screen card
    dict(clock="6:04 PM", say="Then 7C posted a new rule.", hl={"7C": "r", "RULE.": "y"}, extra=0.6,
         visual=dict(kind="chat", **GROUP, history=GROUP_HISTORY,
                     msgs=[dict(NEW_RULE, at="posted"),
                           dict(type="typing", frm="7C", at="new+0.2", until="end+0.3"),
                           dict(RULE_BUBBLE, at="end+0.3", sound="buzz")]),
         fx=[("buzz", 0.05)]),

    dict(clock="6:04 PM", say="Rule six. Nobody leaves after nightfall.",
         hl={"NOBODY": "y", "NIGHTFALL.": "r", "NIGHTFALL": "r"},
         visual=dict(kind="rule", num=6, text="NOBODY LEAVES [AFTER NIGHTFALL]."),
         fx=[("boom", 0.05)]),

    dict(clock="6:05 PM", say="I ran down and pushed open the lobby door.", hl={"RAN": "y", "LOBBY": "y"}, extra=0.2,
         visual=dict(kind="run", push="pushed"),
         fx=[("steps", 0.17), ("knock", "pushed")]),

    dict(clock="6:05 PM", say="But it wasn't the lobby. It was my floor. Again.",
         hl={"WASN'T": "r", "FLOOR.": "r", "AGAIN.": "r"}, extra=0.15,
         visual=dict(kind="wrongfloor"),
         fx=[("hit", "floor")]),

    dict(clock="6:06 PM", say="And at the top of the stairs... there was a door I'd never seen before.",
         hl={"TOP": "y", "NEVER": "r"}, extra=0.2,
         visual=dict(kind="upstairs"),
         fx=[("creak", "door")]),

    dict(clock="6:06 PM", say="Come up, Sam. <1.0> We saved you a room.", hl={"SAM.": "r", "ROOM.": "r"}, extra=0.3,
         visual=dict(kind="chat", title="7C", sub="private message", avatar=("7C", (30, 8, 14)),
                     history=[dict(type="divider", text="Today 6:18 AM"),
                              dict(type="7c", text="You shouldn't be in there, Sam."),
                              dict(type="divider", text="Today 6:06 PM")],
                     msgs=[dict(type="7c", text="Come up, Sam.", at="come"),
                           dict(type="7c", text="We saved you a room.", at="we")]),
         fx=[("flash", "we"), ("boom", "we")]),

    # viewer choice: hold 3 s after the voice, then fade to black
    dict(clock="6:06 PM", hud=False,
         say="What should I do? A, open the door to 7C. Or B, run back to my apartment and lock the door. "
             "Comment A or B.",
         hl={"7C.": "r", "LOCK": "y", "COMMENT": "y"}, extra=3.0 - PAUSE_AFTER_LINE + 0.6, fade_out=0.6,
         visual=dict(kind="choice", title="WHAT SHOULD SAM DO?",
                     a="[A:] OPEN THE DOOR TO 7C", b="{B:} RUN BACK TO 4A AND LOCK THE DOOR", a_at="a", b_at="b",
                     cta="COMMENT A OR B", cta_emoji="\U0001F447", cta_at="comment"),
         preview="end+1.0"),

    # neon end card: hold 4 s after the voice; text + drone fade out together over the last 1.5 s
    dict(clock="6:06 PM", hud=False, captions=False, say="The final part... coming soon.",
         extra=4.0 - PAUSE_AFTER_LINE, fade_out=1.5,
         visual=dict(kind="neon", lines=["FINAL PART", "COMING SOON"], at=0.3),
         fx=[("hit", 0.3)], preview="end+1.5"),
]

UNIT_COLORS = {"1C": (120, 200, 150), "3A": (110, 180, 255), "5C": (255, 170, 90),
               "2B": (255, 120, 140), "7C": (224, 36, 58)}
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
HOOD, HOOD_D = (132, 134, 148), (100, 102, 116)
SKIN = (226, 182, 156)
HAIR = (30, 22, 34)
PANTS = (46, 50, 82)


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
CACHE = ".tts_cache"
_EDGE_OK = [True]


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def decode_audio(path, sr=44100):
    raw = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768


def tts_edge(text, mp3):
    import edge_tts

    async def run():
        kw = dict(rate=RATE)
        proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
        if proxy:
            kw["proxy"] = proxy
        try:
            com = edge_tts.Communicate(text, VOICE, boundary="WordBoundary", **kw)
        except TypeError:
            com = edge_tts.Communicate(text, VOICE, **kw)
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


def tts_piece(text):
    """Returns (audio np.float32 @44.1k, [(start, end, token)]) for one piece of narration."""
    os.makedirs(CACHE, exist_ok=True)
    key = hashlib.md5(f"{VOICE}|{RATE}|{text}".encode()).hexdigest()[:16]
    mp3, js = os.path.join(CACHE, key + ".mp3"), os.path.join(CACHE, key + ".json")
    marks = None
    if os.path.exists(mp3) and os.path.exists(js) and os.path.getsize(mp3) > 0:
        marks = json.load(open(js))
        audio = decode_audio(mp3)
    else:
        audio = None
        if _EDGE_OK[0]:
            try:
                marks = tts_edge(text, mp3)
                if os.path.getsize(mp3) == 0:
                    raise RuntimeError("empty audio")
                json.dump(marks, open(js, "w"))
                audio = decode_audio(mp3)
            except Exception as e:  # noqa: BLE001
                print(f"  edge-tts failed ({type(e).__name__}: {e}); using system voice")
                _EDGE_OK[0] = False
                marks = None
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
            a, u = tts_piece(piece)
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
            if self.cfg.get("italic_from") is not None:
                ti = self.cue(self.cfg["italic_from"]) - 0.1
                caps = [(c0, "\x01" + re.sub(r"[{}\[\]]", "", txt) if c0 >= ti else txt) for c0, txt in caps]
        explicit = self.cfg.get("captions")
        if isinstance(explicit, list):          # extra timed captions, e.g. KNOCK. KNOCK.
            for spec, txt in explicit:
                caps.append((self.cue(spec), txt))
        return sorted(caps)


# =====================================================================
#  CHARACTER: Sam
# =====================================================================
def draw_sam(d, cx, cy, s=1.0, pose="sit", look=(1, 0), lit=1.0, wide=False):
    def sc(c):
        return tuple(int(v * lit) for v in c)
    hood, hood_d, skin, pants = sc(HOOD), sc(HOOD_D), sc(SKIN), sc(PANTS)
    S = s
    if pose == "sit":                                   # sitting on the bed edge, lower legs hanging
        d.rect((cx - 70 * S, cy + 330 * S, cx - 14 * S, cy + 440 * S), pants, r=22 * S)
        d.rect((cx + 14 * S, cy + 330 * S, cx + 70 * S, cy + 440 * S), pants, r=22 * S)
        d.ell((cx - 86 * S, cy + 420 * S, cx - 6 * S, cy + 462 * S), sc((30, 26, 40)))
        d.ell((cx + 6 * S, cy + 420 * S, cx + 86 * S, cy + 462 * S), sc((30, 26, 40)))
    d.ell((cx - 108 * S, cy - 30 * S, cx + 108 * S, cy + 130 * S), hood_d)                 # hood
    d.rect((cx - 112 * S, cy + 70 * S, cx + 112 * S, cy + 310 * S), hood, r=72 * S)       # torso
    if pose == "sit":
        d.ell((cx - 96 * S, cy + 270 * S, cx + 2 * S, cy + 352 * S), pants)            # knees / lap
        d.ell((cx - 2 * S, cy + 270 * S, cx + 96 * S, cy + 352 * S), pants)
        d.rect((cx - 62 * S, cy + 205 * S, cx + 62 * S, cy + 268 * S), hood_d, r=22 * S)  # pocket
        d.rect((cx - 140 * S, cy + 100 * S, cx - 88 * S, cy + 290 * S), hood_d, r=26 * S)
        d.rect((cx + 88 * S, cy + 100 * S, cx + 140 * S, cy + 290 * S), hood_d, r=26 * S)
        d.circ(cx - 112 * S, cy + 296 * S, 24 * S, skin)
        d.circ(cx + 112 * S, cy + 296 * S, 24 * S, skin)
    d.line([(cx - 22 * S, cy + 84 * S), (cx - 26 * S, cy + 165 * S)], sc((220, 220, 230)), 5 * S)
    d.line([(cx + 22 * S, cy + 84 * S), (cx + 26 * S, cy + 165 * S)], sc((220, 220, 230)), 5 * S)
    # head
    d.circ(cx - 80 * S, cy + 14 * S, 16 * S, skin)
    d.circ(cx + 80 * S, cy + 14 * S, 16 * S, skin)
    d.circ(cx, cy, 82 * S, skin)
    d.ell((cx - 90 * S, cy - 100 * S, cx + 90 * S, cy - 6 * S), sc(HAIR))
    spikes = [(-80, -40, -110, -60, -60, -70), (-40, -88, -50, -130, -5, -96), (0, -95, 30, -140, 40, -92),
              (50, -85, 100, -110, 80, -50), (-95, -20, -112, 5, -80, 0)]
    for a, b, c, e, f_, g in spikes:
        d.poly([(cx + a * S, cy + b * S), (cx + c * S, cy + e * S), (cx + f_ * S, cy + g * S)], sc(HAIR))
    fr = [(cx - 86 * S, cy - 30 * S)]
    for i, x in enumerate(range(-80, 81, 32)):
        fr.append((cx + (x + 16) * S, cy + (-2 if i % 2 else -14) * S))
        fr.append((cx + (x + 32) * S, cy - 34 * S))
    fr.append((cx + 86 * S, cy - 30 * S))
    d.poly(fr, sc(HAIR))
    # face
    lx, ly = look
    ew, eh, pr, by = (21, 26, 6.5, -12) if wide else (16, 20, 8.5, 0)   # wide = scared, eyes wide open
    for ex in (-30, 30):
        d.ell((cx + (ex - ew) * S, cy + (12 - eh) * S, cx + (ex + ew) * S, cy + (12 + eh) * S), sc((246, 246, 252)))
        d.circ(cx + (ex + lx * 7) * S, cy + (12 + ly * 6) * S, pr * S, sc((16, 12, 22)))
        d.circ(cx + (ex + lx * 7 - 3) * S, cy + (8 + ly * 6) * S, 2.6 * S, (255, 255, 255))
    d.line([(cx - 46 * S, cy + (-22 + by) * S), (cx - 16 * S, cy + (-30 + by) * S)], sc(HAIR), 6 * S)
    d.line([(cx + 16 * S, cy + (-30 + by) * S), (cx + 46 * S, cy + (-22 + by) * S)], sc(HAIR), 6 * S)
    d.ell((cx - 9 * S, cy + 46 * S, cx + 9 * S, cy + 62 * S), sc((90, 40, 54)))
    if pose == "hug":
        d.ell((cx - 102 * S, cy + 62 * S, cx + 4 * S, cy + 262 * S), pants)               # knees
        d.ell((cx - 4 * S, cy + 62 * S, cx + 102 * S, cy + 262 * S), pants)
        d.rect((cx - 126 * S, cy + 140 * S, cx + 126 * S, cy + 200 * S), hood, r=30 * S)  # arms around knees
        d.circ(cx - 14 * S, cy + 170 * S, 22 * S, skin)
        d.circ(cx + 14 * S, cy + 170 * S, 22 * S, skin)
        d.ell((cx - 100 * S, cy + 280 * S, cx - 10 * S, cy + 316 * S), sc((30, 26, 40)))
        d.ell((cx + 10 * S, cy + 280 * S, cx + 100 * S, cy + 316 * S), sc((30, 26, 40)))


def stick(d, cx, floor_y, h, color, phone=True):
    hr = h * 0.12
    head_y = floor_y - h + hr
    hip = floor_y - h * 0.42
    sh = head_y + hr + h * 0.06
    w = max(2, h * 0.055)
    d.circ(cx, head_y, hr, color)
    d.line([(cx, head_y + hr), (cx, hip)], color, w)
    d.line([(cx, hip), (cx - h * 0.14, floor_y)], color, w)
    d.line([(cx, hip), (cx + h * 0.14, floor_y)], color, w)
    d.line([(cx, sh), (cx - h * 0.18, hip - h * 0.02)], color, w)
    d.line([(cx, sh), (cx + h * 0.16, sh + h * 0.10), (cx + h * 0.10, sh - h * 0.02)], color, w)
    if phone:
        px, py = cx + h * 0.10, sh - h * 0.04
        d.glow(px, py, h * 0.16, (130, 170, 255), 0.6)
        d.rect((px - h * 0.035, py - h * 0.06, px + h * 0.035, py + h * 0.06), (210, 225, 255), r=2)


# =====================================================================
#  SCENE KINDS: setup(scene) -> state ; frame(state, scene, t, f) -> RGB image
# =====================================================================

# ---------------------------------------------------------------- exterior
def exterior_setup(sc):
    rng = random.Random(4)
    img, d = canvas()
    d.grad((0, 0, W, 1600), (8, 10, 32), (44, 24, 72))
    for _ in range(70):
        d.circ(rng.uniform(0, W), rng.uniform(0, 900), rng.uniform(1, 2.6), (220, 220, 255, rng.randint(60, 210)))
    d.glow(860, 250, 80, (170, 170, 240), 0.45)
    d.circ(860, 250, 48, (238, 232, 208))
    d.circ(878, 238, 40, (20, 16, 50))
    for bx0, by, bx1, col in ((0, 760, 175, (20, 18, 44)), (905, 660, W, (24, 20, 50))):
        d.rect((bx0, by, bx1, 1600), col)
        for wy in range(by + 40, 1540, 90):
            for wx in range(bx0 + 24, bx1 - 30, 60):
                d.rect((wx, wy, wx + 26, wy + 34), (30, 28, 62))
    # main building
    x0, x1, top, base, fh = 180, 900, 470, 1580, 180
    d.rect((250, 340, 370, 452), (36, 24, 40), r=8)                       # water tank
    d.rect((262, 452, 272, 470), (36, 24, 40))
    d.rect((348, 452, 358, 470), (36, 24, 40))
    d.rect((700, 380, 708, 452), (36, 24, 40))                            # antenna
    d.grad((x0, top, x1, base), (122, 54, 50), (84, 36, 42))
    for _ in range(170):                                                  # a few flat bricks
        bx, by = rng.uniform(x0, x1 - 40), rng.uniform(top, base - 14)
        d.rect((bx, by, bx + 38, by + 14), (150, 74, 64, 34) if rng.random() < 0.5 else (60, 22, 30, 40), r=3)
    d.rect((160, 448, 920, 492), (74, 40, 48), r=6)                       # roof ledge
    windows = {}
    for floor in range(1, 7):
        ft = base - floor * fh
        d.rect((x0, ft + fh - 12, x1, ft + fh - 2), (136, 66, 58))        # floor band
        for ci, (col, cx) in enumerate(zip("ABC", (330, 540, 750))):
            if floor == 1 and col == "B":
                continue
            wb = (cx - 64, ft + 30, cx + 64, ft + 142)
            windows[f"{floor}{col}"] = wb
            d.rect((wb[0] - 10, wb[1] - 10, wb[2] + 10, wb[3] + 16), (62, 30, 38), r=6)
            if f"{floor}{col}" == "4A":
                d.grad(wb, (255, 214, 140), (255, 160, 70))
                d.rect((wb[0], wb[1], wb[0] + 26, wb[3]), (200, 90, 80))  # curtains
                d.rect((wb[2] - 26, wb[1], wb[2], wb[3]), (200, 90, 80))
            else:
                d.grad(wb, (26, 28, 64), (40, 34, 78))
                d.poly([(wb[0] + 20, wb[3]), (wb[0] + 70, wb[1]), (wb[0] + 92, wb[1]), (wb[0] + 42, wb[3])],
                       (255, 255, 255, 14))
            d.rect((cx - 3, wb[1], cx + 3, wb[3]), (62, 30, 38))
            d.rect((wb[0] - 14, wb[3] + 8, wb[2] + 14, wb[3] + 20), (150, 110, 110), r=4)
    # entrance
    d.rect((470, 1446, 610, base), (40, 24, 32), r=6)
    d.rect((486, 1462, 594, base), (70, 54, 70), r=4)
    d.rect((496, 1472, 584, 1530), (255, 200, 120, 90), r=4)
    d.rect((440, 1408, 640, 1446), (120, 22, 36), r=10)
    d.text((540, 1428), "MAPLE COURT", ("bold", 22), (255, 230, 220))
    # street
    d.rect((0, 1580, W, 1650), (46, 40, 68))
    d.rect((0, 1650, W, H), (16, 14, 28))
    for x in range(40, W, 200):
        d.rect((x, 1780, x + 110, 1792), (70, 64, 90), r=6)
    d.rect((84, 1150, 98, 1582), (34, 30, 44))
    d.rect((58, 1128, 124, 1158), (34, 30, 44), r=10)
    d.rect((66, 1156, 116, 1168), (255, 214, 150), r=6)
    base_img = down(img)
    glow(base_img, 91, 1180, 140, LAMP, 0.5)
    glow(base_img, 330, 1000, 150, LAMP, 0.55)
    flash = base_img.copy()
    wb = windows["4A"]
    glow(flash, (wb[0] + wb[2]) / 2, (wb[1] + wb[3]) / 2, 140, (120, 170, 255), 0.85)
    return {"base": base_img, "flash": flash, "t_flash": sc.cue(sc.visual.get("flash"), 0.5),
            "focus": ((wb[0] + wb[2]) / 2, (wb[1] + wb[3]) / 2)}


def exterior_frame(st, sc, t, f):
    if t < st["t_flash"]:
        return st["base"].copy()
    k = t - st["t_flash"]
    a = min(1, k / 0.15) * (0.65 + 0.35 * math.sin(k * 9))
    return Image.blend(st["base"], st["flash"], max(0, min(1, a)))


# ---------------------------------------------------------------- chat
AREA_TOP, AREA_BOT = 458, 1395


def is_emoji(ch):
    o = ord(ch)
    return o >= 0x1F300 or 0x2600 <= o <= 0x27BF


def text_runs(d, x, y, text, f, fill, size):
    """Draw text with vector hearts for heart emoji. y is the baseline."""
    for ch in text:
        if is_emoji(ch):
            heart(d, x + size * 0.55, y - size * 0.38, size * 0.48, HEARTS.get(ch, YELLOW))
            x += size * 1.1
        elif ch == "\ufe0f":
            continue
        else:
            d.text((x, y), ch, font=f, fill=fill, anchor="ls")
            x += f.getlength(ch)
    return x


def text_len(text, f, size):
    return sum(size * 1.1 if is_emoji(c) else (0 if c == "\ufe0f" else f.getlength(c)) for c in text)


def wrap(text, f, size, max_w):
    lines = []
    for para in text.split("\n"):
        cur = ""
        for w in para.split(" "):
            test = (cur + " " + w).strip()
            if cur and text_len(test, f, size) > max_w:
                lines.append(cur)
                cur = w
            else:
                cur = test
        lines.append(cur)
    return lines


def msg_sprite(m, dots=0):
    """Render one chat element at 2x then downscale. Returns RGBA sprite placed at x=0 of an 880px column."""
    S = 2
    CW = 880
    typ = m["type"]
    if typ == "7c":
        m = dict(m, frm="7C")
    if typ in ("divider", "sys"):
        size = 26 if typ == "divider" else 28
        f = semi(size * S)
        tw = f.getlength(m["text"])
        h = 64 if typ == "sys" else 50
        img = Image.new("RGBA", (CW * S, h * S), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        if typ == "sys":
            d.rounded_rectangle(((CW * S - tw) / 2 - 26 * S, 6 * S, (CW * S + tw) / 2 + 26 * S, (h - 6) * S),
                                radius=26 * S, fill=(52, 46, 80))
        d.text((CW * S / 2, h * S / 2), m["text"], font=f, fill=(190, 186, 214), anchor="mm")
        return img.resize((CW, h), Image.LANCZOS)
    size = 36
    f = semi(size * S) if typ != "7c" else bold(size * S)
    maxw = 560
    if typ == "typing":
        lines, bw, bh = [], 150, 76
    else:
        lines = wrap(m["text"], f, size * S, maxw * S)
        bw = max(text_len(l, f, size * S) for l in lines) / S + 52
        bh = len(lines) * 48 + 36
    name = m.get("name", m.get("frm", ""))
    show_name = typ in ("in", "typing", "7c")
    name_h = 40 if show_name else 0
    h = int(bh + name_h + 6)
    img = Image.new("RGBA", (CW * S, h * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if typ == "out":
        bx0 = CW - bw
    else:
        bx0 = 92
        frm = m.get("frm", "")
        col = m.get("color", UNIT_COLORS.get(frm, (150, 150, 200)))
        av_fill = (30, 8, 14) if frm == "7C" else tuple(int(c * 0.55) for c in col)
        ay = (name_h + bh - 34) * S
        d.ellipse((8 * S, ay - 34 * S, 76 * S, ay + 34 * S), fill=av_fill,
                  outline=RED if frm == "7C" else None, width=3 * S)
        d.text((42 * S, ay), frm, font=bold(24 * S), fill=RED if frm == "7C" else WHITE, anchor="mm")
        if show_name:
            d.text((bx0 * S + 8 * S, 30 * S), f"{frm} is typing..." if typ == "typing" else
                   ("7C" if typ == "7c" else name),
                   font=bold(26 * S), fill=col, anchor="ls")
    by0 = name_h
    if typ == "7c":
        d.rounded_rectangle((bx0 * S, by0 * S, (bx0 + bw) * S, (by0 + bh) * S), radius=30 * S,
                            fill=(46, 8, 18), outline=RED, width=3 * S)
    elif typ == "out":
        d.rounded_rectangle((bx0 * S, by0 * S, (bx0 + bw) * S, (by0 + bh) * S), radius=30 * S, fill=(40, 110, 230))
    else:
        d.rounded_rectangle((bx0 * S, by0 * S, (bx0 + bw) * S, (by0 + bh) * S), radius=30 * S, fill=(48, 44, 76))
    if typ == "typing":
        for i in range(3):
            c = (230, 230, 240) if i == dots else (120, 116, 150)
            cx = (bx0 + 42 + i * 33) * S
            d.ellipse((cx - 10 * S, (by0 + 38 - 10) * S, cx + 10 * S, (by0 + 38 + 10) * S), fill=c)
    for i, l in enumerate(lines):
        text_runs(d, (bx0 + 26) * S, (by0 + 18 + 36 + i * 48) * S, l, f, WHITE, size * S)
    return img.resize((CW, h), Image.LANCZOS)


def chat_setup(sc):
    v = sc.visual
    img, d = canvas()
    morning = v.get("morning")
    bgk = v.get("bg", "morning" if morning else "night")
    if bgk == "morning":
        d.grad((0, 0, W, H), (255, 190, 120), (150, 80, 110))
    elif bgk == "cool":                                   # gray-blue early morning
        d.grad((0, 0, W, H), (58, 66, 92), (24, 26, 42))
    elif bgk == "table":                                  # phone lying on a wooden table
        d.grad((0, 0, W, H), (96, 72, 62), (44, 32, 32))
        for y in range(80, H, 190):
            d.rect((0, y, W, y + 6), (40, 28, 26, 120))
    else:
        d.grad((0, 0, W, H), (14, 12, 34), (30, 16, 46))
    d.rect((54, 196, 1026, 1888), (12, 12, 18), r=96)
    d.rect((62, 204, 1018, 1880), (34, 34, 46), r=90)
    d.grad((76, 218, 1004, 1866), (22, 20, 42) if morning else (14, 14, 32), (18, 14, 34), r=78)
    d.rect((440, 236, 640, 272), (4, 4, 8), r=18)                                  # notch
    d.rect((76, 290, 1004, 440), (26, 24, 48))                                    # header
    d.rect((76, 440, 1004, 442), (60, 56, 92))
    d.line([(130, 340), (112, 365), (130, 390)], (150, 160, 255), 6)              # back chevron
    av_txt, av_col = v.get("avatar", ("?", (90, 90, 120)))
    d.circ(206, 365, 46, av_col)
    if av_txt == "7C":
        d.d.ellipse(d.B((160, 319, 252, 411)), outline=RED, width=6)
    d.text((206, 365), av_txt, ("heavy", 34 if len(av_txt) > 1 else 40), RED if av_txt == "7C" else WHITE)
    d.text((276, 352), v["title"], ("bold", 42), WHITE, anchor="ls")
    d.text((276, 400), v.get("sub", ""), ("semi", 28), (150, 146, 180), anchor="ls")
    d.circ(930, 365, 10, (150, 160, 255))
    d.circ(930, 365, 4, (26, 24, 48))
    d.rect((106, 1748, 860, 1824), (40, 38, 62), r=38)                            # input bar
    d.text((150, 1797), "Message", ("semi", 32), (120, 116, 150), anchor="ls")
    d.circ(930, 1786, 38, (64, 110, 230))
    d.poly([(916, 1772), (948, 1786), (916, 1800)], WHITE)
    base = down(img)
    bd = ImageDraw.Draw(base)
    bd.text((128, 268), sc.cfg["clock"].split()[0], font=bold(28), fill=WHITE, anchor="ls")
    bd.rounded_rectangle((900, 248, 946, 270), radius=6, outline=WHITE, width=3)
    bd.rectangle((905, 253, 930, 265), fill=WHITE)
    if morning:
        glow(base, 980, 120, 520, (255, 190, 120), 0.35)
    items = []
    for m in v.get("history", []):
        items.append({"m": m, "t0": None, "t1": None, "spr": msg_sprite(m)})
    for m in v.get("msgs", []):
        it = {"m": m, "t0": sc.cue(m.get("at"), 0.2), "t1": sc.cue(m.get("until")), "spr": msg_sprite(m)}
        if m["type"] == "typing":
            it["frames"] = [msg_sprite(m, i) for i in range(3)]
        items.append(it)
    return {"base": base, "items": items}


def chat_frame(st, sc, t, f):
    img = st["base"].copy()
    layer = Image.new("RGBA", (W, AREA_BOT - AREA_TOP), (0, 0, 0, 0))
    vis = []
    for it in st["items"]:
        if it["t0"] is not None and t < it["t0"]:
            continue
        if it["t1"] is not None and t >= it["t1"]:
            continue
        p = 1.0 if it["t0"] is None else min(1, (t - it["t0"]) / 0.28)
        e = 1 - (1 - p) ** 3
        spr = it["frames"][int(t * 6) % 3] if "frames" in it else it["spr"]
        vis.append((spr, e, it["m"]["type"]))
    y = layer.height
    gap = 20
    for spr, e, typ in reversed(vis):
        y -= (spr.height + gap) * e
        dx = int((1 - e) * (60 if typ == "out" else -60 if typ not in ("sys", "divider") else 0))
        dy = int((1 - e) * 40)
        layer.paste(with_alpha(spr, e), (100 + dx, int(y) + dy), with_alpha(spr, e))
    img.paste(layer, (0, AREA_TOP), layer)
    return img


# ---------------------------------------------------------------- building cutaway
COLS = "ABC"


def cut_rooms(base_y, fh=170):
    x0, x1, wall, gap = 110, 970, 0, 14
    rw = (x1 - x0 - 2 * gap) / 3
    rooms = {}
    for floor in range(1, 7):
        top = base_y - floor * fh
        for c, col in enumerate(COLS):
            bx = x0 + c * (rw + gap)
            rooms[f"{floor}{col}"] = (bx, top + 4, bx + rw, top + fh - 14)
    return rooms


def draw_cutaway(d, rooms, base_y, lit, figures, rng):
    """lit: set of room names that are lit."""
    d.rect((90, base_y - 6 * 170 - 30, 990, base_y + 8), (58, 48, 92), r=8)       # building shell
    d.rect((80, base_y - 6 * 170 - 40, 1000, base_y - 6 * 170 - 12), (76, 64, 116), r=8)  # roof slab
    for name, (bx, by, ex, ey) in rooms.items():
        on = name in lit
        if on:
            d.grad((bx, by, ex, ey), (128, 82, 66), (186, 120, 80))
            fig = (40, 26, 44)
        else:
            d.grad((bx, by, ex, ey), (20, 20, 50), (32, 28, 66))
            fig = (176, 182, 222)
        d.rect((bx, ey - 16, ex, ey), (34, 26, 46))
        rw = ex - bx
        r2 = random.Random(name)
        if name == "4A":
            d.rect((bx + 18, ey - 52, bx + rw * 0.62, ey - 16), (90, 64, 120), r=6)   # bed
            if on:
                glow(d.img, (bx + rw * 0.8) * SS, (ey - 70) * SS, 50 * SS, LAMP, 0.8)
            d.rect((ex - 34, ey - 58, ex - 30, ey - 16), (40, 30, 40))
            d.poly([(ex - 46, ey - 58), (ex - 18, ey - 58), (ex - 24, ey - 76), (ex - 40, ey - 76)], LAMP)
            draw_sam(d, bx + rw * 0.36, ey - 128, 0.22, pose="sit", look=(0, 1))
            d.glow(bx + rw * 0.36 + 10, ey - 78, 22, (130, 170, 255), 0.7)
        elif figures == "sleep":
            d.rect((bx + 16, ey - 50, bx + rw * 0.72, ey - 16), (80, 62, 116) if not on else (130, 70, 80), r=6)
            d.ell((bx + 22, ey - 66, bx + 70, ey - 46), (200, 200, 226))
            d.circ(bx + 50, ey - 62, 13, fig)
            d.rect((bx + 62, ey - 66, bx + rw * 0.72, ey - 44), (98, 80, 150) if not on else (150, 90, 100), r=10)
            for k in range(3):
                d.text((bx + rw * 0.78 + k * 12, ey - 74 - k * 16), "z", ("bold", 18 + k * 4), (170, 176, 220))
        else:
            if r2.random() < 0.5:
                d.rect((bx + 14, ey - 46, bx + rw * 0.38, ey - 16), (70, 50, 100) if not on else (120, 64, 74), r=5)
            d.rect((ex - 44, ey - 96, ex - 18, ey - 16), (60, 40, 46) if on else (40, 34, 66))
            stick(d, bx + rw * r2.uniform(0.5, 0.62), ey - 16, (ey - by) * 0.66, fig)
        d.text((bx + 14, by + 22), name, ("heavy", 24), (255, 255, 255, 170) if on else (150, 150, 200), anchor="ls")


def cutaway_setup(sc):
    v = sc.visual
    rng = random.Random(9)
    if v.get("mode") == "pan":
        TH = 2960
        img, d = canvas(h=TH)
        d.grad((0, 0, W, TH), (6, 6, 22), (34, 22, 62))
        for _ in range(140):
            d.circ(rng.uniform(0, W), rng.uniform(0, 1700), rng.uniform(1, 2.6), (220, 220, 255, rng.randint(50, 200)))
        base_y = 2800
        rooms = cut_rooms(base_y)
        roof = base_y - 6 * 170 - 40
        # empty roof: access hut with a red sliver under the door
        d.rect((690, roof - 150, 850, roof), (30, 26, 48), r=6)
        d.rect((730, roof - 116, 800, roof), (16, 12, 24), r=4)
        d.rect((730, roof - 6, 800, roof), RED)
        d.glow(765, roof - 4, 46, RED, 0.6)
        d.rect((220, roof - 70, 228, roof), (30, 26, 48))
        d.rect((120, roof - 24, 960, roof), (44, 38, 72))
        draw_cutaway(d, rooms, base_y, {"4A"}, "sleep", rng)
        d.rect((0, base_y + 8, W, TH), (14, 10, 24))
        for floor in range(1, 7):
            bx, by, ex, ey = rooms[f"{floor}A"]
            d.text((52, (by + ey) / 2), str(floor), ("heavy", 40), (150, 140, 200))
        d.text((52, roof - 85), "7?", ("heavy", 40), (120, 30, 44))
        tall = down(img)
        return {"tall": tall, "t_end": sc.cue(v.get("pan_end"), sc.voice_end), "pan": True}
    # lights-out mode
    base_y = 1440
    rooms = cut_rooms(base_y)
    imgs = {}
    for state in ("lit", "dark"):
        img, d = canvas()
        d.grad((0, 0, W, H), (8, 8, 26), (30, 18, 54))
        for _ in range(60):
            d.circ(rng.uniform(0, W), rng.uniform(0, 340), rng.uniform(1, 2.4), (220, 220, 255, rng.randint(50, 200)))
        d.rect((0, base_y + 8, W, H), (14, 10, 24))
        lit = set(rooms) if state == "lit" else {"4A"}
        draw_cutaway(d, rooms, base_y, lit, "stand", rng)
        imgs[state] = down(img)
    # schedule: top floor first, left to right; 2B last
    last = v.get("last", "2B")
    t_last_cue = sc.cue(v.get("last_cue"), sc.voice_end * 0.7)
    order = [f"{fl}{c}" for fl in range(6, 0, -1) for c in COLS if f"{fl}{c}" not in ("4A", last)]
    t0, t1 = 0.35, max(0.8, t_last_cue - 0.25)
    off_at = {name: t0 + (t1 - t0) * i / max(1, len(order) - 1) for i, name in enumerate(order)}
    off_at[last] = sc.cue(v.get("last_off"), sc.voice_end)
    return {"imgs": imgs, "rooms": rooms, "off_at": off_at, "last": last, "t_last_cue": t_last_cue, "pan": False,
            "focus": (540, 900)}


def cutaway_frame(st, sc, t, f):
    if st["pan"]:
        tall = st["tall"]
        p = min(1, max(0, (t - 0.25) / max(0.3, st["t_end"] - 0.25)))
        e = p * p * (3 - 2 * p)
        y0 = (tall.height - H) * (1 - e) + 300 * e
        return tall.crop((0, int(y0), W, int(y0) + H))
    img = st["imgs"]["dark"].copy()
    lit_img = st["imgs"]["lit"]
    for name, box in st["rooms"].items():
        if name == "4A":
            continue
        ta = st["off_at"][name]
        if t < ta or (t - ta < 0.12 and int((t - ta) * 40) % 2 == 0):      # quick flicker as it dies
            b = tuple(int(v) for v in box)
            img.paste(lit_img.crop(b), b[:2])
    last = st["rooms"][st["last"]]
    if st["t_last_cue"] - 0.3 <= t < st["off_at"][st["last"]] + 0.6:
        a = int(140 + 110 * math.sin(t * 10))
        d = ImageDraw.Draw(img, "RGBA")
        d.rounded_rectangle((last[0] - 6, last[1] - 6, last[2] + 6, last[3] + 6), radius=10,
                            outline=RED + (max(0, min(255, a)),), width=6)
    return img


# ---------------------------------------------------------------- rule card
def rule_setup(sc):
    v = sc.visual
    img, d = canvas()
    d.grad((0, 0, W, H), (16, 8, 24), (4, 2, 10))
    bg = down(img)
    glow(bg, 540, 900, 420, RED, 0.22)
    CWd, CHt = 900, 900
    card = Image.new("RGBA", (CWd * SS, CHt * SS), (0, 0, 0, 0))
    c = SD(card)
    c.rect((10, 10, CWd - 10, CHt - 10), RED, r=46)
    c.rect((22, 22, CWd - 22, CHt - 22), (26, 8, 18), r=36)
    card = card.resize((CWd, CHt), Image.LANCZOS)
    cd = ImageDraw.Draw(card)
    cd.text((CWd / 2, 190), f"RULE {v['num']}", font=heavy(130), fill=RED, anchor="ms")
    cd.rectangle((CWd / 2 - 160, 236, CWd / 2 + 160, 242), fill=(224, 36, 58, 140))
    body = render_markup(v["text"], 92, 740, stroke=0, shadow=False, line_h=1.06, max_h=520)
    card.paste(body, (int(CWd / 2 - body.width / 2), int(560 - body.height / 2)), body)
    cd.text((CWd / 2, CHt - 60), "\u2014 7C", font=bold(40), fill=(170, 130, 140), anchor="ms")
    card = colored_glow(card, RED, radius=30, strength=0.9)
    return {"bg": bg, "card": card, "focus": (540, 880)}


def rule_frame(st, sc, t, f):
    img = st["bg"].copy()
    paste_pop(img, st["card"], 540, 880, f - 1)
    return img


# ---------------------------------------------------------------- elevator
def elevator_setup(sc):
    v = sc.visual
    img, d = canvas()
    d.grad((0, 0, W, H), (14, 12, 28), (30, 22, 46))
    d.rect((0, 1840, W, H), (20, 16, 30))
    d.rect((160, 830, 920, H), (64, 64, 84), r=12)
    d.grad((196, 866, 884, H), (92, 96, 122), (50, 52, 70))
    d.rect((536, 866, 544, H), (28, 28, 40))
    d.poly([(260, 900), (330, 900), (250, 1700), (220, 1700)], (255, 255, 255, 14))
    d.poly([(620, 900), (660, 900), (600, 1700), (580, 1700)], (255, 255, 255, 10))
    d.rect((300, 360, 780, 740), (54, 54, 70), r=34)
    d.rect((322, 382, 758, 718), (6, 4, 8), r=24)
    d.rect((950, 1080, 1020, 1280), (54, 54, 70), r=12)
    d.circ(985, 1140, 20, (120, 30, 40))
    d.circ(985, 1220, 20, (60, 60, 76))
    base = down(img)
    bd = ImageDraw.Draw(base)
    bd.text((620, 552), "8", font=mono(300), fill=(46, 8, 14), anchor="mm")
    t_start = sc.cue(v.get("start"), 1.0)
    t7 = sc.cue(v.get("seven"), sc.voice_end - 0.5)
    step = min(0.34, max(0.12, (t7 - 0.3 - t_start) / 6))
    return {"base": base, "t_start": t_start, "t7": t7, "step": step, "focus": (540, 560)}


def elevator_frame(st, sc, t, f):
    img = st["base"].copy()
    if t >= st["t7"]:
        num = 7
    elif t < st["t_start"]:
        num = 1
    else:
        num = min(6, 1 + int((t - st["t_start"]) / st["step"]))
    moving = st["t_start"] <= t < st["t7"]
    k = t - st["t7"]
    hot = num == 7
    strength = 0.55 if not hot else 0.9 + 0.1 * math.sin(k * 20)
    glow(img, 580, 552, 230 if hot else 180, RED, strength)
    d = ImageDraw.Draw(img)
    if not (hot and 0 <= k < 0.3 and int(k * 20) % 2):
        d.text((620, 552), str(num), font=mono(300), fill=(255, 60, 80) if hot else RED, anchor="mm")
    if moving and int(t * 4) % 2 == 0 or (not moving and not hot):
        d.polygon([(400, 600), (470, 600), (435, 520)], fill=RED)
    return img


# ---------------------------------------------------------------- bedroom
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


def bedroom_draw(pose, lamp, shadows):
    img, d = canvas()
    d.grad((0, 0, W, 1262), (20, 18, 48), (40, 28, 72))
    d.grad((0, 1262, W, H), (30, 22, 50), (8, 7, 20))
    d.rect((0, 1250, W, 1268), (34, 26, 60))
    # window w/ blinds
    d.rect((300, 330, 620, 640), (54, 46, 100), r=8)
    d.grad((316, 346, 604, 624), (14, 16, 52), (52, 30, 86))
    for y in range(352, 620, 26):
        d.rect((316, y, 604, y + 12), (60, 52, 108, 200))
    # door
    d.rect((744, 560, 1020, 1262), (52, 38, 62), r=6)
    d.rect((762, 576, 1002, 1258), (82, 56, 74), r=4)
    d.rect((790, 610, 974, 880), (72, 48, 66), r=8)
    d.rect((790, 920, 974, 1210), (72, 48, 66), r=8)
    d.circ(796, 950, 13, (210, 176, 110))
    d.rect((762, 1252, 1002, 1264), (255, 226, 170))                       # light gap under door
    d.poly([(762, 1268), (1002, 1268), (1050, 1340), (720, 1340)], (255, 220, 160, 30))
    if shadows:
        d.rect((832, 1252, 872, 1264), (16, 10, 16))
        d.rect((898, 1252, 938, 1264), (16, 10, 16))
        d.poly([(832, 1268), (872, 1268), (884, 1340), (826, 1340)], (8, 6, 12, 120))
        d.poly([(898, 1268), (938, 1268), (954, 1340), (894, 1340)], (8, 6, 12, 120))
    # nightstand + lamp
    d.rect((30, 1080, 200, 1300), (64, 44, 68), r=8)
    d.rect((20, 1068, 210, 1090), (86, 60, 90), r=6)
    d.rect((106, 1000, 122, 1070), (44, 32, 44))
    d.rect((80, 1056, 148, 1070), (44, 32, 44), r=4)
    shade = tuple(int(c * (0.35 + 0.65 * lamp)) for c in LAMP)
    d.poly([(70, 920), (158, 920), (182, 1004), (46, 1004)], shade)
    # bed
    d.rect((220, 930, 262, 1310), (78, 44, 88), r=18)
    d.rect((250, 1210, 720, 1300), (62, 36, 74), r=8)
    d.rect((250, 1120, 720, 1220), (120, 114, 168), r=14)
    d.ell((262, 1070, 400, 1134), (156, 156, 200))
    d.rect((470, 1092, 720, 1222), (68, 54, 136), r=40)
    if pose == "sit":
        draw_sam(d, 500, 820, 1.0, pose="sit", look=(1, -0.2), lit=0.75 + 0.25 * lamp)
    elif pose == "hug":
        draw_sam(d, 470, 860, 1.0, pose="hug", look=(1, 0.1), lit=0.7 + 0.3 * lamp)
    out = down(img)
    glow(out, 114, 960, 300 if lamp > 0.6 else 180, LAMP, 0.55 * lamp + 0.05)
    return out


def bedroom_setup(sc):
    v = sc.visual
    pose = v.get("pose", "sit")
    st = {"focus": (560, 980)}
    st["on"] = bedroom_draw(pose, 1.0, False)
    st["dim"] = bedroom_draw(pose, 0.25, False)
    st["shadow"] = bedroom_draw(pose, 1.0, True) if v.get("shadows") else None
    st["t_shadow"] = sc.cue(v.get("shadows"), 1e9)
    fl = [x for x in sc.cfg.get("fx", []) if x[0] == "flicker"]
    st["wins"] = flicker_windows(sc.dur, fl[0][1]) if fl else []
    return st


def bedroom_frame(st, sc, t, f):
    if st["shadow"] is not None and t >= st["t_shadow"]:
        return st["shadow"].copy()
    lv = flicker_level(t, st["wins"])
    if lv >= 1:
        return st["on"].copy()
    return Image.blend(st["dim"], st["on"], lv)


# ---------------------------------------------------------------- peephole
PEEP_C, PEEP_R = (540, 860), 470


def hallway(light):
    S = 2000
    img = Image.new("RGB", (S, S))
    d = SD(img, 2)

    def c(on, off):
        return tuple(int(off[i] + (on[i] - off[i]) * light) for i in range(3))
    d.poly([(0, 0), (1000, 0), (590, 390), (410, 390)], c((76, 72, 62), (12, 12, 18)))
    d.poly([(0, 0), (410, 390), (410, 630), (0, 1000)], c((96, 86, 70), (18, 16, 24)))
    d.poly([(1000, 0), (590, 390), (590, 630), (1000, 1000)], c((82, 74, 60), (15, 14, 20)))
    d.poly([(0, 1000), (410, 630), (590, 630), (1000, 1000)], c((60, 42, 46), (12, 9, 14)))
    d.poly([(290, 1000), (470, 630), (530, 630), (710, 1000)], c((118, 32, 42), (26, 8, 12)))
    d.rect((410, 390, 590, 630), c((64, 58, 50), (10, 10, 14)))
    d.rect((462, 468, 538, 630), c((54, 34, 28), (8, 6, 8)))
    for xa, xb in ((90, 210), (290, 345)):
        for side in (0, 1):
            def top(x): return 0.951 * x
            def bot(x): return 1000 - 0.902 * x
            pts = []
            for x, which in ((xa, 0), (xb, 0), (xb, 1), (xa, 1)):
                yt, yb = top(x), bot(x)
                y = yt + 0.30 * (yb - yt) if which == 0 else yb - 0.01 * (yb - yt)
                pts.append((x if side == 0 else 1000 - x, y))
            d.poly(pts, c((70, 46, 36), (12, 9, 10)))
    d.ell((440, 150, 560, 192), c((255, 250, 214), (40, 40, 40)))
    if light > 0:
        d.glow(500, 190, 300, (255, 238, 190), 0.55 * light)
        d.glow(500, 820, 260, (255, 230, 180), 0.18 * light)
    d.rect((468, 428, 532, 456), RED, r=4)
    d.glow(500, 442, 70, RED, 0.7)
    return img


def fisheye(src, D):
    N = D * 2
    yy, xx = np.mgrid[0:N, 0:N].astype(np.float32)
    u = (xx + 0.5) / N * 2 - 1
    v = (yy + 0.5) / N * 2 - 1
    r = np.sqrt(u * u + v * v)
    k = 0.55
    sc_ = k + (1 - k) * r * r
    S = src.width
    sx = ((u * sc_ + 1) / 2 * S).clip(0, S - 1).astype(np.int32)
    sy = ((v * sc_ + 1) / 2 * S).clip(0, S - 1).astype(np.int32)
    out = np.asarray(src)[sy, sx].astype(np.float32)
    out *= (1 - 0.8 * np.clip((r - 0.7) / 0.3, 0, 1) ** 1.5)[..., None]
    out[r > 1] = 0
    return Image.fromarray(out.astype(np.uint8)).resize((D, D), Image.LANCZOS)


def peephole_setup(sc):
    img, d = canvas((10, 8, 12))
    cx, cy = PEEP_C
    for i in range(14):
        y = 120 + i * 130
        d.rect((0, y, W, y + 6), (16, 11, 14))
    d.circ(cx, cy, PEEP_R + 40, (54, 46, 58))
    d.circ(cx, cy, PEEP_R + 22, (30, 26, 34))
    frame = down(img)
    D = PEEP_R * 2
    mask = Image.new("L", (D * 2, D * 2), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, D * 2 - 1, D * 2 - 1), fill=255)
    mask = mask.resize((D, D), Image.LANCZOS)
    hl = Image.new("RGBA", (D, D), (0, 0, 0, 0))
    ImageDraw.Draw(hl).arc((40, 40, D - 40, D - 40), 200, 250, fill=(255, 255, 255, 50), width=14)
    states = {}
    for lv in (1.0, 0.5, 0.35, 0.15):
        im = frame.copy()
        im.paste(fisheye(hallway(lv), D), (cx - PEEP_R, cy - PEEP_R), mask)
        im.paste(hl, (cx - PEEP_R, cy - PEEP_R), hl)
        states[lv] = im
    fl = [x for x in sc.cfg.get("fx", []) if x[0] == "flicker"]
    return {"states": states, "wins": flicker_windows(sc.dur, fl[0][1]) if fl else [], "focus": PEEP_C}


def peephole_frame(st, sc, t, f):
    return st["states"][flicker_level(t, st["wins"])].copy()


# ---------------------------------------------------------------- end card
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
#  PART 2 SCENE KINDS  (early-morning scenes use cooler gray-blue light)
# =====================================================================
DAY = (190, 205, 228)                       # gray-blue morning light


def lerp(a, b, t):
    return a + (b - a) * t


def hallway_persp(d, door, end, light=1.0):
    """One-point hallway seen through `door` (x0,y0,x1,y1) toward an end wall `end` with a window."""
    x0, y0, x1, y1 = door
    e0, f0, e1, f1 = end
    d.poly([(x0, y0), (x1, y0), (e1, f0), (e0, f0)], (42, 46, 64))
    d.poly([(x0, y0), (e0, f0), (e0, f1), (x0, y1)], (66, 72, 96))
    d.poly([(x1, y0), (e1, f0), (e1, f1), (x1, y1)], (56, 62, 86))
    d.poly([(x0, y1), (e0, f1), (e1, f1), (x1, y1)], (46, 46, 62))
    d.poly([(lerp(x0, x1, 0.3), y1), (lerp(e0, e1, 0.38), f1), (lerp(e0, e1, 0.62), f1), (lerp(x0, x1, 0.7), y1)],
           (74, 42, 54))
    for fa in (0.18, 0.55):                                             # side doors
        for side in (0, 1):
            xa0, ya0t, ya0b = (lerp(x0, e0, fa), lerp(y0, f0, fa), lerp(y1, f1, fa)) if side == 0 else \
                (lerp(x1, e1, fa), lerp(y0, f0, fa), lerp(y1, f1, fa))
            fb = fa + 0.16
            xb0, yb0t, yb0b = (lerp(x0, e0, fb), lerp(y0, f0, fb), lerp(y1, f1, fb)) if side == 0 else \
                (lerp(x1, e1, fb), lerp(y0, f0, fb), lerp(y1, f1, fb))
            d.poly([(xa0, lerp(ya0t, ya0b, 0.28)), (xb0, lerp(yb0t, yb0b, 0.28)), (xb0, yb0b), (xa0, ya0b)],
                   (58, 48, 58))
    d.rect(end, (80, 88, 114))
    ww, wh = (e1 - e0) * 0.6, (f1 - f0) * 0.55
    wcx, wcy = (e0 + e1) / 2, lerp(f0, f1, 0.42)
    d.rect((wcx - ww / 2, wcy - wh / 2, wcx + ww / 2, wcy + wh / 2), DAY)
    d.rect((wcx - 2, wcy - wh / 2, wcx + 2, wcy + wh / 2), (80, 88, 114))
    d.glow(wcx, wcy, (e1 - e0) * 1.1, DAY, 0.4 * light)


# ---------------------------------------------------------------- title card
def title_setup(sc):
    sp = colored_glow(render_markup(sc.visual["text"], 124, 1000, stroke=0, shadow=False), RED, 30, 1.0)
    return {"sp": sp, "focus": (540, 860)}


def title_frame(st, sc, t, f):
    img = Image.new("RGB", (W, H), (3, 2, 5))
    paste_pop(img, st["sp"], W / 2, 860, f - 3)
    return img


# ---------------------------------------------------------------- Sam's door opening
APT_DOOR = (400, 440, 680, 1300)


def aptdoor_setup(sc):
    hall, hd = canvas()
    hallway_persp(hd, APT_DOOR, (494, 700, 586, 840))
    room, d = canvas()
    d.grad((0, 0, W, 1300), (40, 44, 64), (28, 30, 46))
    d.grad((0, 1300, W, H), (32, 32, 44), (10, 10, 18))
    d.rect((0, 1290, W, 1306), (48, 50, 68))
    d.rect((380, 420, 700, 1300), (66, 70, 92), r=6)                      # door frame
    box = [int(v * SS) for v in APT_DOOR]
    room.paste(hall.crop(box), box[:2])
    for hx in (170, 250):                                                 # coat hooks + Sam's gray hoodie
        d.circ(hx, 620, 9, (90, 90, 110))
    d.rect((96, 664, 134, 880), HOOD_D, r=18)                              # sleeves
    d.rect((218, 664, 256, 880), HOOD_D, r=18)
    d.rect((118, 648, 234, 900), HOOD, r=30)                               # body
    d.ell((140, 612, 212, 684), HOOD_D)                                    # hood
    d.rect((140, 800, 212, 846), HOOD_D, r=12)                             # pocket
    d.line([(166, 684), (164, 740)], (220, 220, 230), 4)                   # strings
    d.line([(186, 684), (188, 740)], (220, 220, 230), 4)
    d.rect((800, 760, 840, 820), (60, 62, 82), r=6)                       # light switch
    closed = down(room)
    opened = closed.copy()
    od = ImageDraw.Draw(opened, "RGBA")
    od.polygon([(400, 1300), (680, 1300), (820, 1760), (280, 1760)], fill=DAY + (34,))   # morning light spill
    glow(opened, 540, 1000, 200, DAY, 0.18)
    return {"closed": closed, "open": opened, "focus": (540, 860)}


def aptdoor_frame(st, sc, t, f):
    p = min(1, max(0, (t - 0.3) / max(0.5, sc.dur * 0.55)))
    p = p * p * (3 - 2 * p)
    img = Image.blend(st["closed"], st["open"], p)
    th = math.radians(8 + 62 * p)
    x0, y0, x1, y1 = APT_DOOR
    xr = x0 + (x1 - x0) * math.cos(th)
    dy = 70 * math.sin(th)
    d = ImageDraw.Draw(img, "RGBA")
    d.polygon([(x0, y0), (xr, y0 - dy), (xr, y1 + dy), (x0, y1)], fill=(70, 60, 82))
    d.polygon([(xr, y0 - dy), (xr + 14, y0 - dy + 4), (xr + 14, y1 + dy - 4), (xr, y1 + dy)], fill=(48, 40, 58))
    pw = xr - x0
    for py0, py1 in ((0.08, 0.45), (0.52, 0.92)):                          # door panels
        a, b = lerp(y0, y1, py0), lerp(y0, y1, py1)
        d.polygon([(x0 + pw * 0.15, a - dy * 0.1), (x0 + pw * 0.85, a - dy * 0.75),
                   (x0 + pw * 0.85, b + dy * 0.75), (x0 + pw * 0.15, b + dy * 0.1)], fill=(80, 70, 94))
    d.ellipse((xr - pw * 0.12 - 9, 860, xr - pw * 0.12 + 9, 878), fill=(200, 176, 110))
    return img


# ---------------------------------------------------------------- elevator, out of order
def paper_sign(text, w=440, h=300):
    S2 = 2
    sp = Image.new("RGBA", (w * S2, h * S2), (0, 0, 0, 0))
    d = ImageDraw.Draw(sp)
    d.rectangle((20 * S2, 24 * S2, (w - 20) * S2, (h - 16) * S2), fill=(236, 232, 218))
    rng = random.Random(3)
    f = heavy(78 * S2)
    lines = text.split("\n")
    for li, line in enumerate(lines):
        y = (h / 2 + (li - (len(lines) - 1) / 2) * 92 + 32) * S2
        x = (w / 2) * S2 - f.getlength(line) / 2
        for ch in line:                                                   # wobbly marker letters
            d.text((x, y + rng.uniform(-5, 5) * S2), ch, font=f, fill=(28, 28, 40), anchor="ls")
            x += f.getlength(ch) + rng.uniform(-2, 3) * S2
    for tx in (50, w - 110):                                              # tape strips
        d.rectangle((tx * S2, 8 * S2, (tx + 60) * S2, 40 * S2), fill=(255, 244, 190, 170))
    sp = sp.resize((w, h), Image.LANCZOS)
    return sp.rotate(-4, resample=Image.BICUBIC, expand=True)


def elevator2_setup(sc):
    img, d = canvas()
    d.grad((0, 0, W, H), (58, 64, 88), (34, 38, 56))
    d.rect((0, 1840, W, H), (28, 28, 40))
    d.rect((160, 830, 920, H), (80, 84, 104), r=12)
    d.grad((196, 866, 884, H), (122, 128, 150), (70, 74, 94))
    d.rect((536, 866, 544, H), (40, 42, 56))
    d.poly([(260, 900), (330, 900), (250, 1700), (220, 1700)], (255, 255, 255, 18))
    d.poly([(620, 900), (660, 900), (600, 1700), (580, 1700)], (255, 255, 255, 14))
    d.rect((300, 360, 780, 740), (72, 74, 92), r=34)
    d.rect((322, 382, 758, 718), (4, 4, 6), r=24)                         # display: black
    d.rect((950, 1080, 1020, 1280), (72, 74, 92), r=12)
    d.circ(985, 1140, 20, (50, 52, 64))
    d.circ(985, 1220, 20, (50, 52, 64))
    base = down(img)
    glow(base, 0, 700, 420, DAY, 0.28)
    sign = paper_sign(sc.visual.get("sign", "OUT OF\nORDER"))
    base.paste(sign, (int(540 - sign.width / 2), int(1180 - sign.height / 2)), sign)
    return {"base": base, "focus": (540, 1100)}


def elevator2_frame(st, sc, t, f):
    return st["base"].copy()


# ---------------------------------------------------------------- stairwell going down
def stair_section(num, night=False, hot=False):
    img, d = canvas()
    if night:
        wall, band, floor_, steps, edge, rail, lamp = ((34, 30, 66), (24, 22, 50)), (20, 18, 42), \
            ((24, 20, 48), (12, 10, 26)), (18, 16, 36), (62, 56, 98), (8, 6, 16), (255, 214, 150)
    else:
        wall, band, floor_, steps, edge, rail, lamp = ((86, 92, 112), (66, 70, 90)), (54, 58, 78), \
            ((60, 64, 84), (40, 42, 58)), (44, 46, 62), (100, 104, 126), (28, 28, 38), (236, 238, 220)
    d.grad((0, 0, W, 900), *wall)
    d.rect((0, 880, W, 904), band)
    d.grad((0, 904, W, H), *floor_)
    col = RED if hot else YELLOW
    if hot:
        d.glow(560, 520, 330, RED, 0.75)
    d.text((560, 210), "FLOOR", ("heavy", 64), col + (210,))
    d.text((560, 560), str(num), ("heavy", 520), col + (232,))
    # flight of stairs going down to the right
    pts = [(0, 1080)]
    for i in range(12):
        x, y = i * 96, 1080 + i * 64
        pts += [(x, y), (x + 96, y)]
        pts.append((x + 96, y + 64))
    pts += [(W, H + 200), (0, H + 200)]
    d.poly(pts, steps)
    for i in range(12):
        x, y = i * 96, 1080 + i * 64
        d.rect((x, y, x + 96, y + 8), edge)
    d.line([(0, 960), (W, 960 + 12 * 64 * W / (12 * 96))], rail, 14)  # handrail
    for i in range(1, 12, 3):
        x = i * 96 + 48
        d.line([(x, 960 + x * 64 / 96), (x, 1080 + (i * 64) - 4)], rail, 8)
    d.rect((880, 90, 960, 150), (70, 74, 90), r=10)                       # caged wall lamp
    d.circ(920, 120, 22, lamp)
    d.glow(920, 120, 140, lamp, 0.25 if night else 0.35)
    return down(img)


def stairs_setup(sc):
    v = sc.visual
    secs = [stair_section(n, v.get("night", False), n == v.get("hot")) for n in v["floors"]]
    tall = Image.new("RGB", (W, H * len(secs)))
    for i, s_ in enumerate(secs):
        tall.paste(s_, (0, i * H))
    dim = tall.point(lambda c: int(c * 0.32))
    cues = [sc.cue(c, 0.5 + i) for i, c in enumerate(v["cues"])]
    fl = [x for x in sc.cfg.get("fx", []) if x[0] == "flicker"]
    return {"tall": tall, "dim": dim, "cues": cues, "wins": flicker_windows(sc.dur, fl[0][1]) if fl else [],
            "focus": (540, 900)}


def stairs_frame(st, sc, t, f):
    pos = 0.0
    for i, c in enumerate(st["cues"][1:], start=1):
        p = min(1, max(0, (t - (c - 0.3)) / 0.45))
        pos = max(pos, i - 1 + p * p * (3 - 2 * p))
    y = int(pos * H + 40 * math.sin(t * 2.2))                             # little bob while walking
    y = min(max(0, y), st["tall"].height - H)
    box = (0, y, W, y + H)
    lv = flicker_level(t, st["wins"])
    img = st["tall"].crop(box)
    if lv < 1:
        img = Image.blend(st["dim"].crop(box), img, lv)
    return img


# ---------------------------------------------------------------- 2B's door, slightly open
def door2b_setup(sc):
    img, d = canvas()
    d.grad((0, 0, W, 1340), (74, 82, 108), (48, 52, 74))
    d.grad((0, 1340, W, H), (52, 52, 68), (16, 16, 26))
    d.rect((0, 1326, W, 1346), (40, 42, 58))
    d.rect((340, 400, 740, 1340), (98, 102, 124), r=6)                     # frame
    d.rect((366, 426, 714, 1340), (4, 4, 8))                              # darkness inside
    leaf = [(366, 426), (630, 446), (630, 1322), (366, 1340)]
    d.poly(leaf, (96, 72, 74))
    d.poly([(630, 446), (646, 450), (646, 1318), (630, 1322)], (66, 48, 52))
    d.poly([(400, 480), (600, 494), (600, 820), (400, 812)], (106, 82, 84))
    d.poly([(400, 870), (600, 876), (600, 1270), (400, 1286)], (106, 82, 84))
    d.rect((448, 560, 548, 620), (196, 168, 100), r=10)                   # number plate
    d.text((498, 591), sc.visual.get("number", "2B"), ("heavy", 40), (50, 36, 30))
    d.circ(604, 900, 12, (200, 176, 110))
    d.rect((380, 1342, 700, 1372), (70, 44, 56), r=6)                     # door mat
    d.rect((880, 560, 930, 640), (80, 84, 100), r=10)                     # sconce (off)
    base = down(img)
    glow(base, 40, 560, 420, DAY, 0.3)
    return {"base": base, "focus": (676, 880)}


def door2b_frame(st, sc, t, f):
    return st["base"].copy()


# ---------------------------------------------------------------- inside 2B
def living_setup(sc):
    rng = random.Random(6)
    img, d = canvas()
    d.grad((0, 0, W, 1300), (68, 74, 100), (46, 50, 72))
    for x in range(0, W, 64):
        d.rect((x, 0, x + 22, 1300), (255, 255, 255, 8))
    d.grad((0, 1300, W, H), (62, 52, 58), (22, 18, 26))
    d.rect((0, 1288, W, 1304), (44, 40, 56))
    d.ell((120, 1340, 960, 1560), (96, 44, 58))                           # rug
    d.rect((50, 280, 370, 860), (86, 90, 112), r=8)                       # window
    d.grad((70, 300, 350, 840), (206, 218, 236), (160, 176, 206))
    d.rect((206, 300, 214, 840), (86, 90, 112))
    d.rect((70, 566, 350, 574), (86, 90, 112))
    d.rect((30, 260, 110, 900), (118, 70, 78), r=20)                      # curtains
    d.rect((310, 260, 390, 900), (118, 70, 78), r=20)
    d.rect((470, 330, 590, 450), (60, 46, 40), r=6)                       # small frames on the wall
    d.rect((482, 342, 578, 438), (150, 150, 150))
    d.rect((620, 360, 720, 460), (60, 46, 40), r=6)
    d.rect((632, 372, 708, 448), (130, 130, 130))
    # armchair (empty)
    chair = (150, 96, 76)
    d.rect((110, 820, 470, 1230), (126, 80, 64), r=70)
    d.rect((100, 1090, 480, 1280), chair, r=44)
    d.rect((60, 990, 160, 1290), chair, r=46)
    d.rect((420, 990, 520, 1290), chair, r=46)
    d.rect((150, 1070, 430, 1130), (170, 112, 88), r=26)
    d.rect((100, 1270, 130, 1320), (40, 30, 34))
    d.rect((450, 1270, 480, 1320), (40, 30, 34))
    d.poly([(400, 990), (520, 990), (500, 1180), (430, 1160)], (190, 170, 120))   # knitted throw
    # TV on a stand
    d.rect((620, 1080, 1010, 1300), (58, 48, 60), r=10)
    d.rect((650, 1120, 980, 1130), (40, 34, 44))
    d.rect((640, 760, 990, 1060), (20, 20, 26), r=18)
    d.rect((800, 1060, 830, 1082), (20, 20, 26))
    # coffee table + mug
    d.rect((360, 1310, 860, 1350), (116, 86, 74), r=12)
    d.rect((390, 1350, 410, 1460), (80, 58, 52))
    d.rect((810, 1350, 830, 1460), (80, 58, 52))
    d.rect((560, 1230, 630, 1312), (232, 232, 240), r=12)
    d.ell((562, 1222, 628, 1244), (120, 72, 50))
    d.d.arc([v * SS for v in (614, 1250, 654, 1294)], -80, 80, fill=(232, 232, 240), width=8 * SS)
    base = down(img)
    glow(base, 210, 570, 300, DAY, 0.35)
    glow(base, 815, 910, 220, (200, 210, 230), 0.25)                     # TV light on the wall
    statics = []
    for k in range(6):
        a = np.random.default_rng(k).integers(40, 230, size=(260 // 3, 334 // 3), dtype=np.uint8)
        im = Image.fromarray(a, "L").resize((334, 260), Image.NEAREST).convert("RGB")
        statics.append(im)
    return {"base": base, "statics": statics, "focus": (560, 1000)}


def living_frame(st, sc, t, f):
    img = st["base"].copy()
    img.paste(st["statics"][(f // 2) % 6], (648, 776))
    d = ImageDraw.Draw(img, "RGBA")
    for k in range(3):                                                    # rising steam
        pts = []
        for i in range(24):
            y = 1214 - i * 9
            x = 595 + (k - 1) * 16 + 10 * math.sin(y * 0.045 + t * 3.2 + k * 2)
            pts.append((x, y))
        for i in range(len(pts) - 1):
            a = int(150 * (1 - i / len(pts)) * (0.7 + 0.3 * math.sin(t * 2 + k)))
            d.line([pts[i], pts[i + 1]], fill=(236, 240, 250, a), width=5)
    return img


# ---------------------------------------------------------------- old photo: seven floors
PHOTO_BOX = (260, 420, 820, 1180)
P_BASE, P_FH, P_X0, P_X1 = 1150, 90, 400, 660


def photo_setup(sc):
    v = sc.visual
    img, d = canvas()
    d.grad((0, 0, W, H), (62, 68, 92), (40, 44, 64))
    for x in range(0, W, 64):
        d.rect((x, 0, x + 22, H), (255, 255, 255, 8))
    d.rect((170, 330, 910, 1350), (56, 40, 34), r=10)                     # frame
    d.rect((196, 356, 884, 1324), (84, 62, 50), r=6)
    d.rect((220, 380, 860, 1300), (226, 222, 208))                        # mat
    # the photo itself, drawn in color then turned black-and-white
    ph, p = canvas()
    p.grad((0, 0, W, P_BASE), (214, 214, 214), (160, 160, 160))
    p.rect((0, P_BASE, W, H), (90, 90, 90))
    p.grad((P_X0, P_BASE - 7 * P_FH, P_X1, P_BASE), (130, 70, 60), (100, 54, 50))
    p.rect((P_X0 - 14, P_BASE - 7 * P_FH - 18, P_X1 + 14, P_BASE - 7 * P_FH + 4), (80, 50, 50))
    for fl in range(1, 8):
        ft = P_BASE - fl * P_FH
        p.rect((P_X0, ft + P_FH - 6, P_X1, ft + P_FH), (150, 90, 80))
        for cx in (P_X0 + 50, (P_X0 + P_X1) / 2, P_X1 - 50):
            if fl == 1 and cx == (P_X0 + P_X1) / 2:
                p.rect((cx - 22, ft + 26, cx + 22, ft + P_FH), (40, 30, 30))
                continue
            p.rect((cx - 24, ft + 18, cx + 24, ft + 62), (50, 54, 70))
    for tx in (310, 760):                                                 # lollipop trees
        p.rect((tx - 5, P_BASE - 90, tx + 5, P_BASE), (70, 50, 40))
        p.circ(tx, P_BASE - 110, 44, (70, 110, 70))
    photo = down(ph).crop(PHOTO_BOX).convert("L").convert("RGB")
    arr = np.asarray(photo, np.float32)
    yy, xx = np.mgrid[0:arr.shape[0], 0:arr.shape[1]]
    vg = 1 - 0.35 * (((xx / arr.shape[1] - 0.5) * 2) ** 2 + ((yy / arr.shape[0] - 0.5) * 2) ** 2) / 2
    photo = Image.fromarray((arr * vg[..., None]).clip(0, 255).astype(np.uint8))
    base = down(img)
    base.paste(photo, PHOTO_BOX[:2])
    bd = ImageDraw.Draw(base, "RGBA")
    bd.text((540, 1258), v.get("label", "MAPLE COURT · 1962"), font=bold(40), fill=(60, 56, 50), anchor="ms")
    bd.polygon([(260, 420), (420, 420), (260, 640)], fill=(255, 255, 255, 22))  # glass glare
    t_a = sc.cue(v.get("count_from"), 1.0) + 0.2
    t7 = sc.cue(v.get("seven"), sc.voice_end - 0.5)
    return {"base": base, "t_a": t_a, "t7": t7, "focus": (530, 640)}


def photo_frame(st, sc, t, f):
    img = st["base"].copy()
    t_a, t7 = st["t_a"], st["t7"]
    if t >= t7:                                                           # highlight the 7th floor
        k = t - t7
        top = P_BASE - 7 * P_FH
        a = 0.6 + 0.25 * math.sin(k * 6)
        glow(img, (P_X0 + P_X1) / 2, top + P_FH / 2, 150, RED, 0.7 * a)
        d = ImageDraw.Draw(img, "RGBA")
        d.rectangle((P_X0, top, P_X1, top + P_FH), fill=RED + (int(110 * a),), outline=RED, width=5)
    d = ImageDraw.Draw(img, "RGBA")
    for fl in range(1, 8):
        ta = t_a + (t7 - t_a) * (fl - 1) / 6
        if t >= ta:
            y = P_BASE - (fl - 0.5) * P_FH
            d.line([(P_X1 + 6, y), (P_X1 + 40, y)], fill=RED, width=4)
            d.text((P_X1 + 66, y), str(fl), font=heavy(46 if fl == 7 else 38), fill=RED, anchor="mm",
                   stroke_width=3, stroke_fill=(250, 246, 236))
    return img


# ---------------------------------------------------------------- Sam close-up, lit by the phone
def closeup_setup(sc):
    img, d = canvas()
    d.grad((0, 0, W, H), (30, 34, 52), (12, 14, 24))
    d.glow(120, 300, 260, DAY, 0.25)
    draw_sam(d, 540, 760, 2.9, pose="bust", look=(0, 0.7), wide=True)
    d.ell((300, 1210, 440, 1450), SKIN)                                   # hands
    d.ell((640, 1210, 780, 1450), SKIN)
    d.rect((390, 1180, 690, 1440), (18, 18, 26), r=36)                    # phone (back)
    d.rect((402, 1174, 678, 1186), (200, 215, 255), r=5)
    d.rect((420, 1206, 486, 1290), (34, 34, 46), r=16)
    d.circ(453, 1230, 12, (10, 10, 16))
    d.circ(453, 1264, 12, (10, 10, 16))
    d.ell((330, 1240, 420, 1290), (236, 196, 172))
    d.ell((660, 1240, 750, 1290), (236, 196, 172))
    base = down(img)
    glow(base, 540, 1180, 430, (120, 160, 255), 0.5)
    bright = base.copy()
    glow(bright, 540, 1000, 380, (150, 180, 255), 0.3)
    return {"base": base, "bright": bright, "focus": (540, 760)}


def closeup_frame(st, sc, t, f):
    a = 0.5 + 0.5 * math.sin(t * 22) if t < 1.2 else 0.6 + 0.2 * math.sin(t * 3)
    return Image.blend(st["base"], st["bright"], max(0, min(1, a)))


# ---------------------------------------------------------------- shadow in the hallway
DOORWAY = (250, 300, 830, 1480)


def shadow_draw(light):
    img, d = canvas()
    x0, y0, x1, y1 = DOORWAY
    k = 0.35 + 0.65 * light

    def c(col):
        return tuple(int(v * k) for v in col)
    d.grad((x0, y0, x1, 1120), c((100, 108, 132)), c((80, 86, 108)))      # opposite wall
    d.grad((x0, 1120, x1, y1), c((82, 84, 102)), c((56, 58, 74)))        # hallway floor
    d.rect((x0, 1108, x1, 1122), c((60, 62, 80)))
    d.rect((690, 560, 830, 1110), c((74, 62, 68)))                       # door across the hall
    d.circ(706, 850, 9, c((180, 160, 110)))
    base = down(img)
    # the shadow: lies across the floor from the left and climbs the far wall - nobody casting it
    m = Image.new("L", (W, H), 0)
    md = ImageDraw.Draw(m)
    md.polygon([(250, 1330), (250, 1478), (560, 1132), (512, 1120)], fill=255)      # legs
    md.polygon([(500, 1124), (586, 1134), (668, 868), (582, 846)], fill=255)        # body on the wall
    md.ellipse((556, 800, 712, 896), fill=255)                                      # shoulders
    md.polygon([(612, 806), (652, 806), (650, 770), (616, 770)], fill=255)          # neck
    md.ellipse((598, 676, 690, 790), fill=255)                                      # head
    md.polygon([(560, 860), (584, 856), (520, 1060), (500, 1050)], fill=255)        # arm
    m = m.filter(ImageFilter.GaussianBlur(5)).point(lambda v: int(v * 0.85))
    base.paste(Image.new("RGB", (W, H), (12, 12, 20)), (0, 0), m)
    # inside 2B: dark room framing the doorway
    frame, fd = canvas()
    fd.grad((0, 0, W, H), (24, 24, 36), (12, 12, 20))
    fd.rect((0, y1, W, H), (16, 14, 22))
    fd.rect((x0 - 26, y0 - 26, x1 + 26, y1), (44, 44, 60), r=6)
    fr = down(frame)
    mask = Image.new("L", (W, H), 255)
    ImageDraw.Draw(mask).rectangle(DOORWAY, fill=0)
    base.paste(fr, (0, 0), mask)
    d2 = ImageDraw.Draw(base, "RGBA")
    d2.polygon([(x1, y0), (x1 + 80, y0 - 50), (x1 + 80, y1 + 70), (x1, y1)], fill=(56, 42, 46))  # open door leaf
    d2.polygon([(x0, y1), (x1, y1), (x1 + 120, H), (x0 - 140, H)], fill=(120, 130, 160, int(26 * light)))
    return base


def shadow_setup(sc):
    fl = [x for x in sc.cfg.get("fx", []) if x[0] == "flicker"]
    return {"on": shadow_draw(1.0), "dim": shadow_draw(0.15),
            "wins": flicker_windows(sc.dur, fl[0][1]) if fl else [], "focus": (540, 1000)}


def shadow_frame(st, sc, t, f):
    lv = flicker_level(t, st["wins"])
    return st["on"].copy() if lv >= 1 else Image.blend(st["dim"], st["on"], lv)


# =====================================================================
#  PART 3 SCENE KINDS  (night again: navy / purple palette like Part 1)
# =====================================================================
def sam_arms(d, cx, cy, s=1.0, arms=None, lit=1.0, hand_r=24):
    """Sleeves + hands. arms = ((elbow_x, elbow_y, hand_x, hand_y) screen-left arm, same for screen-right),
    offsets in Sam units relative to the head centre."""
    def sc(c):
        return tuple(int(v * lit) for v in c)
    arms = arms or ((-130, 200, -126, 292), (130, 200, 126, 292))
    for sx, (ex, ey, hx, hy) in zip((-92, 92), arms):
        d.line([(cx + sx * s, cy + 112 * s), (cx + ex * s, cy + ey * s), (cx + hx * s, cy + hy * s)],
               sc(HOOD_D), 50 * s)
        d.circ(cx + hx * s, cy + hy * s, hand_r * s, sc(SKIN))


def sam_full(d, cx, cy, s=1.0, look=(1, 0), wide=False, legs=None, arms=None, lit=1.0):
    """Standing Sam: legs + the usual hoodie bust + arms. Feet touch the floor at cy + 575*s."""
    def sc(c):
        return tuple(int(v * lit) for v in c)
    legs = legs or ((-48, 440, -50, 560), (48, 440, 50, 560))
    for hx, (kx, ky, fx, fy) in zip((-45, 45), legs):
        d.line([(cx + hx * s, cy + 290 * s), (cx + kx * s, cy + ky * s), (cx + fx * s, cy + fy * s)], sc(PANTS), 58 * s)
        d.ell((cx + (fx - 40) * s, cy + (fy - 8) * s, cx + (fx + 44) * s, cy + (fy + 20) * s), sc((30, 26, 40)))
    draw_sam(d, cx, cy, s, pose="bust", look=look, lit=lit, wide=wide)
    sam_arms(d, cx, cy, s, arms, lit)


def sam_sprite(s=1.0, **kw):
    """Standing Sam as an RGBA sprite. Returns (sprite, (head_x, head_y)) in sprite pixels."""
    w, h = int(520 * s) + 20, int(780 * s) + 20
    cx, cy = w / 2, 160 * s + 10
    im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    sam_full(SD(im), cx, cy, s, **kw)
    return im.resize((w, h), Image.LANCZOS), (cx, cy)


def paste_sam(img, spr, x, foot_y, s):
    sp, (cx, cy) = spr
    img.paste(sp, (int(x - cx), int(foot_y - cy - 575 * s)), sp)


def overlay():
    im = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    return im, SD(im)


# ---------------------------------------------------------------- packing a bag
def packing_setup(sc):
    base = bedroom_draw("none", 1.0, False)
    ov, d = overlay()
    for x0, x1, y0, y1, col in ((560, 700, 1084, 1126, (150, 60, 70)), (590, 720, 1066, 1104, (70, 120, 160)),
                                (545, 650, 1060, 1092, (200, 180, 120))):           # clothes pile on the bed
        d.rect((x0, y0, x1, y1), col, r=16)
    d.rect((290, 940, 480, 1132), (60, 84, 140), r=46)                               # backpack
    d.rect((314, 1030, 456, 1110), (48, 68, 118), r=22)                              # front pocket
    d.rect((330, 1040, 440, 1046), YELLOW)                                           # zipper
    d.ell((300, 920, 470, 980), (20, 18, 36))                                        # open top
    d.poly([(330, 950), (360, 940), (352, 1010), (336, 1004)], (150, 60, 70))        # sleeve hanging out
    base.paste(down(ov), (0, 0), down(ov))
    reach = dict(s=1.0, look=(-1, 0.5), arms=((-190, 210, -250, 300), (130, 200, 126, 292)))
    stuff = dict(s=1.0, look=(-1, 0.3), arms=((-210, 150, -400, 130), (130, 200, 126, 292)))
    return {"base": base, "reach": sam_sprite(**reach), "stuff": sam_sprite(**stuff),
            "focus": (520, 1000)}


def packing_frame(st, sc, t, f):
    img = st["base"].copy()
    cyc = (t % 0.56) / 0.56
    grab = cyc < 0.45
    paste_sam(img, st["reach"] if grab else st["stuff"], 800, 1440, 1.0)
    if not grab:                                                          # shirt in Sam's hand going into the bag
        hx, hy = 800 - 400, 1440 - 575 + 130
        col = [(150, 60, 70), (70, 120, 160), (200, 180, 120)][int(t / 0.56) % 3]
        d = ImageDraw.Draw(img, "RGBA")
        d.rounded_rectangle((hx - 50, hy - 26, hx + 40, hy + 22), radius=12, fill=col)
        for k in range(3):                                                # hurry lines
            y = hy - 50 + k * 24
            d.line([(hx + 120, y), (hx + 190, y + 6)], fill=(255, 255, 255, 120), width=5)
    return img


# ---------------------------------------------------------------- elevator waiting on 7 (night)
def elevator3_setup(sc):
    img, d = canvas()
    d.grad((0, 0, W, H), (14, 12, 28), (30, 22, 46))
    d.rect((0, 1840, W, H), (20, 16, 30))
    d.rect((160, 830, 920, H), (64, 64, 84), r=12)
    d.grad((196, 866, 884, H), (92, 96, 122), (50, 52, 70))
    d.rect((536, 866, 544, H), (28, 28, 40))
    d.poly([(260, 900), (330, 900), (250, 1700), (220, 1700)], (255, 255, 255, 14))
    d.poly([(620, 900), (660, 900), (600, 1700), (580, 1700)], (255, 255, 255, 10))
    d.rect((322, 1060, 758, 1320), (255, 255, 255, 10))                  # clean patch where the sign was
    for tx, rot in ((330, 1), (690, -1)):                                 # torn tape left behind
        d.poly([(tx, 1050), (tx + 60, 1050 + 6 * rot), (tx + 56, 1078 + 6 * rot), (tx + 4, 1074)], (255, 244, 190, 120))
    d.rect((300, 360, 780, 740), (54, 54, 70), r=34)
    d.rect((322, 382, 758, 718), (6, 4, 8), r=24)
    d.rect((950, 1080, 1020, 1280), (54, 54, 70), r=12)
    d.circ(985, 1140, 20, (60, 60, 76))
    d.circ(985, 1220, 20, (120, 30, 40))                                  # "down" button lit
    base = down(img)
    return {"base": base, "t7": sc.cue(sc.visual.get("seven"), sc.voice_end - 0.5), "focus": (540, 560)}


def elevator3_frame(st, sc, t, f):
    img = st["base"].copy()
    k = t - st["t7"]
    hot = k >= 0
    strength = 0.55 + 0.08 * math.sin(t * 3) if not hot else 0.9 + 0.1 * math.sin(k * 20)
    glow(img, 560, 552, 230 if hot else 190, RED, strength)
    d = ImageDraw.Draw(img)
    if not (hot and k < 0.3 and int(k * 20) % 2):
        d.text((560, 552), "7", font=mono(300), fill=(255, 60, 80) if hot else RED, anchor="mm")
    return img


# ---------------------------------------------------------------- backing away to the stairwell
def backaway_setup(sc):
    img, d = canvas()
    d.grad((0, 0, W, 1500), (20, 18, 48), (38, 28, 70))
    d.grad((0, 1500, W, H), (30, 22, 50), (8, 7, 20))
    d.rect((0, 1490, W, 1506), (40, 30, 66))
    d.rect((30, 700, 470, 1500), (54, 54, 74), r=10)                      # elevator
    d.grad((56, 726, 444, 1500), (80, 84, 110), (44, 46, 64))
    d.rect((246, 726, 254, 1500), (24, 24, 36))
    d.rect((150, 500, 350, 640), (54, 54, 70), r=20)
    d.rect((164, 514, 336, 626), (6, 4, 8), r=14)
    d.glow(250, 570, 130, RED, 0.7)
    d.rect((690, 760, 1010, 1500), (46, 38, 66), r=6)                     # stairwell door
    d.rect((712, 782, 988, 1500), (70, 52, 70), r=4)
    d.rect((730, 1120, 970, 1142), (140, 140, 156), r=8)                  # push bar
    d.rect((716, 610, 984, 716), (12, 10, 20), r=14)                      # STAIRS sign
    d.d.rounded_rectangle(d.B((716, 610, 984, 716)), radius=28, outline=(200, 200, 220), width=6)
    d.text((850, 665), "STAIRS", ("heavy", 58), WHITE)
    base = down(img)
    ImageDraw.Draw(base).text((250, 572), "7", font=mono(110), fill=(255, 60, 80), anchor="mm")
    return {"base": base, "sam": sam_sprite(0.95, look=(-1, 0), wide=True,
                                             arms=((-150, 170, -170, 110), (130, 200, 126, 292))),
            "focus": (620, 1000)}


def backaway_frame(st, sc, t, f):
    img = st["base"].copy()
    p = min(1, t / max(1, sc.dur - 0.5))
    p = p * p * (3 - 2 * p)
    paste_sam(img, st["sam"], 450 + 330 * p, 1536 - 6 * abs(math.sin(t * 5)), 0.95)
    return img


# ---------------------------------------------------------------- frozen on the stairs: 6 becomes 7
def frozen_draw(num, hot):
    img, d = canvas()
    d.grad((0, 0, W, H), (30, 26, 60), (12, 10, 28))
    col = RED if hot else YELLOW
    if hot:
        d.glow(270, 560, 260, RED, 0.75)
    d.text((270, 250), "FLOOR", ("heavy", 60), col + (210,))
    d.text((270, 560), str(num), ("heavy", 440), col + (236,))
    d.line([(0, 1330), (W, 1040)], (10, 8, 20), 24)                       # handrail
    for x in (120, 420, 900):
        d.line([(x, 1330 - x * 290 / W), (x, H)], (10, 8, 20), 12)
    draw_sam(d, 670, 960, 2.0, pose="bust", look=(-1, -0.6), wide=True)
    return down(img)


def frozen_setup(sc):
    v = sc.visual
    puff = Image.new("RGBA", (260, 160), (0, 0, 0, 0))
    ImageDraw.Draw(puff).ellipse((40, 30, 220, 130), fill=(230, 236, 255, 120))
    puff = puff.filter(ImageFilter.GaussianBlur(18))
    return {"six": frozen_draw(6, False), "seven": frozen_draw(7, True), "puff": puff,
            "t0": sc.cue(v.get("start"), 1.0), "t1": sc.cue(v.get("done"), sc.voice_end - 0.3), "focus": (500, 760)}


def frozen_frame(st, sc, t, f):
    p = min(1, max(0, (t - st["t0"]) / max(0.2, st["t1"] - st["t0"])))
    img = Image.blend(st["six"], st["seven"], p * p * (3 - 2 * p))
    q = (t % 1.3) / 1.3                                                   # breathing fog from Sam's mouth
    if q < 0.8:
        k = q / 0.8
        sp = st["puff"].resize((int(260 * (0.4 + 0.9 * k)), int(160 * (0.4 + 0.9 * k))), Image.BILINEAR)
        sp = with_alpha(sp, math.sin(math.pi * min(1, k * 1.4)) * (1 - k * 0.6))
        x, y = 670 - 50 - 230 * k, 960 + 108 - 80 * k
        img.paste(sp, (int(x - sp.width / 2), int(y - sp.height / 2)), sp)
    return img


# ---------------------------------------------------------------- looking down the stairwell
def below_setup(sc):
    img, d = canvas((6, 5, 14))
    cx, cy = 540, 960
    rings = [(620 * 0.8 ** k, 1100 * 0.8 ** k) for k in range(13)]
    for k, (hw, hh) in enumerate(rings[:-1]):
        sh = 0.8 ** k
        d.rect((cx - hw, cy - hh, cx + hw, cy + hh), tuple(int(c * sh) for c in (58, 50, 96)))
        iw, ih = rings[k + 1]
        for j in range(1, 10):                                           # step edges on each flight
            a = j / 10
            y = cy - hh + 2 * hh * a
            d.line([(cx - hw, y), (cx - iw, cy - ih + 2 * ih * a)], tuple(int(c * sh) for c in (90, 80, 140)), 4 * sh + 1)
            d.line([(cx + hw, y), (cx + iw, cy - ih + 2 * ih * a)], tuple(int(c * sh) for c in (90, 80, 140)), 4 * sh + 1)
    d.rect((cx - rings[-1][0], cy - rings[-1][1], cx + rings[-1][0], cy + rings[-1][1]), (2, 2, 6))
    for k, (hw, hh) in enumerate(rings[1:], start=1):                    # handrails around the well
        sh = 0.8 ** k
        d.rect((cx - hw, cy - hh, cx + hw, cy + hh), None, outline=tuple(int(c * sh) for c in (150, 146, 180)),
               width=max(2, 14 * sh))
    # Sam's hands gripping the rail in the foreground
    d.rect((-20, 1680, W + 20, 1730), (40, 34, 62), r=20)
    for hx in (330, 750):
        d.rect((hx - 52, 1700, hx + 52, H + 40), HOOD_D, r=40)
        d.ell((hx - 56, 1650, hx + 56, 1740), SKIN)
        for k in range(3):
            d.line([(hx - 36 + k * 30, 1684), (hx - 36 + k * 30, 1716)], (190, 140, 120), 5)
    return {"base": down(img), "t_voice": sc.cue(sc.visual.get("voice"), sc.voice_end * 0.6), "focus": (540, 960)}


def below_frame(st, sc, t, f):
    img = st["base"].rotate(1.6 * math.sin(t * 0.9), resample=Image.BILINEAR, center=(540, 960))
    k = t - st["t_voice"]
    s = 0.12 + (0.22 * abs(math.sin(k * 3.2)) if k > 0 else 0)
    glow(img, 540, 960, 110, (190, 190, 230), s)
    return img


# ---------------------------------------------------------------- hands over mouth + heartbeat
def hush_setup(sc):
    v = sc.visual
    img, d = canvas()
    d.grad((0, 0, W, H), (28, 22, 54), (10, 8, 22))
    d.line([(0, 1360), (W, 1100)], (12, 10, 22), 24)
    s = 2.2
    draw_sam(d, 540, 900, s, pose="bust", look=(0, -0.25), wide=True)
    sam_arms(d, 540, 900, s, arms=((-150, 300, -24, 72), (150, 300, 24, 72)), hand_r=28)
    for side in (-1, 1):                                                  # finger lines
        for k in range(3):
            x = 540 + side * (24 + (k - 1) * 14) * s
            d.line([(x, 900 + 54 * s), (x, 900 + 88 * s)], (196, 150, 128), 3 * s)
    base = down(img)
    red = base.copy()
    glow(red, 540, 960, 760, RED, 0.45)
    beat = [x[1] for x in sc.cfg.get("fx", []) if x[0] == "heartbeat"]
    big = colored_glow(render_markup(v["big"], 118, 980, stroke=12), RED, 24, 0.7)
    return {"base": base, "red": red, "beat": beat[0] if beat else 0.8, "big": big,
            "t_big": sc.cue(v.get("big_at"), 1.5), "focus": (540, 900)}


def hush_frame(st, sc, t, f):
    q = (t - 0.1) % st["beat"]
    env = math.exp(-q / 0.09) + 0.7 * (math.exp(-(q - 0.2) / 0.09) if q >= 0.2 else 0)
    img = Image.blend(st["base"], st["red"], max(0, min(1, env * 0.9)))
    paste_pop(img, st["big"], W / 2, 390, f - int(round(st["t_big"] * FPS)))
    return img


# ---------------------------------------------------------------- running down to the LOBBY door
STEP_W, STEP_H, STAIR_Y0, LAND_X = 64, 70, 760, 640
LOBBY = (800, 920, 1020, 1460)


def run_setup(sc):
    img, d = canvas()
    d.grad((0, 0, W, H), (26, 22, 56), (16, 14, 34))
    pts = [(0, STAIR_Y0)]
    x, y = 0, STAIR_Y0
    for i in range(10):
        pts += [(x + STEP_W, y), (x + STEP_W, y + STEP_H)]
        x, y = x + STEP_W, y + STEP_H
    pts += [(W, y), (W, H), (0, H)]
    d.poly(pts, (30, 26, 54))
    x, y = 0, STAIR_Y0
    for i in range(10):
        d.rect((x, y, x + STEP_W, y + 7), (74, 66, 116))
        x, y = x + STEP_W, y + STEP_H
    d.rect((LAND_X, 1460, W, 1468), (74, 66, 116))
    d.line([(0, 620), (LAND_X, 1320), (LAND_X + 70, 1320)], (10, 8, 20), 16)          # handrail
    for i in range(1, 10, 2):
        x = i * STEP_W + 32
        d.line([(x, 620 + x * 700 / LAND_X), (x, STAIR_Y0 + (i + 1) * STEP_H - 4)], (10, 8, 20), 8)
    x0, y0, x1, y1 = LOBBY
    d.rect((x0 - 22, y0 - 22, x1 + 22, y1), (44, 36, 66), r=6)
    d.rect((x0 - 10, 772, x1 + 10, 872), (12, 10, 20), r=14)                           # LOBBY sign
    d.d.rounded_rectangle(d.B((x0 - 10, 772, x1 + 10, 872)), radius=28, outline=(200, 200, 220), width=6)
    d.text(((x0 + x1) / 2, 824), "LOBBY", ("heavy", 56), WHITE)
    d.rect((140, 140, 220, 200), (70, 66, 90), r=10)                                  # caged wall lamp
    d.circ(180, 170, 22, (255, 226, 170))
    d.glow(180, 170, 150, (255, 214, 150), 0.3)
    run_a = dict(look=(1, 0.3), wide=True, legs=((-20, 420, 70, 540), (30, 440, -110, 500)),
                 arms=((-160, 190, -200, 120), (140, 190, 210, 240)))
    run_b = dict(look=(1, 0.3), wide=True, legs=((-40, 440, -100, 510), (10, 420, 90, 540)),
                 arms=((-140, 200, -150, 280), (150, 170, 220, 110)))
    push = dict(look=(1, 0), wide=True, arms=((100, 180, 190, 170), (140, 170, 230, 150)))
    s = 0.62
    return {"base": down(img), "a": sam_sprite(s, **run_a), "b": sam_sprite(s, **run_b),
            "push": sam_sprite(s, **push), "s": s,
            "t_push": sc.cue(sc.visual.get("push"), sc.voice_end * 0.6), "focus": (700, 1150)}


def run_frame(st, sc, t, f):
    img = st["base"].copy()
    tp = st["t_push"]
    x0, y0, x1, y1 = LOBBY
    p = min(1, max(0, (t - tp) / 0.45))                                   # door swings open
    if p > 0:
        th = math.radians(75 * (p * p * (3 - 2 * p)))
        xl = x1 - (x1 - x0) * math.cos(th)
        dy = 40 * math.sin(th)
        d = ImageDraw.Draw(img, "RGBA")
        d.rectangle((x0, y0, x1, y1), fill=(255, 214, 160))
        glow(img, (x0 + x1) / 2, (y0 + y1) / 2, 200, LAMP, 0.5 * p)
        d = ImageDraw.Draw(img, "RGBA")
        d.polygon([(xl, y0 + dy), (x1, y0), (x1, y1), (xl, y1 - dy)], fill=(70, 52, 70))
        d.polygon([(x0, y1), (xl, y1), (xl - 140 * p, H), (x0 - 260 * p, H)], fill=(255, 214, 160, int(50 * p)))
    else:
        d = ImageDraw.Draw(img, "RGBA")
        d.rectangle((x0, y0, x1, y1), fill=(70, 52, 70))
        d.rectangle((x0 + 20, 1160, x1 - 20, 1182), fill=(140, 140, 156))
    s = st["s"]
    t_start, t_end = 0.15, max(0.6, tp - 0.15)
    k = min(1, max(0, (t - t_start) / (t_end - t_start)))
    x = 70 + (LAND_X + 70 - 70) * k
    foot = STAIR_Y0 + min(x, LAND_X) * STEP_H / STEP_W if x < LAND_X else 1460
    foot = min(foot, 1460)
    if k < 1:
        spr = st["a"] if int(t / 0.12) % 2 == 0 else st["b"]
        sp, (cx, cy) = spr
        sp = sp.rotate(-10, resample=Image.BICUBIC, center=(cx, cy + 575 * s))
        img.paste(sp, (int(x - cx), int(foot - cy - 575 * s - 10 * abs(math.sin(t * 26)))), sp)
        d = ImageDraw.Draw(img, "RGBA")                                   # motion lines
        ang = math.atan2(STEP_H, STEP_W)
        for j, (oy, ln) in enumerate(((-260, 170), (-190, 230), (-120, 150), (-330, 120))):
            bx, by = x - 120, foot + oy
            d.line([(bx - ln * math.cos(ang), by - ln * math.sin(ang)), (bx, by)], fill=(255, 255, 255, 120), width=6)
    else:
        paste_sam(img, st["push"], LAND_X + 80, 1462, s)
    return img


# ---------------------------------------------------------------- not the lobby: Sam's own floor
WF_DOOR = (150, 250, 930, 1560)


def wrongfloor_setup(sc):
    hall, h = canvas()
    x0, y0, x1, y1 = WF_DOOR
    e0, f0, e1, f1 = 360, 560, 720, 1130
    h.poly([(x0, y0), (x1, y0), (e1, f0), (e0, f0)], (26, 22, 50))                      # ceiling
    h.poly([(x0, y0), (e0, f0), (e0, f1), (x0, y1)], (50, 40, 84))                     # left wall
    h.poly([(x1, y0), (e1, f0), (e1, f1), (x1, y1)], (42, 34, 74))                     # right wall
    h.poly([(x0, y1), (e0, f1), (e1, f1), (x1, y1)], (30, 24, 48))                     # floor
    h.poly([(lerp(x0, x1, 0.3), y1), (lerp(e0, e1, 0.36), f1), (lerp(e0, e1, 0.64), f1), (lerp(x0, x1, 0.7), y1)],
           (88, 30, 44))                                                                # runner
    for fa in (0.2, 0.58):                                                              # side doors
        for side in (0, 1):
            xa, xb = (lerp(x0, e0, fa), lerp(x0, e0, fa + 0.16)) if side == 0 else \
                (lerp(x1, e1, fa), lerp(x1, e1, fa + 0.16))
            ta, ba = lerp(y0, f0, fa), lerp(y1, f1, fa)
            tb, bb = lerp(y0, f0, fa + 0.16), lerp(y1, f1, fa + 0.16)
            h.poly([(xa, lerp(ta, ba, 0.26)), (xb, lerp(tb, bb, 0.26)), (xb, bb), (xa, ba)], (60, 44, 66))
    h.rect((e0, f0, e1, f1), (58, 46, 90))                                              # end wall
    h.rect((460, 700, 620, 1130), (82, 56, 74), r=4)                                    # door 4A
    h.rect((474, 716, 606, 900), (72, 48, 66), r=6)
    h.rect((474, 930, 606, 1110), (72, 48, 66), r=6)
    h.rect((498, 752, 582, 812), (196, 168, 100), r=8)
    h.text((540, 783), "4A", ("heavy", 40), (50, 36, 30))
    h.circ(600, 940, 9, (210, 176, 110))
    h.rect((460, 1122, 620, 1132), (255, 214, 150))                                     # lamp light under it
    h.poly([(460, 1132), (620, 1132), (700, 1260), (380, 1260)], (255, 190, 110, 50))
    for k, (cx_, cy_) in enumerate(((540, 330), (540, 470))):                           # ceiling lights (dim)
        h.ell((cx_ - 60 + k * 20, cy_ - 12, cx_ + 60 - k * 20, cy_ + 12), (150, 140, 120))
    hall_img = down(hall)
    glow(hall_img, 540, 1130, 140, LAMP, 0.6)
    frame, fd = canvas()
    fd.grad((0, 0, W, H), (16, 14, 30), (6, 5, 14))
    fd.rect((x0 - 30, y0 - 30, x1 + 30, y1), (40, 34, 60), r=6)
    fr = down(frame)
    mask = Image.new("L", (W, H), 255)
    ImageDraw.Draw(mask).rectangle(WF_DOOR, fill=0)
    hall_img.paste(fr, (0, 0), mask)
    d = ImageDraw.Draw(hall_img, "RGBA")
    d.polygon([(x0, y0), (x0 - 110, y0 - 60), (x0 - 110, y1 + 80), (x0, y1)], fill=(70, 52, 70))   # door leaf
    d.polygon([(x0, y1), (x1, y1), (x1 + 120, H), (x0 - 140, H)], fill=(255, 200, 140, 18))
    return {"base": hall_img, "focus": (540, 900)}


def wrongfloor_frame(st, sc, t, f):
    return st["base"].copy()


# ---------------------------------------------------------------- looking up: the door on 7
UP_DOOR = (400, 380, 680, 770)


def upstairs_setup(sc):
    img, d = canvas()
    d.grad((0, 0, W, H), (14, 12, 30), (26, 20, 50))
    x0, y0, x1, y1 = UP_DOOR
    d.poly([(0, 0), (x0 - 60, y0 - 60), (x0 - 60, y1), (0, H)], (30, 24, 58))           # left wall
    d.poly([(W, 0), (x1 + 60, y0 - 60), (x1 + 60, y1), (W, H)], (24, 20, 48))           # right wall
    d.rect((x0 - 60, y0 - 60, x1 + 60, y1), (36, 28, 64))                               # top landing wall
    n = 12
    ys = [y1 + (H + 60 - y1) * (k / n) ** 1.5 for k in range(n + 1)]
    for k in range(n):
        a, b = ys[k], ys[k + 1]
        wl = lerp(x0 - 60, -40, (k + 1) / n)
        wr = lerp(x1 + 60, W + 40, (k + 1) / n)
        wl0 = lerp(x0 - 60, -40, k / n)
        wr0 = lerp(x1 + 60, W + 40, k / n)
        m = a + (b - a) * 0.3
        d.poly([(wl0, a), (wr0, a), (wr, m), (wl, m)], (44, 38, 76))                     # tread
        d.poly([(wl, m), (wr, m), (wr, b), (wl, b)], (24, 20, 44))                       # riser
    for side in (-1, 1):                                                                # handrails
        xa = x0 - 60 if side < 0 else x1 + 60
        xb = 60 if side < 0 else W - 60
        d.line([(xa, y1 - 140), (xb, H - 260)], (10, 8, 20), 18)
    d.rect((x0 - 16, y0 - 16, x1 + 16, y1), (30, 20, 34), r=4)                          # the door nobody has seen
    d.rect((x0, y0, x1, y1), (46, 26, 40))
    d.rect((x0 + 24, y0 + 30, x1 - 24, y0 + 170), (40, 22, 34), r=6)
    d.rect((x0 + 24, y0 + 200, x1 - 24, y1 - 24), (40, 22, 34), r=6)
    d.circ(x1 - 34, 600, 9, (170, 140, 90))
    d.rect((180, 380, 320, 560), (20, 6, 12), r=12)                                     # floor sign 7
    d.d.rounded_rectangle(d.B((180, 380, 320, 560)), radius=24, outline=RED, width=6)
    d.glow(250, 470, 120, RED, 0.6)
    d.text((250, 476), "7", ("heavy", 130), (255, 70, 90))
    d.poly([(x0, y1), (x1, y1), (x1 + 120, y1 + 260), (x0 - 120, y1 + 260)], RED + (70,))   # red light on the steps
    d.glow((x0 + x1) / 2, y1 + 40, 200, RED, 0.5)
    return {"base": down(img), "focus": ((x0 + x1) / 2, (y0 + y1) / 2 + 60)}


def upstairs_frame(st, sc, t, f):
    img = st["base"].copy()
    x0, y0, x1, y1 = UP_DOOR
    d = ImageDraw.Draw(img)
    d.rectangle((x0, y1 - 10, x1, y1), fill=(255, 80, 100))                             # red gap under the door
    sx = 480 + 70 * math.sin(t * 1.1) + 20 * math.sin(t * 2.7)                          # something pacing behind it
    d.rectangle((sx, y1 - 10, sx + 34, y1), fill=(16, 4, 10))
    d.rectangle((sx + 50, y1 - 10, sx + 84, y1), fill=(16, 4, 10))
    return img


# =====================================================================
#  PIPELINE
# =====================================================================
KINDS = {  # setup, frame, zoom_end
    "exterior": (exterior_setup, exterior_frame, 1.10),
    "chat": (chat_setup, chat_frame, 1.04),
    "cutaway": (cutaway_setup, cutaway_frame, 1.04),
    "rule": (rule_setup, rule_frame, 1.06),
    "elevator": (elevator_setup, elevator_frame, 1.10),
    "bedroom": (bedroom_setup, bedroom_frame, 1.07),
    "peephole": (peephole_setup, peephole_frame, 1.08),
    "choice": (choice_setup, choice_frame, 1.03),
    "neon": (neon_setup, neon_frame, 1.03),
    "title": (title_setup, title_frame, 1.04),
    "aptdoor": (aptdoor_setup, aptdoor_frame, 1.06),
    "elevator2": (elevator2_setup, elevator2_frame, 1.10),
    "stairs": (stairs_setup, stairs_frame, 1.04),
    "door2b": (door2b_setup, door2b_frame, 1.24),
    "living": (living_setup, living_frame, 1.07),
    "photo": (photo_setup, photo_frame, 1.20),
    "closeup": (closeup_setup, closeup_frame, 1.08),
    "shadow": (shadow_setup, shadow_frame, 1.07),
    "packing": (packing_setup, packing_frame, 1.07),
    "elevator3": (elevator3_setup, elevator3_frame, 1.10),
    "backaway": (backaway_setup, backaway_frame, 1.05),
    "frozen": (frozen_setup, frozen_frame, 1.08),
    "below": (below_setup, below_frame, 1.12),
    "hush": (hush_setup, hush_frame, 1.06),
    "run": (run_setup, run_frame, 1.05),
    "wrongfloor": (wrongfloor_setup, wrongfloor_frame, 1.16),
    "upstairs": (upstairs_setup, upstairs_frame, 1.24),
}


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


def draw_hud(img, clock, secs_left, frac, blink, label=COUNTDOWN_LABEL, alarm=None):
    key = (clock, label)
    if key not in _HUD:
        layer = Image.new("RGBA", (W, 230), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        d.text((56, 122), clock, font=heavy(72), fill=WHITE, anchor="ls", stroke_width=4, stroke_fill=BLACK)
        tracked(d, 0, 168, APT, bold(30), (205, 205, 228), 4, anchor_left=60)
        tw = sum(bold(26).getlength(c) for c in label) + 3 * (len(label) - 1)
        tracked(d, 0, 74, label, bold(26), RED, 3, anchor_left=1028 - tw)
        _HUD[key] = layer
    hh, rem = divmod(max(0, secs_left), 3600)
    mm, ss = divmod(rem, 60)
    txt = f"{hh:02d}:{mm:02d}:{ss:02d}"
    f = mono(58)
    col = RED
    if alarm is not None:                       # countdown hit zero: digits flash red
        on = int(alarm * 5) % 2 == 0
        col = (255, 70, 90) if on else (100, 14, 26)
        if on:
            glow(img, 1028 - f.getlength(txt) / 2, 116, 150, RED, 0.75)
    layer = _HUD[key]
    img.paste(layer, (0, 0), layer)
    d = ImageDraw.Draw(img)
    d.text((1028, 136), txt, font=f, fill=col, anchor="rs", stroke_width=3, stroke_fill=(30, 0, 6))
    if blink:
        d.ellipse((1028 - f.getlength(txt) - 30, 106, 1028 - f.getlength(txt) - 14, 122), fill=RED)
    bx0, bx1, by = 1028 - 270, 1028, 154
    d.rectangle((bx0, by, bx1, by + 5), fill=(90, 16, 28))
    d.rectangle((bx0, by, bx0 + (bx1 - bx0) * frac, by + 5), fill=RED)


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
    """Resolve fx into absolute-in-scene events: (time, type, arg)."""
    ev = []
    for item in sc.cfg.get("fx", []):
        typ, spec = item[0], item[1]
        if typ in ("flicker", "steps", "heartbeat"):
            ev.append((0, typ, spec))
        else:
            ev.append((sc.cue(spec), typ, None))
    if sc.visual["kind"] == "chat":
        for m in sc.visual.get("msgs", []):
            if m["type"] != "typing":
                ev.append((sc.cue(m.get("at"), 0.2), "softbuzz" if m.get("sound") == "buzz" else "blip", None))
    return ev


def render(scenes, write_frame=None, preview_only=False):
    vignette = make_vignette()
    black = Image.new("RGB", (W, H), BLACK)
    total = sum(s.n for s in scenes)
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    gf = 0
    sun_g0 = None
    for sc in scenes:
        setup, framefn, z1 = KINDS[sc.visual["kind"]]
        st = setup(sc)
        caps = sc.captions()
        cap_sprites = {}
        shakes = [(t, typ) for t, typ, _ in scene_events(sc) if typ in ("hit", "shake", "knock", "flash")]
        prev = sc.cfg.get("preview")
        pt = sc.cue(prev) if prev is not None else sc.dur * 0.82
        pf = min(sc.n - 1, max(0, int(pt * FPS)))
        frames = [pf] if preview_only else range(sc.n)
        for f in frames:
            t = f / FPS
            img = framefn(st, sc, t, f)
            img = kenburns(img, f / max(1, sc.n - 1), z1, st.get("focus", (W / 2, H / 2)))
            img = Image.composite(black, img, vignette)
            cur = None
            for ci, (ct, txt) in enumerate(caps):
                if t >= ct:
                    cur = ci
            if cur is not None:
                ct, txt = caps[cur]
                if cur not in cap_sprites:
                    if txt.startswith("\x01"):                # a voice from somewhere else: white italics
                        cap_sprites[cur] = render_markup(txt[1:], 100, 980, stroke=13, font_fn=italic)
                    else:
                        cap_sprites[cur] = render_markup(txt, 104, 980, stroke=13)
                paste_pop(img, cap_sprites[cur], W / 2, CAPTION_Y, f - int(round(ct * FPS)))
            if sc.cfg.get("hud", True):
                g = gf + f
                if sc.cfg.get("nightfall_zero") is not None:      # NIGHTFALL IN ... 00:00:00, flashing
                    z = sc.cue(sc.cfg["nightfall_zero"])
                    al = t - z if t >= z else None
                    draw_hud(img, sc.cfg["clock"], max(0, math.ceil(z - t - 1e-6)), 0 if al is not None else (z - t) % 1,
                             al is None and (g // 15) % 2 == 0, NIGHTFALL_LABEL, al)
                else:                                              # SUNRISE IN 12:15:00 counting down
                    if sun_g0 is None:
                        sun_g0 = gf
                    gg = g - sun_g0
                    draw_hud(img, sc.cfg["clock"], SUNRISE_START - gg // FPS, 1 - (gg % FPS) / FPS, (gg // 15) % 2 == 0)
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
            fo = sc.cfg.get("fade_out", 1.0 if sc is scenes[-1] else 0)
            if fo and t > sc.dur - fo:
                img = Image.blend(img, black, min(1, (t - (sc.dur - fo)) / fo + 1 / FPS))
            if f == pf:
                img.save(os.path.join(PREVIEW_DIR, f"scene_{sc.idx + 1:02d}_{sc.visual['kind']}.png"))
            if write_frame:
                write_frame(img)
        gf += sc.n
        print(f"  rendered scene {sc.idx + 1}/{len(scenes)}", flush=True)
    return total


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

    # ---- drone
    lfo = 0.6 + 0.4 * np.sin(2 * np.pi * 0.11 * t)
    drone = (np.sin(2 * np.pi * 43.65 * t) + 0.6 * np.sin(2 * np.pi * 65.4 * t + 1)
             + 0.3 * np.sin(2 * np.pi * 87.3 * t) + 0.18 * np.sin(2 * np.pi * 130.8 * t * (1 + 0.002 * np.sin(t * 0.5))))
    noise = lowpass(rng.standard_normal(N).astype(np.float32), 80) * 3.5
    dr = (0.5 * drone * lfo + 0.35 * noise)
    end_sc = scenes[-1]
    fo = end_sc.cfg.get("fade_out", 1.0)
    dr *= np.minimum(1, t / 2.0) * np.clip((end_sc.start + end_sc.dur - t) / fo, 0, 1)
    out += 0.11 * dr / max(1e-6, np.abs(dr).max())

    def add(sig, at, gain=1.0):
        i = int(at * SR)
        j = min(N, i + len(sig))
        if 0 <= i < N:
            sfx[i:j] += gain * sig[: j - i]

    def tt(d):
        return np.arange(int(d * SR)) / SR

    def buzz():
        x = tt(0.45)
        s = np.sign(np.sin(2 * np.pi * 160 * x)) * 0.5 + np.sin(2 * np.pi * 320 * x) * 0.3
        gate = (np.sin(2 * np.pi * 6 * x) > -0.2).astype(float)
        return s * gate * np.minimum(1, x / 0.02) * np.minimum(1, (0.45 - x) / 0.04)

    def knock():
        x = tt(0.4)
        th = (np.sin(2 * np.pi * 82 * x) + 0.5 * np.sin(2 * np.pi * 165 * x)) * np.exp(-x * 20)
        cl = lowpass(rng.standard_normal(len(x)), 6) * np.exp(-x * 80)
        return th + 0.6 * cl

    def ding():
        x = tt(2.2)
        s = (np.sin(2 * np.pi * 1318.5 * x) + 0.45 * np.sin(2 * np.pi * 2637 * x) * np.exp(-x * 3)
             + 0.25 * np.sin(2 * np.pi * 3955 * x) * np.exp(-x * 6))
        return s * np.exp(-x * 2.2) * np.minimum(1, x / 0.004)

    def boom():
        x = tt(2.4)
        s = np.sin(2 * np.pi * (52 - 18 * x) * x) * np.exp(-x * 1.8)
        s += 0.5 * lowpass(rng.standard_normal(len(x)), 40) * 4 * np.exp(-x * 3)
        hit = lowpass(rng.standard_normal(len(x)), 3) * np.exp(-x * 40)
        return s + 0.5 * hit

    def step(k):
        x = tt(0.2)
        th = np.sin(2 * np.pi * (78 if k % 2 else 92) * x) * np.exp(-x * 30)
        return th + 0.35 * lowpass(rng.standard_normal(len(x)), 5) * np.exp(-x * 70)

    def blip():
        x = tt(0.16)
        return (np.sin(2 * np.pi * 880 * x) * (x < 0.07) + np.sin(2 * np.pi * 1320 * x) * (x >= 0.07)) * np.exp(-x * 18)

    def flick(length, lvl):
        x = tt(length)
        hum = np.sign(np.sin(2 * np.pi * 120 * x)) * 0.4 + np.sin(2 * np.pi * 240 * x) * 0.3
        crack = rng.standard_normal(len(x)) * 0.5
        return (hum + crack) * (1.2 - lvl) * np.minimum(1, x / 0.005)

    def alarm():
        x = tt(1.0)
        s = (np.sign(np.sin(2 * np.pi * 740 * x)) * 0.5 + 0.4 * np.sin(2 * np.pi * 1480 * x)) * ((x % 0.25) < 0.15)
        return s * np.exp(-x * 1.4)

    def heartbeat():
        x = tt(0.5)
        a = np.sin(2 * np.pi * 55 * x) * np.exp(-x * 26)
        x2 = np.maximum(0, x - 0.2)
        b = 0.75 * np.sin(2 * np.pi * 48 * x2) * np.exp(-x2 * 26) * (x >= 0.2)
        return (a + b) * np.minimum(1, x / 0.004)

    def creak():
        x = tt(1.7)
        fr = 105 + 35 * np.sin(2 * np.pi * 0.6 * x) + 12 * np.sin(2 * np.pi * 3.1 * x)
        ph = np.cumsum(fr) / SR
        saw = (ph % 1) * 2 - 1
        stick = 0.45 + 0.55 * (np.sin(2 * np.pi * 17 * x) > 0.2)
        env = np.minimum(1, x / 0.12) * np.minimum(1, (1.7 - x) / 0.4)
        return lowpass(saw * stick, 3) * env

    for sc in scenes:
        for ts, typ, arg in scene_events(sc):
            at = sc.start + ts
            if typ == "buzz":
                add(buzz(), at, 0.10)
            elif typ == "knock":
                add(knock(), at, 0.75)
            elif typ == "ding":
                add(ding(), at, 0.16)
            elif typ in ("boom", "hit"):
                add(boom(), at, 0.55)
            elif typ == "softbuzz":
                add(buzz()[: int(0.3 * SR)] * np.linspace(1, 0.2, int(0.3 * SR)), at, 0.07)
            elif typ == "blip":
                add(blip(), at, 0.06)
            elif typ == "steps":
                for k, ts2 in enumerate(np.arange(0.12, sc.dur - 0.2, arg)):
                    add(step(k), sc.start + ts2, 0.3)
            elif typ == "flicker":
                for a, b, lv in flicker_windows(sc.dur, arg):
                    add(flick(b - a, lv), sc.start + a, 0.05)
            elif typ == "heartbeat":
                for ts2 in np.arange(0.1, sc.dur - 0.3, arg):
                    add(heartbeat(), sc.start + ts2, 0.8)
            elif typ == "alarm":
                add(alarm(), at, 0.07)
            elif typ == "creak":
                add(creak(), at, 0.22)
        v = sc.voice * 0.95
        if sc.cfg.get("echo_from") is not None:          # the voice from below echoes up the stairwell
            i0 = max(0, int((sc.cue(sc.cfg["echo_from"]) - 0.08) * SR))
            part = np.zeros(len(v), np.float32)
            part[i0:] = lowpass(v[i0:], 5)
            v = np.concatenate([v, np.zeros(int(1.2 * SR), np.float32)])
            v[i0:i0 + len(part) - i0] -= 0.35 * (v[i0:i0 + len(part) - i0] - part[i0:])   # a little muffled
            for dly, gn in ((0.17, 0.42), (0.34, 0.26), (0.53, 0.15), (0.75, 0.08)):
                k = int(dly * SR)
                v[k:k + len(part)] += gn * part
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
    print(f"Done -> {OUTPUT}  (previews in {PREVIEW_DIR}/)")


if __name__ == "__main__":
    main()
