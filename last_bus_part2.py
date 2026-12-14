#!/usr/bin/env python3
"""
last_bus_part2.py - "Last Bus" horror series, PART 2, drawn entirely with code (same engine as "Night Shift").

    python3 last_bus_part2.py             # full render -> last_bus_part2.mp4
    python3 last_bus_part2.py --previews  # one PNG per scene in previews_last_bus_part2/ (fast check)

Pillow draws every frame, numpy synthesizes the rain, engine, drone + sound effects,
edge-tts reads the narration (falls back to the system voice offline),
ffmpeg encodes and muxes.

To make Parts 2-4: copy this file, edit OUTPUT / PREVIEW_DIR and the STORY list below, then rerun.
  - Mark each line's tone ("calm" / "tense" / "scare") and reveal=0.2-0.5 before big reveals.
  - who=WOMAN / who=DRIVER speaks with their voice (captions pale blue / yellow).
  - Scene kinds (visual=dict(kind=...)) are listed in KINDS near the bottom; each takes the cues shown in STORY.
  - Characters are pasted through a Rig (breathing, blinks, head tilts, shaking hands when scared=True);
    the five passengers are drawn without one - they never move and never blink.
  - Put ("heartbeat", start, end) on the scariest scene, ending on its "hit".
"""
import asyncio
import hashlib
import io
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
OUTPUT = "last_bus_part2.mp4"
PREVIEW_DIR = "previews_last_bus_part2"
STORE = "ROUTE 9"                           # small label under the clock
COUNTDOWN_LABEL = "LAST STOP IN"
SHIFT_START = 26 * 60                       # "00:26:00", ticks every real second
VOICE = "en-US-ChristopherNeural"           # narrator (Jordan)
RATE = "-8%"
PITCH = "+0Hz"
VOICES = {                                  # who=...: (voice, rate, pitch, fallback voice)
    "woman": ("en-US-JennyNeural", "-15%", "-6Hz", None),
    "driver": ("en-US-DavisNeural", "-20%", "-10Hz", "en-US-GuyNeural"),  # Davis was removed from edge-tts
    "riley": ("en-US-EmmaNeural", "-5%", "+0Hz", None),
}
VOICE_FX = {                                # ffmpeg filter per voice
    "riley": "highpass=f=320,lowpass=f=3300,acompressor=threshold=0.1:ratio=4,"
             "aecho=0.8:0.5:35:0.12,volume=1.7",                       # slight old-radio sound
}
CAPTION_COLORS = {"woman": (176, 214, 255), "driver": (255, 210, 63), "riley": (124, 252, 154)}  # #7CFC9A
PAUSE_AFTER_LINE = 0.1                     # silence after each narration line

# Delivery per line (narrator): tone="calm" (default) | "tense" | "scare".  [whisper] anywhere in "say" = whisper.
TONES = {"calm": ("-5%", "+0Hz"), "tense": ("-15%", "-3Hz"), "scare": ("-20%", "-5Hz")}
TENSE_PAUSE = 0.3                           # tense lines: silence before the last word
BREATH = 0.32                               # scare lines: a short breath in before the line (+ small gap)
WHISPER_GAIN = 0.5
MUSIC_LEVEL = 0.06                          # very quiet pulsing tension bed under everything (0 = off)
MUSIC_BPM = 84

# Narration notes:
#   <0.08> inside "say" = pause in the voice (seconds).   hl = words to highlight: "y" yellow, "r" red.
#   extra  = seconds added after the line.   lead = seconds of silence before the voice.
#   echo=True = soft echo on the voice.
#   Cues ("at", fx times) can be: seconds (1.2), a spoken word ("map"), a word plus offset ("map+0.3"),
#   "word#2" (2nd time it's said), or "end+0.3" (after the voice ends).
#   fx: boom, hit (shake + red flash + boom), shake, flash, hiss (bus doors), brakes, jerk (bus lurches),
#       enginedie, enginestart, tap (knuckles on glass), clunk (lights out), drips, whoosh,
#       ("heartbeat", start, end) - start/end may be "heartbeat_start"/"heartbeat_stop" events across scenes.
#   rain / engine / hum / drone = sound levels for the scene (0-1); "engine_from": cue where the scene's
#       engine level starts (before it, the previous scene's level continues).
#   hud=False hides the clock + countdown.  zoom = how far the slow zoom goes.
#   kind="cut": a=dict(first visual), b=dict(second visual), at=cue where it cuts.
#   RECAP: the first scene is a 1 s glitchy flash of the previous part's last frame
#       (visual kind="recap", video=previous part's mp4, at=time of that frame in seconds).
WOMAN = "woman"
DRIVER = "driver"
RILEY = "riley"
RULES = ["1. DON'T LOOK OUT THE BACK WINDOW.",
         "2. NEVER GIVE ANYONE YOUR SEAT.",
         "3. IF WE STOP AT A STATION THAT ISN'T ON THE MAP, STAY SEATED."]
STOPS = ["MAPLE AVE", "HILL ST", "LIBRARY", "OAK PARK"]
NEW_STOP = "HOLLOW LANE"

STORY = [
    # RECAP: 1 s glitchy flash of Part 1's last frame (the driver's shadowed smile in the mirror) + boom
    dict(clock="", hud=False, hum=0.0, engine=0.0, rain=0.4, say="", seconds=1.0,
         visual=dict(kind="recap", video="last_bus_part1.mp4", at=71.5), fx=[("boom", 0.0), ("glitch", 0)]),

    dict(clock="12:13 AM", hum=0.0, engine=0.0, rain=0.4, say="Most of you said A. <0.08> Stay seated.",
         hl={"A.": "r", "SEATED.": "y"}, extra=0.1,
         visual=dict(kind="bigtext", text="[MOST OF YOU SAID A.]", at=0.05), fx=[("hit", 0.05)]),

    dict(clock="12:13 AM", who=DRIVER, hum=0.0, engine=0.0, say="Last stop. <0.08> Everyone off.", hl={"OFF.": "r"},
         extra=0.2, visual=dict(kind="cut", at="everyone-0.15",
                                a=dict(kind="jordanclose", eyes="wide", arms="grip", scared=True),
                                b=dict(kind="mirror", dark=0.0))),

    dict(clock="12:14 AM", hum=0.0, engine=0.0, say="I held up the card. <0.08> Rule three. <0.08> I wasn't getting off.",
         hl={"CARD.": "y", "THREE.": "y", "WASN'T": "r"}, extra=0.3,
         visual=dict(kind="cut", at="card",
                     a=dict(kind="jordanclose", eyes="wide", arms="grip", scared=True, shake=0.05),
                     b=dict(kind="cardhold", glow="three"))),

    dict(clock="12:14 AM", tone="tense", hum=0.0, engine=0.0,
         say="The driver just stood up... and got off. <0.08> Without me.",
         hl={"STOOD": "y", "OFF.": "r", "WITHOUT": "r"}, extra=0.2,
         visual=dict(kind="driverleave", stand="stood", walk="and", gone="off", shut="off+0.3"),
         fx=[("hiss", "off+0.3")]),

    dict(clock="12:15 AM", tone="tense", hum=0.0, engine=0.0,
         say="Then they all walked up to the windows. <0.08> And pressed their faces against the glass.",
         hl={"WINDOWS.": "y", "FACES": "r"}, extra=0.4,
         visual=dict(kind="faces", press="pressed"),
         fx=[("tap", "pressed"), ("tap", "faces"), ("tap", "against"), ("tap", "glass"), ("shake", "faces"),
             ("tap", "end+0.1")]),

    dict(clock="12:16 AM", tone="scare", hum=0.0, engine=0.9, engine_from="started", reveal=0.2,
         say="Then the engine started. <0.08> By itself.", hl={"STARTED.": "r", "ITSELF.": "r"}, extra=0.3,
         visual=dict(kind="ghostdrive", start="started"), fx=[("enginestart", "started"), ("hit", "started")]),

    dict(clock="12:17 AM", hum=0.3, engine=0.9,
         say="The bus drove away from Hollow Lane. <0.08> With nobody driving it.",
         hl={"HOLLOW": "r", "NOBODY": "r"}, extra=0.3,
         visual=dict(kind="faces", slide=0.2, fog=0.6)),

    dict(clock="12:19 AM", tone="tense", hum=0.3, engine=0.8,
         say="I looked at the map. <0.08> One by one... the stops disappeared.",
         hl={"MAP.": "y", "DISAPPEARED.": "r"}, extra=0.5,
         visual=dict(kind="mapgone", start="one", end="end-0.1"), fx=[("blip", "one"), ("blip", "one#2")]),

    dict(clock="12:20 AM", hum=0.3, engine=0.8, say="My phone died. <0.08> Of course it did.",
         hl={"DIED.": "r"}, extra=0.4,
         visual=dict(kind="phonedie", die="died")),

    dict(clock="12:22 AM", tone="tense", hum=0.3, engine=0.8,
         say="Her seat was empty. <0.08> But there were wet handprints on the back of mine.",
         hl={"EMPTY.": "y", "HANDPRINTS": "r"}, extra=0.3,
         visual=dict(kind="handprints", prints="wet"), fx=[("heartbeat_start", "wet"), ("drips", 0.9)]),

    dict(clock="12:24 AM", tone="scare", hum=0.3, engine=0.8, music=0.5,
         say="And the headlights were back. <0.08> Closer this time. <0.08> I didn't look.",
         hl={"HEADLIGHTS": "y", "CLOSER": "r", "DIDN'T": "r"}, extra=0.2,
         visual=dict(kind="lightwash", lights="headlights"), fx=[("heartbeat_stop", "end+0.15"), ("softboom", "end+0.15")]),

    dict(clock="12:25 AM", who=RILEY, lead=0.5, hum=0.3, engine=0.7, say="You stayed seated too? <0.08> Smart.",
         hl={"SMART.": "y"}, extra=0.2,
         visual=dict(kind="rileyside", appear=0.0), fx=[("whoosh", 0.0)]),

    dict(clock="12:25 AM", hum=0.3, engine=0.7,
         say="There was a kid sitting next to me. <0.08> With the same card. <0.08> But it looked... really old.",
         hl={"KID": "y", "SAME": "y", "OLD.": "r"}, extra=0.3,
         visual=dict(kind="cut", at="card",
                     a=dict(kind="rileyside", lean=True),
                     b=dict(kind="oldcard"))),

    dict(clock="12:26 AM", who=RILEY, hum=0.3, engine=0.7,
         say="I know how to get off this bus. <0.08> There's an emergency stop. <0.08> But we have to pull it together.",
         hl={"EMERGENCY": "r", "TOGETHER.": "y"}, extra=0.3,
         visual=dict(kind="rileyclose")),

    dict(clock="12:26 AM", hum=0.3, engine=0.7, tone="tense", say="I asked how long Riley had been riding.",
         hl={"RILEY": "y", "RIDING.": "y"}, extra=0.3,
         visual=dict(kind="jordanclose", eyes="narrow", arms="grip", narrow="asked")),

    dict(clock="12:26 AM", who=RILEY, lead=0.3, hum=0.3, engine=0.7, say="...Since 1998.", hl={"1998.": "r"}, extra=0.6,
         visual=dict(kind="walkman", away=0.0), fx=[("hit", "1998")]),

    # viewer choice: hold 3 s after the voice
    dict(clock="", hud=False, captions=False, hum=0.0, engine=0.0, rain=0.4,
         say="What should I do? <0.08> A, trust Riley and pull the emergency stop. <0.08> Or B, break rule one... "
             "and look out the back window. <0.08> Comment A or B.",
         extra=3.0 - PAUSE_AFTER_LINE,
         visual=dict(kind="choice", title="WHAT SHOULD JORDAN DO?", a="A: TRUST RILEY & PULL THE EMERGENCY STOP",
                     b="B: LOOK OUT THE BACK WINDOW", a_at="a", b_at="b", cta="COMMENT A OR B", cta_at="comment"),
         fx=[("whoosh", "a"), ("whoosh", "b")]),

    # PART 3 COMING SOON in neon: hold 3 s after the voice, text + drone fade out together
    dict(clock="", hud=False, captions=False, hum=0.0, engine=0.0, rain=0.3, drone=0.8,
         say="Part three... coming soon.", extra=3.0 - PAUSE_AFTER_LINE, fade_out=1.5,
         visual=dict(kind="neon", lines=["PART 3", "COMING SOON"], at=0.05),
         fx=[("hit", 0.05)], preview="end+1.5"),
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
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont  # noqa: E402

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

    def __init__(self, img, s=SS, parts=None):
        self.img, self.s = img, s
        self.d = ImageDraw.Draw(img, "RGBA")
        self.parts, self.cur = parts, None     # parts={...}: only draw the body parts named (see Rig)

    def part(self, name):
        self.cur = name

    def on(self):
        return self.parts is None or self.cur in self.parts

    def B(self, b): return [v * self.s for v in b]
    def P(self, pts): return [(x * self.s, y * self.s) for x, y in pts]

    def rect(self, b, fill, r=0, outline=None, width=0):
        if not self.on():
            return
        if r:
            self.d.rounded_rectangle(self.B(b), radius=r * self.s, fill=fill, outline=outline, width=int(width * self.s))
        else:
            self.d.rectangle(self.B(b), fill=fill, outline=outline, width=int(width * self.s))

    def ell(self, b, fill):
        if self.on():
            self.d.ellipse(self.B(b), fill=fill)

    def circ(self, cx, cy, r, fill): self.ell((cx - r, cy - r, cx + r, cy + r), fill)
    def poly(self, pts, fill):
        if self.on():
            self.d.polygon(self.P(pts), fill=fill)

    def line(self, pts, fill, w):
        if self.on():
            self.d.line(self.P(pts), fill=fill, width=max(1, int(w * self.s)), joint="curve")

    def arc(self, b, a0, a1, fill, w):
        if self.on():
            self.d.arc(self.B(b), a0, a1, fill=fill, width=max(1, int(w * self.s)))

    def text(self, xy, txt, f, fill, anchor="mm"):
        if self.on():
            self.d.text((xy[0] * self.s, xy[1] * self.s), txt, font=font(f[0], f[1] * self.s), fill=fill, anchor=anchor)

    def grad(self, b, top, bottom, shape="rect", r=0):
        if not self.on():
            return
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
        if self.on():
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


def decode_audio(path, sr=44100, af=None):
    raw = subprocess.run([FFMPEG, "-v", "error", "-i", path] + (["-af", af] if af else []) +
                         ["-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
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


def tts_piece(text, who=None, rate=None, pitch=None):
    """Returns (audio np.float32 @44.1k, [(start, end, token)]) for one piece of narration."""
    os.makedirs(CACHE, exist_ok=True)
    voice, rate0, pitch0, fallback = VOICES.get(who, (VOICE, RATE, PITCH, None))
    rate, pitch = rate or rate0, pitch or pitch0
    tag = f"{voice}|{rate}|{pitch}|{text}"
    key = hashlib.md5(tag.encode()).hexdigest()[:16]
    mp3, js = os.path.join(CACHE, key + ".mp3"), os.path.join(CACHE, key + ".json")
    marks = None
    if os.path.exists(mp3) and os.path.exists(js) and os.path.getsize(mp3) > 0:
        marks = json.load(open(js))
        audio = decode_audio(mp3)
    else:
        audio = None
        for v in ([voice, fallback] if fallback else [voice]):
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
                if fallback and v != fallback:
                    print(f"  edge-tts voice {v} unavailable ({type(e).__name__}); trying {fallback}")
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
    if who in VOICE_FX and os.path.exists(mp3) and os.path.getsize(mp3) > 0:
        audio = decode_audio(mp3, af=VOICE_FX[who])               # e.g. Riley's old-radio sound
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


def _lp(x, k):
    c = np.cumsum(np.insert(x.astype(np.float64), 0, 0))
    y = (c[k:] - c[:-k]) / k
    return np.concatenate([y, np.zeros(len(x) - len(y))]).astype(np.float32)


def breath_sound(seed=0):
    """A short, slightly shaky breath in."""
    rng = np.random.default_rng(seed)
    n = int(BREATH * 44100)
    x = np.arange(n) / 44100
    w = rng.standard_normal(n).astype(np.float32)
    air = _lp(w, 3) - _lp(w, 22)
    env = (x / BREATH) ** 1.5 * np.minimum(1, (BREATH - x) / 0.05) * (0.85 + 0.15 * np.sin(2 * np.pi * 9 * x))
    return (air * env * 0.22).astype(np.float32)


def whisperize(v, seed=1):
    """Quieter, thinner voice with breathy noise riding its loudness."""
    rng = np.random.default_rng(seed)
    thin = v - 0.6 * _lp(v, 40)
    env = _lp(np.abs(v), 600)
    n = rng.standard_normal(len(v)).astype(np.float32)
    hiss = _lp(n - _lp(n, 5), 2) * env
    rv, rh = np.sqrt(np.mean(thin ** 2)) + 1e-9, np.sqrt(np.mean(hiss ** 2)) + 1e-9
    return (WHISPER_GAIN * (thin + hiss * (0.45 * rv / rh))).astype(np.float32)


def insert_silence(voice, units, at, dur):
    """Insert dur seconds of silence at the quietest point near `at` (between words)."""
    sr, win = 44100, 441
    lo, hi = max(0, int((at - 0.09) * sr)), min(len(voice) - win, int((at + 0.03) * sr))
    i = int(at * sr)
    if hi > lo:
        e = [float(np.mean(voice[k:k + win] ** 2)) for k in range(lo, hi, win // 2)]
        i = lo + int(np.argmin(e)) * (win // 2) + win // 2
    cut = i / sr
    voice = np.concatenate([voice[:i], np.zeros(int(dur * sr), np.float32), voice[i:]])
    units = [(a + dur if a >= cut - 0.02 else a, b + dur if b > cut else b, w) for a, b, w in units]
    return voice, units


# =====================================================================
#  SCENE TIMING
# =====================================================================
class Scene:
    def __init__(self, idx, cfg):
        self.idx, self.cfg = idx, cfg
        self.visual = cfg["visual"]
        say = cfg["say"]
        whisper = "[whisper]" in say
        say = say.replace("[whisper]", "").strip()
        tone = cfg.get("tone", "calm")
        rate, pitch = (None, None) if cfg.get("who") else TONES.get(tone, TONES["calm"])
        pieces = re.split(r"<(\d+(?:\.\d+)?)>", say)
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
            a, u = tts_piece(piece, cfg.get("who"), rate, pitch)
            audio.append(a)
            units += [(s + t, e + t, w) for s, e, w in u]
            t += len(a) / 44100
        voice = np.concatenate(audio) if audio else np.zeros(1, np.float32)
        if units and tone == "tense":                       # hold... the last word
            voice, units = insert_silence(voice, units, units[-1][0], TENSE_PAUSE)
        if units and whisper:
            voice = whisperize(voice, idx)
        pre = []
        if units and tone == "scare":                       # a short breath in first
            pre += [breath_sound(idx), np.zeros(int(0.06 * 44100), np.float32)]
        if units and cfg.get("reveal"):                     # a beat of silence before a big reveal
            pre.append(np.zeros(int(cfg["reveal"] * 44100), np.float32))
        if cfg.get("lead"):                                 # room for knocks etc. before the voice
            pre.insert(0, np.zeros(int(cfg["lead"] * 44100), np.float32))
        if pre:
            sh = sum(len(x) for x in pre) / 44100
            voice = np.concatenate(pre + [voice])
            units = [(a + sh, b + sh, w) for a, b, w in units]
        self.split = 0
        if cfg.get("say2"):                                 # the copy: Maya's voice through the door
            v2, u2, t2 = [], [], 0.0
            for k, piece in enumerate(re.split(r"<(\d+(?:\.\d+)?)>", cfg["say2"])):
                if k % 2 == 1:
                    v2.append(np.zeros(int(float(piece) * 44100), np.float32))
                    t2 += float(piece)
                    continue
                if piece.strip():
                    a, u = tts_piece(piece.strip(), None, *TONES["calm"])
                    v2.append(a)
                    u2 += [(s_ + t2, e_ + t2, w) for s_, e_, w in u]
                    t2 += len(a) / 44100
            v2 = _lp(np.concatenate(v2), 3) * 0.8
            wet = np.concatenate([v2, np.zeros(int(0.6 * 44100), np.float32)])
            out2 = wet.copy()
            for dly, gn in ((0.09, 0.3), (0.19, 0.16), (0.31, 0.08)):
                k = int(dly * 44100)
                out2[k:] += gn * wet[:len(wet) - k]
            off = len(voice) / 44100 + cfg.get("gap2", 0.5)
            voice = np.concatenate([voice, np.zeros(int(cfg.get("gap2", 0.5) * 44100), np.float32), out2])
            self.split = len(units)
            units = units + [(a_ + off, b_ + off, w) for a_, b_, w in u2]
        self.voice = voice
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
                        or (punct and nxt and len(chunk) == 1 and nxt[0] - u[1] > 0.5) or (i + 1 == self.split):
                    flush()
            flush()
            # merge single-word leftovers into the previous chunk when possible
            merged = []
            t2 = self.units[self.split][0] - 0.06 if self.split else 1e9
            for c in caps:
                if merged and len(c[1].split()) == 1 and len(merged[-1][1].split()) < 4 \
                        and not (c[0] >= t2 > merged[-1][0]) \
                        and not re.search(r"[.!?\u2026]$", merged[-1][1]):
                    merged[-1] = (merged[-1][0], merged[-1][1] + " " + c[1])
                else:
                    merged.append(c)
            caps = merged
            if self.cfg.get("who") in CAPTION_COLORS:      # coloured captions: keep only red highlights
                caps = [(c0, "\x02" + self.cfg["who"] + "\x02" + re.sub(r"[{}]", "", txt)) for c0, txt in caps]
            if self.split:
                caps = [(c0, "\x01" + re.sub(r"[{}\[\]]", "", txt)) if c0 >= t2 else (c0, txt) for c0, txt in caps]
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
    subs = []
    for txt, col, at, emo in v.get("subs", []):
        sp = render_markup(txt, 54, 1400, stroke=0, shadow=False, base=col)
        if emo:
            e = emoji_sprite(emo, 70)
            both = Image.new("RGBA", (sp.width + e.width + 10, max(sp.height, e.height)), (0, 0, 0, 0))
            both.paste(sp, (0, (both.height - sp.height) // 2), sp)
            both.paste(e, (sp.width - 4, (both.height - e.height) // 2 - 4), e)
            sp = both
        subs.append((sp, sc.cue(at, 1.0)))
    return {"core": layer, "g1": glow_layer(16, 2.2), "g2": glow_layer(55, 3.0), "subs": subs,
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
    for (sp, t0), cy in zip(st["subs"], (1150, 1270)):
        if t >= t0:
            paste_pop(img, sp, W / 2, cy, f - int(round(t0 * FPS)))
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


def layer(draw_fn, h=H, w=W, parts=None):
    """Draw with SD on a transparent supersampled canvas, return a downsampled RGBA layer."""
    im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    draw_fn(SD(im, parts=parts))
    return im.resize((w, h), Image.LANCZOS)


def blur(img, r):
    return img.filter(ImageFilter.GaussianBlur(r))


def darken(img, k):
    return Image.blend(Image.new("RGB", img.size, BLACK), img.convert("RGB"), k)


def tint(img, col, k):
    return Image.blend(img.convert("RGB"), Image.new("RGB", img.size, col), k)




def _M(a=1.0, b=0.0, c=0.0, d=0.0, e=1.0, f=0.0):
    return np.array([[a, b, c], [d, e, f], [0, 0, 1]], float)


def m_move(dx, dy):
    return _M(c=dx, f=dy)


def m_scale(sx, sy, px, py):
    return m_move(px, py) @ _M(a=sx, e=sy) @ m_move(-px, -py)


def m_rot(deg, px, py):
    r = math.radians(deg)
    c, s_ = math.cos(r), math.sin(r)
    return m_move(px, py) @ _M(a=c, b=-s_, d=s_, e=c) @ m_move(-px, -py)


def m_shear(k, py):
    return m_move(0, py) @ _M(b=k) @ m_move(0, -py)


def paste_affine(dst, spr, off, M):
    """Paste a premultiplied (RGBa) sprite whose top-left sits at off, transformed by M (full-frame coords)."""
    ox, oy = off
    w, h = spr.size
    pts = M @ np.array([[ox, ox + w, ox, ox + w], [oy, oy, oy + h, oy + h], [1, 1, 1, 1]], float)
    x0, y0 = int(math.floor(pts[0].min())) - 1, int(math.floor(pts[1].min())) - 1
    x1, y1 = int(math.ceil(pts[0].max())) + 1, int(math.ceil(pts[1].max())) + 1
    inv = np.linalg.inv(M)
    a, b, c = inv[0]
    d, e, f = inv[1]
    out = spr.transform((x1 - x0, y1 - y0), Image.AFFINE,
                        (a, b, a * x0 + b * y0 + c - ox, d, e, d * x0 + e * y0 + f - oy), Image.BICUBIC)
    out = out.convert("RGBA")
    dst.paste(out, (x0, y0), out)


def grade_rgba(im):
    """fluoro_grade for a transparent layer (keeps alpha)."""
    g = fluoro_grade(im.convert("RGB"))
    g.putalpha(im.getchannel("A"))
    return g


def tremble(t, seed, amp):
    """Small random shake offset that changes every frame (shaking hands)."""
    r = random.Random(seed * 7919 + int(round(t * FPS)) * 31)
    return r.uniform(-amp, amp), r.uniform(-amp, amp)


class Rig:
    """Idle motion for one character: slow breathing (body scales ~1.2-1.8%), a blink every 2-4 s,
    slight head tilts, hair + clothes sway, shaking hands (and a faint head tremble) when scared.

    draw(d, closed=False, **state) draws the character with d.part(...) markers:
      "hairback" (hair behind the head), "body", "arms", "head", "phonearm" (hand/phone held to the head).
    neck = pivot for the head, base = bottom of the body (breathing anchor), in frame coordinates.
    Any **state passed to paste() (e.g. mouth=0.5) only changes the head."""

    ORDER = ("hairback", "body", "arms", "head", "phonearm")

    def __init__(self, draw, neck, base, s=1.0, seed=1, scared=False, order=None, grade=False,
                 breath=0.012, tilt=1.5, blink=True):
        self.draw, self.neck, self.base, self.s = draw, neck, base, s
        self.seed, self.scared, self.order, self.grade = seed, scared, order or self.ORDER, grade
        self.breath, self.tilt = breath, tilt
        self.cache = {}
        rng = random.Random(seed)
        self.ph = rng.uniform(0, 2 * math.pi)
        self.blinks, t = [], (rng.uniform(0.5, 1.8) if blink else 1e9)
        while t < 300:
            self.blinks.append(t)
            t += rng.uniform(2.0, 4.0)

    def sprite(self, name, closed=False, state=()):
        key = (name, closed, state)
        if key not in self.cache:
            lay = layer(lambda d: self.draw(d, closed=closed, **dict(state)), parts={name})
            bb = lay.getbbox()
            spr = None
            if bb:
                spr = lay.crop(bb)
                spr = (grade_rgba(spr) if self.grade else spr).convert("RGBa")
                spr = (spr, bb[:2])
            self.cache[key] = spr
        return self.cache[key]

    def paste(self, img, t, scared=None, G=None, **state):
        sc = self.scared if scared is None else scared
        s, ph = self.s, self.ph
        nx, ny = self.neck
        bx, by = self.base
        tau = 2 * math.pi
        b = (self.breath * 1.5 if sc else self.breath) * math.sin(tau * t / (2.3 if sc else 3.6) + ph)
        sway = 0.006 * math.sin(tau * t / 2.9 + 1.3 * ph)                      # clothes sway (hem moves)
        body = m_shear(sway, ny) @ m_scale(1 + 0.4 * b, 1 + b, bx, by)
        nn = body @ np.array([nx, ny, 1.0])
        lift = m_move(nn[0] - nx, nn[1] - ny)                                  # head rides on the chest
        tl = self.tilt * (0.65 * math.sin(tau * t / 5.1 + ph) + 0.35 * math.sin(tau * t / 2.3 + 2 * ph))
        head = lift @ m_rot(tl, nx, ny)
        hair = lift @ m_rot(tl + 1.1 * math.sin(tau * t / 2.9 + ph - 0.9), nx, ny)   # hair trails the head
        arms = body
        hand = head
        if sc:
            jx, jy = tremble(t, self.seed, 2.6 * s)
            hx, hy = tremble(t, self.seed + 99, 0.7 * s)
            arms = m_move(jx, jy) @ body
            head = m_move(hx, hy) @ head
            hair = m_move(hx, hy) @ hair
            hand = m_move(jx, jy) @ head
        closed = any(b0 <= t < b0 + 0.13 for b0 in self.blinks)
        G = np.eye(3) if G is None else G
        st = tuple(sorted(state.items()))
        mats = {"hairback": hair, "body": body, "arms": arms, "head": head, "phonearm": hand}
        for name in self.order:
            spr = self.sprite(name, closed and name == "head", st if name == "head" else ())
            if spr:
                paste_affine(img, spr[0], spr[1], G @ mats[name])


def blink_times(dur, seed):
    rng = random.Random(seed)
    out, t = [], rng.uniform(0.8, 1.8)
    while t < dur:
        out.append(t)
        t += rng.uniform(2.2, 3.8)
    return out




# =====================================================================
#  LAST BUS ART
# =====================================================================
SEAT, SEAT_D, SEAT_L = (50, 80, 148), (34, 54, 104), (82, 112, 178)
WALL, WALL_D = (156, 162, 140), (118, 124, 106)
FLOOR_C = (66, 70, 66)
CEIL = (168, 176, 156)
POLE = (214, 178, 62)
LIGHT_C = (236, 255, 196)
G_SKIN, G_SKIN_D = (146, 153, 156), (116, 122, 128)
J_SKIN, J_SKIN_D = (214, 162, 124), (182, 128, 94)
HOODIE, HOODIE_D, HOODIE_L = (122, 125, 132), (92, 95, 104), (150, 153, 160)
J_HAIR = (22, 20, 26)
PACK = (36, 46, 82)
W_SKIN, W_SKIN_D = (232, 204, 192), (204, 170, 160)
W_COAT, W_COAT_D = (150, 118, 168), (116, 88, 134)
W_HAT, W_HAT_D = (244, 216, 228), (214, 180, 198)
D_COAT, D_COAT_D = (30, 36, 58), (20, 24, 40)
GLOVE, GLOVE_L = (26, 26, 30), (72, 72, 84)
CREAM, CARD_RED = (246, 236, 206), (196, 36, 44)
NIGHT_SKY = ((6, 8, 20), (18, 22, 40))


def bus_grade(img):
    """Dim, yellow-green bus lighting."""
    g = Image.blend(img.convert("RGB"), Image.new("RGB", img.size, (190, 230, 140)), 0.10)
    return darken(g, 0.86)


fluoro_grade = bus_grade


def cropl(lay):
    """RGBA full-frame layer -> (cropped sprite, offset), or None."""
    bb = lay.getbbox()
    return (lay.crop(bb), bb[:2]) if bb else None


def pastes(img, spr, dx=0, dy=0, alpha=1.0):
    if spr is None:
        return
    im, (x, y) = spr
    if alpha < 1:
        im = with_alpha(im, alpha)
    img.paste(im, (int(round(x + dx)), int(round(y + dy))), im)


def make_rain(seed, n=420, a=150, speed=2300, lmin=40, lmax=110, slant=0.12, w=3, color=(200, 214, 235)):
    rng = random.Random(seed)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    for _ in range(n):
        x, y, ln = rng.uniform(-100, W), rng.uniform(0, H), rng.uniform(lmin, lmax)
        d.line((x, y, x + ln * slant, y + ln), fill=color + (int(a * rng.uniform(0.35, 1)),), width=w)
    return {"lay": lay, "speed": speed}


def paste_rain(img, rain, t, mask=None):
    oy = int(t * rain["speed"]) % H
    lay = rain["lay"]
    full = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    full.paste(lay.crop((0, H - oy, W, H)), (0, 0))
    full.paste(lay.crop((0, 0, W, H - oy)), (0, oy))
    if mask is not None:
        a = ImageChops.multiply(full.getchannel("A"), mask)
        full.putalpha(a)
    img.paste(full, (0, 0), full)


def glow_sprite(r, color, strength=1.0):
    s = Image.new("RGBA", (r * 4, r * 4), color + (0,))
    m = Image.new("L", s.size, 0)
    ImageDraw.Draw(m).ellipse((r, r, r * 3, r * 3), fill=int(255 * strength))
    s.putalpha(m.filter(ImageFilter.GaussianBlur(r * 0.6)))
    return s


def paste_glow(img, spr, cx, cy, scale=1.0, alpha=1.0):
    if scale != 1.0:
        sz = max(4, int(spr.width * scale))
        spr = spr.resize((sz, sz), Image.BILINEAR)
    if alpha < 1:
        spr = with_alpha(spr, alpha)
    img.paste(spr, (int(cx - spr.width / 2), int(cy - spr.height / 2)), spr)


# ---------------------------------------------------------------- characters
def draw_jordan(d, cx, cy, u, eyes="normal", look=(0, 0), mouth="flat", arms="phone", legs=False,
                closed=False, screen=(150, 200, 255)):
    """Jordan, front view. (cx, cy) = head centre, u = pixels per cm."""
    def R(x0, y0, x1, y1): return (cx + x0 * u, cy + y0 * u, cx + x1 * u, cy + y1 * u)
    def P(*pts): return [(cx + x * u, cy + y * u) for x, y in pts]
    d.part("hairback")                                               # the hood, half up behind his head
    d.ell(R(-15.5, -17, 15.5, 15), HOODIE_D)
    d.ell(R(-14, -15.5, 14, 14), HOODIE)
    d.part("body")
    if legs:
        d.rect(R(-15, 60, -2, 128), (40, 46, 62), r=4 * u)
        d.rect(R(2, 60, 15, 128), (40, 46, 62), r=4 * u)
        d.rect(R(-17, 124, -1, 132), (230, 230, 236), r=3 * u)
        d.rect(R(1, 124, 17, 132), (230, 230, 236), r=3 * u)
    d.rect(R(-5, 8, 5, 18), J_SKIN_D)
    d.rect(R(-22, 14, 22, 72), HOODIE, r=11 * u)
    d.poly(P((-9, 14), (9, 14), (0, 26)), HOODIE_D)                  # hood neck
    d.rect(R(-13, 48, 13, 64), HOODIE_D, r=4 * u)                    # front pocket
    d.line(P((-3, 18), (-3.5, 34)), (230, 230, 230), 0.8 * u)        # strings
    d.line(P((3, 18), (3.5, 34)), (230, 230, 230), 0.8 * u)
    d.rect(R(-20, 15, -14, 60), PACK, r=3 * u)                       # backpack straps
    d.rect(R(14, 15, 20, 60), PACK, r=3 * u)
    d.part("arms")
    if arms == "phone":
        d.line(P((-20, 22), (-21, 44), (-6, 52)), HOODIE_D, 8 * u)
        d.line(P((20, 22), (21, 44), (6, 52)), HOODIE_D, 8 * u)
        d.rect(R(-6, 36, 7, 58), (20, 20, 24), r=2 * u)
        d.rect(R(-5, 37.5, 6, 56.5), screen, r=1.5 * u)
        d.ell(R(-10, 48, -2, 56), J_SKIN)
        d.ell(R(3, 48, 11, 56), J_SKIN)
    elif arms == "grip":
        d.line(P((-20, 22), (-23, 46), (-24, 64)), HOODIE_D, 8 * u)
        d.line(P((20, 22), (23, 46), (24, 64)), HOODIE_D, 8 * u)
        d.ell(R(-29, 60, -19, 70), J_SKIN)
        d.ell(R(19, 60, 29, 70), J_SKIN)
    else:
        d.line(P((-20, 22), (-22, 60)), HOODIE_D, 8 * u)
        d.line(P((20, 22), (22, 60)), HOODIE_D, 8 * u)
    d.part("head")
    d.ell(R(-12, -3, -8.5, 4), J_SKIN_D)                              # ears
    d.ell(R(8.5, -3, 12, 4), J_SKIN_D)
    d.ell(R(-10, -12, 10, 12.5), J_SKIN)
    d.ell(R(-12.5, -15.5, 12.5, -2), J_HAIR)                          # messy black hair
    for x0, x1, tip in ((-13, -9, (-12.5, 3)), (9, 13, (12.8, 2.5))):
        d.poly(P((x0, -6), (x1, -6), tip), J_HAIR)
    d.ell(R(-15.5, -21, 15.5, -8.5), HOODIE_D)                         # hood, half up over the back of his head
    d.ell(R(-14.5, -21, 14.5, -9.8), HOODIE)
    for x0, x1, tip in ((-11.5, -4, (-10, 0.5)), (-6, 2, (-3, -0.5)), (0, 7, (4.5, -1.2)), (5, 12, (11, 0.5))):
        d.poly(P((x0, -11.5), (x1, -11.5), tip), J_HAIR)              # messy fringe
    wide = eyes == "wide"
    er = 3.0 if wide else 2.4
    if eyes == "shut":                                                # squeezed shut
        for sx, sg in ((-4.3, 1), (4.3, -1)):
            d.line(P((sx - 2.6 * sg, -0.8), (sx + 1.8 * sg, 0.6), (sx - 2.6 * sg, 1.6)), (60, 36, 28), 1.0 * u)
        d.line(P((-7, -3), (-2, -2.2)), J_HAIR, 1.2 * u)
        d.line(P((7, -3), (2, -2.2)), J_HAIR, 1.2 * u)
        d.line(P((-1.2, -2.5), (-0.6, -1)), J_SKIN_D, 0.6 * u)
    elif eyes == "narrow":                                            # narrowed, suspicious
        for sx in (-4.3, 4.3):
            if closed:
                d.line(P((sx - 2.4, 0.5), (sx + 2.4, 0.5)), (60, 36, 28), 0.9 * u)
                continue
            d.ell(R(sx - 2.6, -0.3, sx + 2.6, 1.7), (250, 250, 250))
            d.circ(cx + sx * u, cy + 0.7 * u, 0.95 * u, (28, 20, 18))
            d.line(P((sx - 2.8, -0.3), (sx + 2.8, -0.3)), (90, 56, 40), 0.9 * u)
        d.line(P((-6.6, -3.2), (-2.2, -1.8)), J_HAIR, 1.2 * u)
        d.line(P((6.6, -3.2), (2.2, -1.8)), J_HAIR, 1.2 * u)
    elif closed:
        for sx in (-4.3, 4.3):
            d.line(P((sx - 2.4, 0.5), (sx + 2.4, 0.5)), (60, 36, 28), 0.9 * u)
    else:
        for sx in (-4.3, 4.3):
            d.circ(cx + sx * u, cy + 0.3 * u, er * u, (250, 250, 250))
            d.circ(cx + (sx + look[0] * (er - 1.2)) * u, cy + (0.3 + look[1] * 0.8) * u, (1.0 if wide else 1.3) * u, (28, 20, 18))
    by = -4.2 if wide else -3.6
    if eyes in ("shut", "narrow"):
        pass
    elif wide:
        d.line(P((-6.8, by + 0.6), (-2.2, by - 0.6)), J_HAIR, 1.1 * u)
        d.line(P((6.8, by + 0.6), (2.2, by - 0.6)), J_HAIR, 1.1 * u)
    else:
        d.line(P((-6.6, by), (-2.2, by)), J_HAIR, 1.1 * u)
        d.line(P((6.6, by), (2.2, by)), J_HAIR, 1.1 * u)
    if mouth == "open":
        d.ell(R(-1.8, 5.2, 1.8, 9), (70, 30, 30))
    elif mouth == "tight":
        d.line(P((-2, 7), (2, 7)), (110, 60, 50), 0.9 * u)
    else:
        d.line(P((-3, 6.8), (3, 6.6)), (110, 60, 50), 0.9 * u)


def draw_jordan_back(d, cx, cy, u):
    """Jordan from behind: hood half up, backpack."""
    def R(x0, y0, x1, y1): return (cx + x0 * u, cy + y0 * u, cx + x1 * u, cy + y1 * u)
    d.part("body")
    d.rect(R(-23, 14, 23, 90), HOODIE, r=12 * u)
    d.rect(R(-17, 22, 17, 70), PACK, r=6 * u)
    d.rect(R(-13, 26, 13, 44), (50, 62, 104), r=4 * u)
    d.line([(cx - 15 * u, cy + 24 * u), (cx - 19 * u, cy + 15 * u)], PACK, 3 * u)
    d.line([(cx + 15 * u, cy + 24 * u), (cx + 19 * u, cy + 15 * u)], PACK, 3 * u)
    d.part("head")
    d.ell(R(-12, -3, -8.5, 4), J_SKIN_D)
    d.ell(R(8.5, -3, 12, 4), J_SKIN_D)
    d.ell(R(-11, -15, 11, 12), J_HAIR)
    d.ell(R(-14, -17, 14, 8), HOODIE)
    d.ell(R(-12, -15, 12, 4), HOODIE_D)
    d.rect(R(-14, 0, 14, 18), HOODIE, r=6 * u)


PASSENGERS = [  # clothes, hair style, hair colour
    ((70, 74, 84), "short", (70, 66, 64)),
    ((92, 70, 64), "long", (40, 36, 38)),
    ((60, 78, 70), "bald", None),
    ((84, 84, 96), "cap", (44, 48, 60)),
    ((96, 88, 70), "bun", (120, 118, 116)),
]


def draw_passenger(d, cx, cy, u, i, back=False):
    """A gray-skinned rider, sitting bolt upright, staring straight ahead. Never blinks. (cx, cy) = head centre."""
    def R(x0, y0, x1, y1): return (cx + x0 * u, cy + y0 * u, cx + x1 * u, cy + y1 * u)
    def P(*pts): return [(cx + x * u, cy + y * u) for x, y in pts]
    clothes, hair, hc = PASSENGERS[i % len(PASSENGERS)]
    cd = tuple(int(c * 0.78) for c in clothes)
    d.part("body")
    d.rect(R(-5, 8, 5, 18), G_SKIN_D)
    d.rect(R(-21, 14, 21, 120), clothes, r=10 * u)
    d.rect(R(-21, 60, 21, 120), cd)
    if not back:
        d.poly(P((-7, 14), (7, 14), (0, 24)), G_SKIN_D)
        d.line(P((-20, 22), (-20, 56), (-6, 62)), cd, 7 * u)
        d.line(P((20, 22), (20, 56), (6, 62)), cd, 7 * u)
        d.ell(R(-9, 58, 0, 66), G_SKIN)
        d.ell(R(0, 58, 9, 66), G_SKIN)
    d.part("head")
    if hair == "long" and hc:
        d.rect(R(-12.5, -12, 12.5, 18), hc, r=8 * u)
    d.ell(R(-10, -12.5, 10, 12.5), G_SKIN)
    d.ell(R(-11.5, -3, -8.5, 4), G_SKIN_D)
    d.ell(R(8.5, -3, 11.5, 4), G_SKIN_D)
    if back:
        if hair in ("short", "long", "bun") and hc:
            d.ell(R(-11, -13.5, 11, 11), hc)
        if hair == "cap":
            d.ell(R(-11, -14, 11, 2), hc)
        if hair == "bun":
            d.circ(cx, cy - 13 * u, 5 * u, hc)
        return
    if hair == "short":
        d.ell(R(-11, -14, 11, -4), hc)
    elif hair == "long":
        d.ell(R(-11.5, -14, 11.5, -3), hc)
    elif hair == "cap":
        d.ell(R(-11, -15, 11, -2), hc)
        d.rect(R(-11, -6, 13, -3.5), hc, r=1.5 * u)
    elif hair == "bun":
        d.ell(R(-10.5, -14, 10.5, -5), hc)
        d.circ(cx, cy - 15 * u, 4.5 * u, hc)
    for sx in (-4.2, 4.2):                                          # staring, never blinking
        d.ell(R(sx - 3, 2.6, sx + 3, 4.4), (104, 108, 116))           # dark circles
        d.circ(cx + sx * u, cy + 0.6 * u, 2.5 * u, (226, 228, 222))
        d.circ(cx + sx * u, cy + 0.6 * u, 0.9 * u, (14, 14, 16))
    d.line(P((-6.5, -3.6), (-2, -3.6)), (90, 94, 98), 0.9 * u)
    d.line(P((6.5, -3.6), (2, -3.6)), (90, 94, 98), 0.9 * u)
    d.line(P((-3, 7.2), (3, 7.2)), (84, 86, 90), 0.8 * u)


def draw_woman(d, cx, cy, u, smile=1.0, closed=False, legs=True, arms="clasp", stand=True):
    """The old woman: tiny, soaking wet, flowered rain hat, pearls, a sweet smile that's a little too wide."""
    def R(x0, y0, x1, y1): return (cx + x0 * u, cy + y0 * u, cx + x1 * u, cy + y1 * u)
    def P(*pts): return [(cx + x * u, cy + y * u) for x, y in pts]
    d.part("hairback")
    d.ell(R(-12.5, -6, -5, 6), (206, 204, 210))                         # gray curls
    d.ell(R(5, -6, 12.5, 6), (206, 204, 210))
    d.part("body")
    if legs:
        d.rect(R(-8, 70, -3, 120), (196, 170, 160))
        d.rect(R(3, 70, 8, 120), (196, 170, 160))
        d.rect(R(-11, 117, -1.5, 123), (26, 24, 28), r=2 * u)
        d.rect(R(1.5, 117, 11, 123), (26, 24, 28), r=2 * u)
    d.rect(R(-4, 7, 4, 15), W_SKIN_D)
    d.poly(P((-15, 14), (15, 14), (22, 84), (-22, 84)), W_COAT)
    d.poly(P((-15, 14), (-6, 14), (-12, 84), (-22, 84)), W_COAT_D)
    d.line(P((0, 18), (0, 82)), W_COAT_D, 0.8 * u)
    for y in (28, 44, 60, 74):
        d.circ(cx + 2.4 * u, cy + y * u, 1.1 * u, (230, 220, 200))
    rng = random.Random(4)
    for _ in range(24):                                                  # rain on her coat
        x, y = rng.uniform(-18, 18), rng.uniform(16, 82)
        d.ell(R(x - 0.6, y - 0.9, x + 0.6, y + 0.9), (196, 214, 236))
    for k in range(11):                                                   # pearl necklace
        a = math.pi * (0.15 + 0.7 * k / 10)
        d.circ(cx + math.cos(a) * 7.5 * u, cy + 12 + math.sin(a) * 5 * u + 11 * u, 1.15 * u, (248, 246, 236))
    d.part("arms")
    if arms == "clasp":
        d.line(P((-14, 18), (-15, 44), (-4, 52)), W_COAT_D, 6 * u)
        d.line(P((14, 18), (15, 44), (4, 52)), W_COAT_D, 6 * u)
        d.ell(R(-6, 48, 6, 56), W_SKIN)
        d.rect(R(-8, 52, 8, 66), (96, 52, 60), r=3 * u)                    # little handbag
    else:
        d.line(P((-14, 18), (-16, 50)), W_COAT_D, 6 * u)
        d.line(P((14, 18), (16, 50)), W_COAT_D, 6 * u)
    d.part("head")
    d.ell(R(-9.5, -11, 9.5, 11.5), W_SKIN)
    d.ell(R(-8, 2.5, -4, 5.5), (240, 170, 170))                           # rosy cheeks
    d.ell(R(4, 2.5, 8, 5.5), (240, 170, 170))
    for sx in (-4, 4):
        if closed:
            d.line(P((sx - 2.2, -0.5), (sx + 2.2, -0.5)), (80, 60, 60), 0.8 * u)
        else:                                                              # happy squinting crescents
            d.arc(R(sx - 2.4, -2.4, sx + 2.4, 1.8), 200, 340, (60, 40, 40), 1.0 * u)
            d.circ(cx + sx * u, cy - 0.6 * u, 0.6 * u, (30, 20, 20))
    d.line(P((-6.5, -4), (-2.5, -4.6)), (190, 186, 190), 0.7 * u)
    d.line(P((6.5, -4), (2.5, -4.6)), (190, 186, 190), 0.7 * u)
    sw = 5.2 + 3.0 * smile                                                 # too wide
    d.poly([(cx - sw * u, cy + 5 * u)] + [(cx + sw * u * math.cos(math.pi * k / 12), cy + (5 + 3.4 * smile * math.sin(math.pi * k / 12)) * u)
                                          for k in range(13)][::-1] + [(cx + sw * u, cy + 5 * u)], (120, 40, 50))
    d.poly([(cx - (sw - 0.6) * u, cy + 5.1 * u), (cx + (sw - 0.6) * u, cy + 5.1 * u),
            (cx + (sw - 1.4) * u, cy + 6.4 * u), (cx - (sw - 1.4) * u, cy + 6.4 * u)], (250, 248, 236))
    d.arc(R(-sw - 0.6, 1.5, -sw + 1.4, 6), 100, 250, W_SKIN_D, 0.7 * u)
    d.arc(R(sw - 1.4, 1.5, sw + 0.6, 6), -70, 80, W_SKIN_D, 0.7 * u)
    d.ell(R(-17, -10.5, 17, -3), W_HAT_D)                                  # flowered rain hat
    d.ell(R(-16, -11.5, 16, -4.5), W_HAT)
    d.ell(R(-10, -20, 10, -6), W_HAT)
    d.rect(R(-10, -9.5, 10, -7), (200, 120, 150))
    rng = random.Random(7)
    for _ in range(16):
        x, y = rng.uniform(-14, 14), rng.uniform(-18, -6)
        if abs(x) > 9.5 and y < -11:
            continue
        col = rng.choice([(226, 70, 96), (250, 196, 60), (110, 150, 230), (250, 130, 160)])
        for k in range(5):
            a = 2 * math.pi * k / 5
            d.circ(cx + (x + math.cos(a) * 1.0) * u, cy + (y + math.sin(a) * 1.0) * u, 0.8 * u, col)
        d.circ(cx + x * u, cy + y * u, 0.55 * u, (255, 246, 200))
    for x in (-15, -9, -2, 6, 12):                                         # drips on the brim
        d.ell(R(x - 0.5, -4.5, x + 0.5, -2.8), (200, 220, 245))


def draw_driver_back(d, cx, cy, u):
    """The driver from behind: big, cap pulled low. (cx, cy) = head centre."""
    def R(x0, y0, x1, y1): return (cx + x0 * u, cy + y0 * u, cx + x1 * u, cy + y1 * u)
    d.part("body")
    d.rect(R(-38, 14, 38, 120), D_COAT, r=20 * u)
    d.rect(R(-6, 14, 6, 120), D_COAT_D)
    d.rect(R(-7, 6, 7, 18), (58, 46, 44))
    d.part("head")
    d.ell(R(-12, -12, 12, 13), (40, 32, 30))                            # back of his head
    d.ell(R(-12.5, -3, -9, 5), (40, 32, 30))
    d.ell(R(9, -3, 12.5, 5), (40, 32, 30))
    d.ell(R(-13.5, -18, 13.5, 4), (24, 28, 44))                          # cap, from behind
    d.rect(R(-9, 10, 9, 15), D_COAT_D, r=3 * u)                          # collar


# ---------------------------------------------------------------- exterior: the stop, the bus
STREET_Y = 1080
CURB_Y = 1300


def city_back(seed=1, lamp_x=900):
    img, d = canvas()
    d.grad((0, 0, W, STREET_Y), *NIGHT_SKY)
    rng = random.Random(seed)
    x = -40
    while x < W:
        w_ = rng.randint(140, 260)
        top = rng.randint(330, 700)
        col = rng.choice([(16, 18, 30), (20, 22, 36), (14, 16, 26)])
        d.rect((x, top, x + w_, STREET_Y), col)
        for wy in range(top + 30, STREET_Y - 60, 56):
            for wx in range(x + 18, x + w_ - 30, 44):
                if rng.random() < 0.16:
                    d.rect((wx, wy, wx + 22, wy + 30), rng.choice([(250, 210, 120), (200, 220, 255), (255, 170, 90)]))
        x += w_ + rng.randint(-10, 20)
    d.grad((0, STREET_Y, W, CURB_Y), (26, 28, 36), (40, 42, 52))            # wet street
    d.rect((0, CURB_Y, W, CURB_Y + 24), (90, 92, 98))
    d.grad((0, CURB_Y + 24, W, H), (56, 58, 66), (34, 36, 44))              # sidewalk
    for y in range(CURB_Y + 140, H, 220):
        d.line([(0, y), (W, y)], (44, 46, 54), 3)
    for lx, col in ((lamp_x, (255, 214, 140)), (160, (255, 200, 120))):     # streetlight reflections
        d.rect((lx - 7, 520, lx + 7, CURB_Y + 6), (44, 46, 56))
        d.rect((lx - 70, 500, lx + 8, 524), (44, 46, 56), r=6)
        d.ell((lx - 90, 510, lx - 30, 540), col)
    img = down(img)
    for lx, col in ((lamp_x, (255, 214, 140)), (160, (255, 200, 120))):
        glow(img, lx - 60, 530, 260, col, 0.55)
        refl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        rd = ImageDraw.Draw(refl)
        for k in range(14):
            yy = STREET_Y + 20 + k * 16
            rd.line((lx - 60 - 26 + rng.uniform(-8, 8), yy, lx - 60 + 26 + rng.uniform(-8, 8), yy), fill=col + (90 - k * 5,), width=7)
        refl = blur(refl, 5)
        img.paste(refl, (0, 0), refl)
    return img


def shelter_layer():
    def dr(d):
        d.rect((110, 690, 790, 730), (60, 64, 74), r=8)                     # roof
        d.rect((120, 730, 134, 1430), (70, 74, 84))
        d.rect((766, 730, 780, 1430), (70, 74, 84))
        d.rect((134, 760, 766, 1360), (150, 190, 220, 40))                 # glass back panel
        d.rect((140, 770, 320, 1080), (40, 50, 70, 120))                   # ad panel
        d.rect((150, 780, 310, 1070), (90, 40, 60, 140))
        d.rect((200, 1240, 700, 1268), (80, 84, 96), r=6)                  # bench
        d.rect((220, 1268, 236, 1340), (70, 74, 84))
        d.rect((664, 1268, 680, 1340), (70, 74, 84))
        d.rect((880, 640, 892, 1440), (90, 94, 104))                       # stop sign pole
        d.rect((818, 560, 954, 660), (240, 240, 240), r=10)
        d.rect((818, 560, 954, 596), (196, 36, 44), r=10)
        d.text((886, 578), "BUS", ("heavy", 26), (255, 255, 255))
        d.text((886, 628), "9", ("heavy", 52), (30, 30, 40))
    return layer(dr)


def phone_inset(pct="3%"):
    PW, PH_ = 330, 600
    im = Image.new("RGBA", (PW * SS, PH_ * SS), (0, 0, 0, 0))
    d = SD(im)
    d.rect((0, 0, PW, PH_), (18, 18, 22), r=46)
    d.rect((14, 14, PW - 14, PH_ - 14), (10, 14, 30), r=36)
    d.grad((14, 14, PW - 14, PH_ - 14), (20, 30, 60), (8, 10, 24), r=36)
    d.text((PW / 2, 150), "11:52", ("heavy", 92), (240, 244, 255))
    d.text((PW / 2, 214), "Thursday", ("semi", 28), (190, 200, 230))
    d.rect((80, 300, 230, 370), (240, 240, 240), r=12)                    # battery
    d.rect((86, 306, 224, 364), (10, 14, 30), r=8)
    d.rect((92, 312, 100, 358), (230, 40, 50), r=3)
    d.rect((230, 320, 244, 350), (240, 240, 240), r=4)
    d.text((PW / 2, 424), pct, ("heavy", 72), (240, 50, 60))
    d.text((PW / 2, 486), "Low Battery", ("semi", 30), (240, 200, 200))
    return colored_glow(im.resize((PW, PH_), Image.LANCZOS), (120, 150, 255), radius=20, strength=0.6)


def stop_setup(sc):
    v = sc.visual
    back = city_back(1)
    sh = shelter_layer()
    back.paste(sh, (0, 0), sh)
    jr = Rig(lambda d, closed=False, **k: draw_jordan(d, 470, 766, 4.2, arms="phone", legs=True, closed=closed, look=(0, 1)),
             neck=(470, 766 + 50), base=(470, 766 + 540), s=0.8, seed=3)
    rains = [make_rain(1, 520, 170, 2300), make_rain(2, 260, 110, 1700, 20, 50, w=2)]
    return {"back": back, "jr": jr, "rains": rains, "phone": phone_inset(), "t_ph": sc.cue(v.get("battery"), 0.3),
            "focus": (470, 900)}


def stop_frame(st, sc, t, f):
    img = st["back"].copy()
    glow(img, 470, 1000, 90, (150, 200, 255), 0.3)                         # phone glow on him
    st["jr"].paste(img, t)
    for r in st["rains"]:
        paste_rain(img, r, t)
    k = f - int(round(st["t_ph"] * FPS))
    if k >= 0:
        paste_pop(img, st["phone"], 790, 640, k)
    return img


BUS_BODY, BUS_BODY_D, BUS_STRIPE = (210, 202, 176), (170, 162, 140), (52, 96, 80)
BUS_TOP, BUS_BOT = 720, 1250


def bus_side_layer(doors=0.0, sign_text="ROUTE 9 - LAST BUS"):
    """The old bus, side view, front facing left. Front edge at x=0; returns a wide layer."""
    BW = 1700
    im = Image.new("RGBA", (BW * SS, (BUS_BOT + 120) * SS), (0, 0, 0, 0))
    d = SD(im)
    d.rect((0, BUS_TOP, BW, BUS_BOT), BUS_BODY, r=40)
    d.rect((0, BUS_BOT - 120, BW, BUS_BOT), BUS_BODY_D, r=20)
    d.rect((0, 1090, BW, 1124), BUS_STRIPE)
    for wx in range(260, BW, 236):                                          # windows, lit inside
        d.rect((wx, 820, wx + 210, 1040), (30, 36, 34), r=10)
        d.rect((wx + 8, 828, wx + 202, 1032), (150, 176, 120), r=8)
        d.rect((wx + 8, 980, wx + 202, 1032), (60, 80, 140), r=4)          # seat backs
    for i, wx in enumerate((260, 496, 732, 968, 1204)):                     # five riders, facing forward
        hx, hy = wx + 105, 930
        d.ell((hx - 26, hy - 30, hx + 26, hy + 28), G_SKIN)
        d.rect((hx - 40, hy + 24, hx + 40, 1032), PASSENGERS[i][0], r=14)
        d.ell((hx - 30, hy - 8, hx - 18, hy + 2), (226, 228, 222))
        if PASSENGERS[i][1] in ("short", "long", "cap", "bun"):
            d.ell((hx - 26, hy - 34, hx + 30, hy - 6), PASSENGERS[i][2])
    d.poly([(0, 760), (40, BUS_TOP), (40, 1060), (0, 1080)], (30, 40, 44))  # windshield edge
    d.rect((60, 800, 230, 1230), (34, 40, 44), r=8)                          # door frame
    for k in range(2):                                                      # folding door panels
        x0 = 68 + k * 82
        wdt = 78 * (1 - 0.82 * doors)
        x = x0 if k == 0 else 222 - wdt
        d.rect((x, 808, x + wdt, 1222), (120, 150, 140), r=4)
        d.rect((x + 4, 816, x + wdt - 4, 1214), (170, 200, 170, 200), r=4)
    if doors > 0.3:
        d.rect((76, 840, 214, 1222), (190, 220, 160, int(140 * doors)))
    d.rect((250, 742, 980, 800), (14, 12, 10), r=8)                          # LED destination sign
    for x in range(0, BW, 400):
        pass
    for wx, rad in ((240, 74), (1380, 74)):                                  # wheels
        d.circ(wx, BUS_BOT, rad + 8, (20, 20, 22))
        d.circ(wx, BUS_BOT, rad - 26, (110, 110, 116))
    d.rect((10, 1170, 46, 1212), (255, 240, 190), r=6)                       # headlight
    lay = im.resize((BW, BUS_BOT + 120), Image.LANCZOS)
    sign = Image.new("RGBA", (730, 58), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sign)
    sd.text((365, 30), sign_text, font=mono(40), fill=(255, 150, 40), anchor="mm")
    return lay, colored_glow(sign, (255, 140, 40), radius=10, strength=1.0)


def busarrive_setup(sc):
    v = sc.visual
    back = city_back(2, lamp_x=980)
    closed, sign = bus_side_layer(0.0)
    opened, _ = bus_side_layer(1.0)
    jb = Rig(lambda d, closed=False, **k: draw_jordan_back(d, 860, 1390, 6.2), neck=(860, 1460), base=(860, 1950),
             s=1.0, seed=5, order=("body", "head"))
    beam = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(beam).polygon([(0, 0), (-900, -170), (-900, 260)], fill=(255, 240, 190, 70))
    return {"back": back, "closed": closed, "opened": opened, "sign": sign, "jb": jb,
            "t_door": sc.cue(v.get("doors"), 1.8), "rains": [make_rain(3, 520, 170, 2300)],
            "hl": glow_sprite(90, (255, 240, 190)), "focus": (540, 980)}


def busarrive_frame(st, sc, t, f):
    img = st["back"].copy()
    p = min(1, t / 1.5)
    e = 1 - (1 - p) ** 3
    bx = int(1150 - 1060 * e)
    dp = min(1, max(0, (t - st["t_door"]) / 0.35))
    bus = st["opened"] if dp > 0.5 else st["closed"]
    refl = bus.crop((0, BUS_TOP, bus.width, BUS_BOT)).transpose(Image.FLIP_TOP_BOTTOM)   # wet reflection
    refl = with_alpha(blur(refl, 6), 0.22)
    img.paste(refl, (bx, BUS_BOT + 30), refl)
    img.paste(bus, (bx, 0), bus)
    rng = random.Random(f // 2)
    on = 0.25 if rng.random() < 0.18 else 1.0                                    # sign flickers
    sg = with_alpha(st["sign"], on)
    img.paste(sg, (bx + 250, 742), sg)
    paste_glow(img, st["hl"], bx + 20, 1190, 1.4, 0.9)
    paste_glow(img, st["hl"], bx - 120, 1190, 2.2, 0.35)
    st["jb"].paste(img, t)
    for r in st["rains"]:
        paste_rain(img, r, t)
    return img


# ---------------------------------------------------------------- inside the bus (looking back)
EYE_B, VPB, FB = 1.6, (540, 640), 1080
ROWS = [1.6, 2.6, 3.6, 4.6, 5.6]
BACK_Z = 6.4
J_SEAT = (0.66, 2.6)
P_SEATS = [(-0.62, 2.6), (-0.62, 3.6), (0.98, 4.6), (-0.98, 4.6), (0.98, 5.6)]


def pb(X, h, Z, eye=EYE_B, vp=VPB, F=FB):
    k = F / Z
    return (vp[0] + X * k, vp[1] + (eye - h) * k)


def bus_shell(map_lit=True, back_window=True):
    """Walls, floor, ceiling, lights, route map strips. Returns (RGB, window mask L)."""
    img, d = canvas()
    q = lambda *pts: [pb(*p) for p in pts]   # noqa: E731
    d.poly(q((-1.25, 0, 0.9), (1.25, 0, 0.9), (1.25, 0, BACK_Z), (-1.25, 0, BACK_Z)), FLOOR_C)
    d.poly(q((-0.42, 0, 0.9), (0.42, 0, 0.9), (0.42, 0, BACK_Z), (-0.42, 0, BACK_Z)), (78, 82, 76))
    for z in np.arange(1.0, BACK_Z, 0.3):
        d.line(q((-0.42, 0, z), (0.42, 0, z)), (60, 64, 60), max(1, 8 / z))
    d.poly(q((-1.25, 2.3, 0.9), (1.25, 2.3, 0.9), (1.25, 2.3, BACK_Z), (-1.25, 2.3, BACK_Z)), CEIL)
    for sx in (-1, 1):
        d.poly(q((sx * 1.25, 0, 0.9), (sx * 1.25, 0, BACK_Z), (sx * 1.25, 2.3, BACK_Z), (sx * 1.25, 2.3, 0.9)), WALL)
        d.poly(q((sx * 1.25, 0, 0.9), (sx * 1.25, 0, BACK_Z), (sx * 1.25, 0.95, BACK_Z), (sx * 1.25, 0.95, 0.9)), WALL_D)
        d.poly(q((sx * 1.25, 2.0, 1.0), (sx * 1.25, 2.0, BACK_Z - 0.2), (sx * 1.25, 2.18, BACK_Z - 0.2), (sx * 1.25, 2.18, 1.0)),
               (24, 26, 30))                                                       # route map strip
        if map_lit:
            d.poly(q((sx * 1.25, 2.03, 1.05), (sx * 1.25, 2.03, BACK_Z - 0.25), (sx * 1.25, 2.15, BACK_Z - 0.25), (sx * 1.25, 2.15, 1.05)),
                   (226, 236, 210))
            d.line(q((sx * 1.25, 2.09, 1.1), (sx * 1.25, 2.09, BACK_Z - 0.3)), (40, 120, 70), 3)
            for z in np.linspace(1.4, BACK_Z - 0.5, 9):
                x_, y_ = pb(sx * 1.25, 2.09, z)
                d.circ(x_, y_, 32 / z, (196, 36, 44))
        for xs in (0.35, 0.62):                                                    # ceiling light strips
            d.poly(q((sx * xs, 2.3, 1.0), (sx * (xs + 0.18), 2.3, 1.0), (sx * (xs + 0.18), 2.3, BACK_Z - 0.2), (sx * xs, 2.3, BACK_Z - 0.2)),
                   LIGHT_C if xs == 0.35 else (200, 210, 190))
        d.line(q((sx * 0.55, 1.88, 0.95), (sx * 0.55, 1.88, BACK_Z)), POLE, 9)     # overhead rails
    d.rect(pb(-1.25, 2.3, BACK_Z) + pb(1.25, 0, BACK_Z), (130, 136, 118))        # back wall
    d.rect(pb(-1.25, 0.95, BACK_Z) + pb(1.25, 0, BACK_Z), WALL_D)
    img = down(img)
    mask = Image.new("L", (W, H), 0)
    md = ImageDraw.Draw(mask)
    wins = [(1.0, 2.05), (2.15, 3.05), (3.15, 4.05), (4.15, 5.05), (5.15, 6.25)]
    for sx in (-1, 1):
        for a, b in wins:
            md.polygon([pb(sx * 1.25, 1.0, a), pb(sx * 1.25, 1.0, b), pb(sx * 1.25, 1.92, b), pb(sx * 1.25, 1.92, a)], fill=255)
    if back_window:
        md.rectangle(pb(-0.95, 1.9, BACK_Z) + pb(0.95, 1.05, BACK_Z), fill=255)
    return img, mask


def outside_img(seed=5, fog=0.0):
    out = grad_img(W, H, (8, 10, 22), (20, 24, 40))
    if fog:
        out = Image.blend(out, grad_img(W, H, (110, 118, 128), (80, 86, 96)), fog)
    rain = make_rain(seed, 700, 140, 0, 15, 45, slant=0.05, w=2, color=(170, 190, 220))
    out.paste(rain["lay"], (0, 0), rain["lay"])
    return out


def seat_front_layer(side, Z, people=()):
    """One double seat facing the camera (back view), at depth Z."""
    def dr(d):
        x0, x1 = (-1.2, -0.42) if side < 0 else (0.42, 1.2)
        bt = pb(x0, 1.08, Z + 0.22)
        bb = pb(x1, 0.45, Z + 0.22)
        k = FB / Z
        d.rect((bt[0], bt[1], bb[0], bb[1]), SEAT, r=0.1 * k)
        d.rect((bt[0], bt[1], bb[0], bt[1] + 0.08 * k), SEAT_L, r=0.06 * k)
        mx = pb((x0 + x1) / 2, 0, Z + 0.22)[0]
        d.line([(mx, bt[1] + 0.04 * k), (mx, bb[1])], SEAT_D, max(1, 0.012 * k))
        rng = random.Random(int(Z * 10) + side)
        for _ in range(5):                                                         # worn patches
            px, py = rng.uniform(bt[0] + 10, bb[0] - 10), rng.uniform(bt[1] + 10, bb[1] - 10)
            d.ell((px - 0.05 * k, py - 0.03 * k, px + 0.05 * k, py + 0.03 * k), (70, 98, 160))
        d.poly([pb(x0, 0.45, Z + 0.22), pb(x1, 0.45, Z + 0.22), pb(x1, 0.47, Z - 0.22), pb(x0, 0.47, Z - 0.22)], SEAT_L)
        d.poly([pb(x0, 0.47, Z - 0.22), pb(x1, 0.47, Z - 0.22), pb(x1, 0.37, Z - 0.22), pb(x0, 0.37, Z - 0.22)], SEAT_D)
        d.rect(pb((x0 + x1) / 2 - 0.08, 0.37, Z) + pb((x0 + x1) / 2 + 0.08, 0.0, Z), (40, 42, 46))
    return cropl(layer(dr))


def pole_layer(side, Z):
    def dr(d):
        x, y0 = pb(side * 0.42, 2.3, Z - 0.3)
        _, y1 = pb(side * 0.42, 0, Z - 0.3)
        k = FB / (Z - 0.3)
        d.rect((x - 0.02 * k, y0, x + 0.02 * k, y1), POLE)
        d.rect((x - 0.02 * k, y0, x - 0.006 * k, y1), (240, 214, 120))
    return cropl(layer(dr))


def passenger_sprite(i, X, Z, h=1.18, back=False):
    cx, cy = pb(X, h, Z)
    u = FB / Z / 100
    return cropl(layer(lambda d: draw_passenger(d, cx, cy, u, i, back=back)))


def jordan_rig(X=J_SEAT[0], Z=J_SEAT[1], **kw):
    cx, cy = pb(X, 1.2, Z)
    u = FB / Z / 100
    return Rig(lambda d, closed=False, **k: draw_jordan(d, cx, cy, u, closed=closed, **kw, **k),
               neck=(cx, cy + 12 * u), base=(cx, cy + 70 * u), s=u / 4, seed=11)


def woman_seat_sprite(X, Z):
    cx, cy = pb(X, 1.05, Z)
    u = FB / Z / 100
    return cropl(layer(lambda d: draw_woman(d, cx, cy, u, legs=False)))


def back_setup_common(sc, woman=False, fog=0.0, jordan_kw=None):
    shell, mask = bus_shell()
    rows = []
    for Z in ROWS[::-1]:
        items = []
        people = [(i, X) for i, (X, z) in enumerate(P_SEATS) if z == Z]
        items.append(("seat", seat_front_layer(-1, Z), Z))
        items.append(("seat", seat_front_layer(1, Z), Z))
        for i, X in people:
            items.append(("p", passenger_sprite(i, X, Z), Z))
        if woman and abs(Z - 3.6) < 0.01:
            items.append(("w", woman_seat_sprite(0.62, 3.6), Z))
        if abs(Z - J_SEAT[1]) < 0.01:
            items.append(("j", None, Z))
        items.append(("pole", pole_layer(-1, Z), Z))
        items.append(("pole", pole_layer(1, Z), Z))
        rows.append(items)
    return {"shell": shell, "mask": mask, "out": outside_img(5, fog), "rows": rows,
            "jr": jordan_rig(**(jordan_kw or {})), "lamp": glow_sprite(60, (255, 220, 150)),
            "wrain": make_rain(8, 300, 90, 600, 10, 30, slant=0.0, w=2)}


def back_compose(st, t, light=1.0, stand=0.0, people_a=1.0, moving=True, jordan=True):
    out = st["out"].copy()
    if moving:                                                                     # streetlights sliding past
        for k in range(3):
            z = 1.2 + ((t * 3.0 + k * 2.1) % 6.0)
            for sx in (-1, 1):
                x, y = pb(sx * 1.9, 2.4, z)
                paste_glow(out, st["lamp"], x, y, 3.0 / z, 0.8)
    paste_rain(out, st["wrain"], t)
    img = st["shell"].copy()
    img.paste(out, (0, 0), st["mask"])
    for items in st["rows"]:
        for kind, spr, Z in items:
            if kind == "seat" or kind == "pole":
                pastes(img, spr)
            elif kind in ("p", "w"):
                if people_a > 0 and spr:
                    pastes(img, spr, 0, -stand * 0.42 * FB / Z, people_a)
            elif kind == "j" and jordan:
                st["jr"].paste(img, t)
    img = bus_grade(img)
    if light < 1:
        dark = Image.blend(Image.new("RGB", (W, H), (4, 6, 14)), img, 0.16)
        glass = Image.new("RGB", (W, H), (30, 44, 80))
        dark.paste(glass, (0, 0), st["mask"].point(lambda v: v // 6))
        img = Image.blend(dark, img, max(0.0, light))
    return img


def light_flicker(t, seed, t_out=None):
    """1 = lights on; flickers before t_out, then off."""
    if t_out is not None and t >= t_out:
        return 0.0
    rng = random.Random(seed * 1000 + int(t * 14))
    if t_out is not None and t > t_out - 1.4 and rng.random() < 0.45:
        return rng.choice([0.0, 0.3, 0.6])
    if rng.random() < 0.04:
        return 0.55
    return 1.0


# ---------------------------------------------------------------- route map close-up
MAP_X = [110, 290, 470, 650, 830]
MAP_Y = 400


def map_label(text, col, size=44, box=None):
    f = heavy(size)
    w_ = int(f.getlength(text)) + 40
    im = Image.new("RGBA", (w_, size + 30), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if box:
        d.rounded_rectangle((0, 0, w_ - 1, size + 29), 10, fill=box)
    d.text((20, (size + 30) / 2), text, font=f, fill=col, anchor="lm")
    return im.rotate(38, expand=True, resample=Image.BICUBIC)


def map_panel(new=0.0, mine=0.0, t=0.0):
    PW, PH_ = W, 560
    im = Image.new("RGBA", (PW * SS, PH_ * SS), (0, 0, 0, 0))
    d = SD(im)
    d.rect((20, 20, PW - 20, PH_ - 20), (20, 22, 26), r=18)
    d.rect((34, 34, PW - 34, PH_ - 34), (228, 236, 214), r=12)
    d.text((70, 480), "ROUTE 9", ("heavy", 34), (196, 36, 44), anchor="lm")
    d.text((PW - 70, 480), "LAST BUS", ("bold", 28), (70, 80, 70), anchor="rm")
    d.line([(MAP_X[0], MAP_Y), (MAP_X[4] + 120, MAP_Y)], (40, 120, 70), 14)
    d.poly([(MAP_X[4] + 120, MAP_Y - 22), (MAP_X[4] + 160, MAP_Y), (MAP_X[4] + 120, MAP_Y + 22)], (40, 120, 70))
    stops = [MAP_X[0], MAP_X[1], MAP_X[2], MAP_X[4]]
    for x in stops:
        d.circ(x, MAP_Y, 26, (40, 120, 70))
        d.circ(x, MAP_Y, 15, (255, 255, 255))
    im = im.resize((PW, PH_), Image.LANCZOS)
    for x, name in zip(stops, STOPS):
        box = (255, 210, 63) if name == STOPS[3] and mine > 0 else None
        lb = map_label(name, (30, 34, 30), box=box)
        im.paste(lb, (int(x - 30), int(MAP_Y - 40 - lb.height)), lb)
    if new > 0:
        x = MAP_X[3]
        lay = Image.new("RGBA", (PW, PH_), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lay)
        ld.ellipse((x - 28, MAP_Y - 28, x + 28, MAP_Y + 28), fill=(230, 30, 44))
        ld.ellipse((x - 14, MAP_Y - 14, x + 14, MAP_Y + 14), fill=(255, 220, 220))
        lb = map_label(NEW_STOP, (230, 30, 44))
        lay.paste(lb, (int(x - 30), int(MAP_Y - 40 - lb.height)), lb)
        lay = colored_glow(lay, (255, 30, 50), radius=18, strength=1.4 * (0.75 + 0.25 * math.sin(t * 7)))
        lay = with_alpha(lay, min(1, new))
        im.paste(lay, ((PW - lay.width) // 2, (PH_ - lay.height) // 2), lay)
    return im


def map_bg():
    shell, _ = bus_shell()
    return darken(blur(bus_grade(shell), 26), 0.5)


def mapcut_frame(img_bg, panel, t0, t):
    img = img_bg.copy()
    k = t - t0
    s = 0.92 + 0.08 * (1 - (1 - min(1, k / 0.3)) ** 3)
    p = panel.resize((int(panel.width * s), int(panel.height * s)), Image.BILINEAR) if s != 1 else panel
    img.paste(p, (int(W / 2 - p.width / 2), int(820 - p.height / 2)), p)
    return img


def seated_setup(sc):
    v = sc.visual
    st = back_setup_common(sc)
    st.update({"t_map": sc.cue(v.get("map_at"), 2.0), "t_mine": sc.cue(v.get("mine"), 3.0), "mbg": map_bg(),
               "p0": map_panel(), "p1": map_panel(mine=1.0), "focus": pb(*(0.66, 1.4, 2.6))})
    return st


def seated_frame(st, sc, t, f):
    if t < st["t_map"]:
        return back_compose(st, t, light_flicker(t, 3))
    return mapcut_frame(st["mbg"], st["p1"] if t >= st["t_mine"] and int((t - st["t_mine"]) * 4) % 2 == 0 or t >= st["t_mine"] + 1.0
                        else st["p0"], st["t_map"], t)


def blackout_setup(sc):
    st = back_setup_common(sc)
    st.update({"t_out": sc.cue(sc.visual.get("out"), 3.0), "focus": (540, 860)})
    return st


def blackout_frame(st, sc, t, f):
    return back_compose(st, t, light_flicker(t, 6, st["t_out"]), moving=t < st["t_out"] - 1.6)


def newstop_setup(sc):
    v = sc.visual
    st = back_setup_common(sc)
    st.update({"t_on": sc.cue(v.get("on"), 1.0), "t_cut": sc.cue(v.get("cut"), 1.8), "t_new": sc.cue(v.get("new"), 2.5),
               "mbg": map_bg(), "focus": (540, 820)})
    return st


def newstop_frame(st, sc, t, f):
    if t < st["t_cut"]:
        return back_compose(st, t, 0.0 if t < st["t_on"] else 1.0, moving=False)
    nw = min(1, max(0, (t - st["t_new"]) / 0.12))
    return mapcut_frame(st["mbg"], map_panel(new=nw, t=t), st["t_cut"], t)


# ---------------------------------------------------------------- inside (looking forward): the woman walks up
EYE_F, VPF = 1.22, (540, 760)


def pf(X, h, Z):
    return pb(X, h, Z, EYE_F, VPF)


def front_shell(fog=0.0):
    img, d = canvas()
    q = lambda *pts: [pf(*p) for p in pts]   # noqa: E731
    FZ = 6.2
    d.poly(q((-1.25, 0, 0.6), (1.25, 0, 0.6), (1.25, 0, FZ), (-1.25, 0, FZ)), FLOOR_C)
    d.poly(q((-0.42, 0, 0.6), (0.42, 0, 0.6), (0.42, 0, FZ), (-0.42, 0, FZ)), (78, 82, 76))
    d.poly(q((-1.25, 2.3, 0.6), (1.25, 2.3, 0.6), (1.25, 2.3, FZ), (-1.25, 2.3, FZ)), CEIL)
    for sx in (-1, 1):
        d.poly(q((sx * 1.25, 0, 0.6), (sx * 1.25, 0, FZ), (sx * 1.25, 2.3, FZ), (sx * 1.25, 2.3, 0.6)), WALL)
        d.poly(q((sx * 1.25, 1.0, 0.7), (sx * 1.25, 1.0, 4.6), (sx * 1.25, 1.92, 4.6), (sx * 1.25, 1.92, 0.7)), (14, 18, 30))
        d.poly(q((sx * 0.35, 2.3, 0.7), (sx * 0.53, 2.3, 0.7), (sx * 0.53, 2.3, FZ), (sx * 0.35, 2.3, FZ)), LIGHT_C)
        d.line(q((sx * 0.55, 1.88, 0.7), (sx * 0.55, 1.88, FZ)), POLE, 9)
    d.rect(pf(-1.25, 2.3, FZ) + pf(1.25, 0, FZ), (40, 44, 50))                    # front
    d.rect(pf(-1.1, 2.0, FZ) + pf(1.1, 1.0, FZ), (60, 66, 76) if not fog else (120, 126, 134))   # windshield
    d.rect(pf(-1.25, 1.0, FZ) + pf(1.25, 0.6, FZ), (24, 26, 30))                  # dashboard
    d.rect(pf(0.62, 2.1, 4.9) + pf(1.24, 0.02, 4.9), (24, 30, 34))                # front door opening
    d.rect(pf(0.68, 2.0, 4.9) + pf(1.18, 0.1, 4.9), (40, 52, 70))
    x0, y0 = pf(-0.75, 1.55, 5.6)
    d.circ(x0, y0, 34, D_COAT)                                                     # the driver's back, far away
    d.ell((x0 - 30, y0 - 50, x0 + 30, y0 - 18), (24, 28, 44))
    d.rect((x0 - 62, y0 + 20, x0 + 62, y0 + 140), D_COAT, r=30)
    return down(img)


def seat_back_layer(side, Z, people=()):
    """Seat seen from behind (looking forward), with the back of a rider's head if any."""
    def dr(d):
        x0, x1 = (-1.2, -0.42) if side < 0 else (0.42, 1.2)
        for i, X in people:
            cx, cy = pf(X, 1.18, Z + 0.1)
            draw_passenger(d, cx, cy, FB / (Z + 0.1) / 100, i, back=True)
        d.part(None)
        bt = pf(x0, 1.08, Z - 0.2)
        bb = pf(x1, 0.42, Z - 0.2)
        k = FB / Z
        d.rect((bt[0], bt[1], bb[0], bb[1]), SEAT_D, r=0.1 * k)
        d.rect((bt[0], bt[1], bb[0], bt[1] + 0.06 * k), SEAT, r=0.06 * k)
        hx = pf((x0 + x1) / 2, 1.12, Z - 0.22)
        d.line([(hx[0] - 0.14 * k, hx[1] + 0.02 * k), (hx[0] - 0.14 * k, hx[1] - 0.04 * k), (hx[0] + 0.14 * k, hx[1] - 0.04 * k),
                (hx[0] + 0.14 * k, hx[1] + 0.02 * k)], (190, 194, 196), max(2, 0.025 * k))
        x, ya = pf(side * 0.42, 2.3, Z - 0.3)
        _, yb = pf(side * 0.42, 0, Z - 0.3)
        kk = FB / (Z - 0.3)
        d.rect((x - 0.02 * kk, ya, x + 0.02 * kk, yb), POLE)
    return cropl(layer(dr))


def womanwalk_setup(sc):
    v = sc.visual
    shell = front_shell()
    rows = []
    riders = {(-1, 3.4): [(0, -0.9)], (1, 2.4): [(2, 0.9)], (-1, 1.4): [(3, -0.62)]}
    for Z in (4.4, 3.4, 2.4, 1.4):
        rows.append((Z, [seat_back_layer(s, Z, riders.get((s, Z), ())) for s in (-1, 1)]))
    rigs = {}
    return {"shell": shell, "rows": rows, "t_walk": sc.cue(v.get("walk"), 1.6), "end": sc.voice_end - 0.2,
            "rigs": rigs, "hands": cropl(layer(lambda d: [d.ell((180, 1700, 330, 1800), J_SKIN), d.ell((750, 1700, 900, 1800), J_SKIN)])),
            "rain": make_rain(9, 160, 120, 2000, 20, 50), "focus": (540, 700)}


def woman_at(st, Z, X):
    """Rig for the woman at depth Z (cached by rounded depth)."""
    key = round(Z, 1), round(X, 2)
    if key not in st["rigs"]:
        cx, cy = pf(X, 1.33, key[0])
        u = FB / key[0] / 100
        st["rigs"][key] = Rig(lambda d, closed=False, **k: draw_woman(d, cx, cy, u, closed=closed),
                              neck=(cx, cy + 10 * u), base=(cx, cy + 120 * u), s=u / 4, seed=21)
    return st["rigs"][key]


def womanwalk_frame(st, sc, t, f):
    img = st["shell"].copy()
    # walk: board at the door (Z 4.9) -> up the aisle -> right in front of the camera
    t0, t1 = 0.4, st["end"]
    p = min(1, max(0, (t - t0) / max(0.5, t1 - t0)))
    if t < t0:
        Z, X = 4.9, 0.95
    elif p < 0.15:
        Z, X = 4.9 - 0.5 * p / 0.15, 0.95 - 0.95 * p / 0.15
    else:
        q = (p - 0.15) / 0.85
        Z, X = 4.4 - 3.25 * (1 - (1 - q) ** 1.6), 0.0
    bob = abs(math.sin(t * 5.5)) * 0.02 if 0 < p < 1 else 0
    drawn = False
    for Zr, (l, r) in st["rows"]:
        if not drawn and Z >= Zr - 0.25:
            woman_at(st, Z, X).paste(img, t, G=m_move(0, -bob * FB / Z))
            drawn = True
        pastes(img, l)
        pastes(img, r)
    if not drawn:
        woman_at(st, Z, X).paste(img, t, G=m_move(0, -bob * FB / Z))
    pastes(img, st["hands"])
    return bus_grade(img)


# ---------------------------------------------------------------- close-ups
def bus_blur_bg(view="front", k=0.55):
    sh = front_shell() if view == "front" else bus_shell()[0]
    return darken(blur(bus_grade(sh), 18), k)


def womanclose_setup(sc):
    bg = bus_blur_bg("front", 0.6)
    rig = Rig(lambda d, closed=False, **k: draw_woman(d, 540, 760, 22, closed=closed, legs=False, **k),
              neck=(540, 760 + 220), base=(540, 760 + 1500), s=3.0, seed=23, tilt=2.0)
    drops = [(540 + x * 22, 760 - 4 * 22, random.Random(i).uniform(0, 1.2)) for i, x in enumerate((-15, -9, -2, 6, 12))]
    return {"bg": bg, "rig": rig, "drops": drops, "focus": (540, 800)}


def womanclose_frame(st, sc, t, f):
    img = st["bg"].copy()
    st["rig"].paste(img, t)
    d = ImageDraw.Draw(img, "RGBA")
    for x, y, ph in st["drops"]:                                                  # drips falling off her hat
        k = (t + ph) % 1.2
        if k > 0.5:
            yy = y + 1400 * (k - 0.5) ** 2
            d.ellipse((x - 7, yy - 11, x + 7, yy + 11), fill=(200, 222, 250, 200))
    return bus_grade(img)


def behind_setup(sc):
    v = sc.visual
    bg = bus_blur_bg("back", 0.55)
    jr = Rig(lambda d, closed=False, **k: draw_jordan(d, 460, 860, 11, closed=closed, eyes="wide", arms="grip", mouth="tight", **k),
             neck=(460, 860 + 130), base=(460, 860 + 800), s=2.6, seed=31, scared=True)
    w_stand = Rig(lambda d, closed=False, **k: draw_woman(d, 900, 600, 13, closed=closed, legs=False),
                  neck=(900, 730), base=(900, 1700), s=2.0, seed=33)
    w_sit = Rig(lambda d, closed=False, **k: draw_woman(d, 690, 610, 9.5, closed=closed, legs=False),
                neck=(690, 705), base=(690, 1300), s=1.6, seed=34)
    puff = glow_sprite(40, (235, 240, 250), 0.9)
    return {"bg": bg, "jr": jr, "ws": w_stand, "wsit": w_sit, "puff": puff, "t_sat": sc.cue(v.get("sat"), 2.5),
            "t_no": sc.cue(v.get("no"), 0.4), "focus": (520, 800)}


def behind_frame(st, sc, t, f):
    img = st["bg"].copy()
    sat = t >= st["t_sat"]
    if sat:
        a = min(1, (t - st["t_sat"]) / 0.3)
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        st["wsit"].paste(lay, t)
        img.paste(with_alpha(lay, a), (0, 0), with_alpha(lay, a))
    k = t - st["t_no"]
    G = m_rot(4.0 * math.sin(k * 16) * max(0, 1 - k / 0.9), 460, 1300) if 0 <= k < 0.9 else None
    st["jr"].paste(img, t, G=G)
    if sat:                                                                        # her breath on his neck
        for j in range(3):
            q = ((t - st["t_sat"]) * 0.7 + j / 3) % 1.0
            paste_glow(img, st["puff"], 660 - 110 * q, 690 + 140 * q, 0.6 + 0.9 * q, 0.5 * math.sin(math.pi * q))
    else:
        st["ws"].paste(img, t)
    return bus_grade(img)


def phone_reflection(lights):
    PW, PH_ = 340, 600
    im = Image.new("RGBA", (PW, PH_), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, PW, PH_), 44, fill=(16, 16, 20))
    d.rounded_rectangle((14, 14, PW - 14, PH_ - 14), 34, fill=(10, 12, 18))
    if lights > 0:                                                                 # two headlights, right behind the bus
        g = Image.new("RGBA", (PW, PH_), (0, 0, 0, 0))
        gd = ImageDraw.Draw(g)
        for x in (110, 230):
            r = 22 + 18 * lights
            gd.ellipse((x - r, 250 - r, x + r, 250 + r), fill=(255, 250, 220, int(255 * min(1, lights))))
        g = Image.alpha_composite(blur(g, 18), g)
        m = Image.new("L", (PW, PH_), 0)
        ImageDraw.Draw(m).rounded_rectangle((14, 14, PW - 14, PH_ - 14), 34, fill=255)
        im.paste(g, (0, 0), ImageChops.multiply(g.getchannel("A"), m))
    d.polygon([(40, 30), (140, 30), (40, 200)], fill=(255, 255, 255, 18))
    return im


def backwindow_setup(sc):
    v = sc.visual
    bg = bus_blur_bg("back", 0.5)
    t_l, t_s = sc.cue(v.get("lights"), 0.6), sc.cue(v.get("snap"), sc.voice_end - 0.5)

    def draw(d, closed=False, look=(0, 0)):
        draw_jordan(d, 540, 640, 12.5, closed=closed, eyes="wide", look=look, arms="none", mouth="tight")
    jr = Rig(draw, neck=(540, 640 + 150), base=(540, 640 + 900), s=2.8, seed=41, scared=True)
    hand = cropl(layer(lambda d: [d.ell((640, 1330, 800, 1450), J_SKIN), d.rect((630, 1310, 700, 1500), HOODIE_D, r=30)]))
    return {"bg": bg, "jr": jr, "t_l": t_l, "t_s": t_s, "hand": hand, "rim": glow_sprite(260, (255, 246, 210)),
            "phones": {}, "focus": (560, 800)}


def backwindow_frame(st, sc, t, f):
    img = st["bg"].copy()
    lt = min(1, max(0, (t - st["t_l"]) / 0.8))
    if lt > 0:                                                                     # light floods in from the back
        paste_glow(img, st["rim"], 540, 560, 1.6 + 0.4 * lt, 0.5 * lt)
    if t < st["t_s"]:
        p = min(1, max(0, (t - st["t_l"]) / max(0.4, st["t_s"] - st["t_l"])))
        look = (-0.4 - 0.6 * p * p, -0.2 * p)                                      # eyes creep toward the back...
    else:
        look = (0.15, 0.6)                                                         # ...and snap forward
    st["jr"].paste(img, t, look=(round(look[0], 1), round(look[1], 1)))
    key = round(lt, 1)
    if key not in st["phones"]:
        st["phones"][key] = phone_reflection(key)
    ph = st["phones"][key].rotate(-8, expand=True, resample=Image.BICUBIC)
    dx, dy = tremble(t, 77, 4)
    img.paste(ph, (int(650 + dx), int(1000 + dy)), ph)
    pastes(img, st["hand"], dx, dy)
    return bus_grade(img)


# ---------------------------------------------------------------- the driver's hand, the sign, the mirror
def cab_back(fog=0.0, lamp=False, rain=True):
    img, d = canvas()
    d.rect((0, 0, W, H), (22, 24, 28))
    d.rect((0, 0, W, 300), (40, 42, 44))
    d.rect((40, 460, 1040, 1080), (30, 34, 40), r=30)
    if fog:
        d.grad((60, 480, 1020, 1060), (126, 132, 140), (96, 102, 110), r=24)
    else:
        d.grad((60, 480, 1020, 1060), (10, 12, 22), (26, 28, 40), r=24)
        for x, col in ((260, (255, 200, 120)), (780, (255, 120, 90))):
            d.circ(x, 900, 10, col)
    d.rect((0, 1060, W, 1300), (18, 20, 24))                                        # dashboard
    for i, (x, col) in enumerate(((560, (80, 255, 140)), (610, (255, 180, 40)), (660, (80, 160, 255)), (720, (255, 60, 60)))):
        d.circ(x, 1110, 9, col)
    d.rect((0, 1300, W, H), (52, 56, 54))
    img = down(img)
    for i, (x, col) in enumerate(((560, (80, 255, 140)), (610, (255, 180, 40)), (660, (80, 160, 255)))):
        glow(img, x, 1110, 40, col, 0.4)
    if lamp:
        glow(img, 790, 600, 220, (255, 220, 150), 0.5)
    return img


def card_sprite(w=300):
    h = int(w * 0.62)
    im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = SD(im)
    d.rect((0, 0, w, h), (230, 230, 220), r=w * 0.06)
    d.rect((4, 4, w - 4, h - 4), CREAM, r=w * 0.05)
    d.rect((4, 4, w - 4, h * 0.26), CARD_RED, r=w * 0.05)
    d.text((w / 2, h * 0.15), "RIDER RULES", ("heavy", w * 0.09), (255, 255, 255))
    for k in range(3):
        d.rect((w * 0.1, h * (0.38 + 0.17 * k), w * (0.85 - 0.1 * k), h * (0.38 + 0.17 * k) + h * 0.05), (120, 110, 100))
    d.poly([(w * 0.55, 4), (w * 0.75, 4), (w * 0.4, h - 4), (w * 0.2, h - 4)], (255, 255, 255, 50))
    return im.resize((w, h), Image.LANCZOS)


def hand_setup(sc):
    v = sc.visual
    back = cab_back()
    drv = Rig(lambda d, closed=False, **k: draw_driver_back(d, 330, 700, 11), neck=(330, 820), base=(330, 2000),
              s=2.0, seed=51, blink=False, order=("body", "head"), tilt=0.4)
    def arm(d):
        d.line([(520, 880), (600, 980), (650, 1050)], D_COAT, 84)
        d.line([(520, 880), (600, 980)], D_COAT_D, 30)
    def glove(d):
        d.ell((600, 990, 790, 1160), GLOVE)
        for k in range(4):
            d.rect((730 + k * 4, 990 + k * 36, 860 + k * 6, 1030 + k * 36), GLOVE, r=18)
            d.line([(752 + k * 4, 997 + k * 36), (838 + k * 6, 997 + k * 36)], GLOVE_L, 5)
        d.ell((620, 1000, 700, 1070), GLOVE_L)
    return {"back": back, "drv": drv, "arm": cropl(layer(arm)), "glove": cropl(layer(glove)), "card": card_sprite(380),
            "t_give": sc.cue(v.get("give"), 1.5), "rains": [make_rain(12, 260, 110, 900, 20, 50, slant=0.0)],
            "mask": Image.new("L", (W, H), 0), "focus": (760, 1000)}


def hand_frame(st, sc, t, f):
    img = st["back"].copy()
    m = st["mask"].copy()
    ImageDraw.Draw(m).rounded_rectangle((60, 480, 1020, 1060), 24, fill=255)
    paste_rain(img, st["rains"][0], t, mask=m)
    d = ImageDraw.Draw(img)
    a = math.radians(-60 + 70 * (0.5 + 0.5 * math.sin(t * 2.6)))                  # wiper
    d.line((250, 1060, 250 + 560 * math.cos(a), 1060 - 560 * abs(math.sin(a))), fill=(14, 14, 16), width=14)
    st["drv"].paste(img, t)
    p = min(1, max(0, (t - (st["t_give"] - 0.5)) / 0.6))
    e = 1 - (1 - p) ** 3
    G = m_move(-180 * (1 - e), -120 * (1 - e))
    for spr in (st["arm"], st["glove"]):
        im, (x, y) = spr
        paste_affine(img, im.convert("RGBa"), (x, y), G)
    card = st["card"].rotate(14, expand=True, resample=Image.BICUBIC)
    img.paste(card, (int(630 - 180 * (1 - e)), int(870 - 120 * (1 - e))), card)
    for spr in (st["glove"],):                                                     # fingers over the card
        im, (x, y) = spr
        fing = im.crop((max(0, 730 - x), 0, im.width, im.height))
        paste_affine(img, fing.convert("RGBa"), (x + max(0, 730 - x), y), G)
    st["drv"].paste  # head is pasted above
    return img


LED = (255, 150, 40)


def led_sign(text, w=800, h=110, col=LED):
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    size = 64
    while mono(size).getlength(text) > w - 50:
        size -= 2
    d.text((w / 2, h / 2), text, font=mono(size), fill=col, anchor="mm")
    dots = Image.new("L", (w, h), 0)
    dd = ImageDraw.Draw(dots)
    for y in range(0, h, 5):
        for x in range(0, w, 5):
            dd.rectangle((x, y, x + 3, y + 3), fill=255)
    im.putalpha(ImageChops.multiply(im.getchannel("A"), dots))
    return colored_glow(im, col, radius=10, strength=1.2)


def sign_setup(sc):
    v = sc.visual
    back = cab_back(fog=1.0)
    d = ImageDraw.Draw(back)
    d.rounded_rectangle((130, 320, 950, 450), 12, fill=(8, 6, 6))
    drv = Rig(lambda d, closed=False, **k: draw_driver_back(d, 300, 900, 8.5), neck=(300, 990), base=(300, 2000),
              s=1.6, seed=52, blink=False, order=("body", "head"), tilt=0.4)
    return {"back": back, "drv": drv, "s0": led_sign("ROUTE 9 - LAST BUS"), "s1": led_sign("NEXT STOP: " + NEW_STOP, col=(255, 70, 50)),
            "t_flip": sc.cue(v.get("flip"), 1.0), "lamp": glow_sprite(120, (255, 220, 160)), "focus": (540, 500)}


def sign_frame(st, sc, t, f):
    img = st["back"].copy()
    rng = random.Random(int(t * 12))
    lv = 0.25 if rng.random() < 0.25 else 0.9                                      # the one streetlamp flickers
    d = ImageDraw.Draw(img)
    d.rectangle((806, 560, 816, 1060), fill=(70, 74, 80))
    d.rectangle((760, 556, 812, 570), fill=(70, 74, 80))
    paste_glow(img, st["lamp"], 770, 580, 1.0, lv)
    fogl = Image.new("RGBA", (W, H), (150, 156, 164, 0))
    a = Image.new("L", (W, H), 0)
    ImageDraw.Draw(a).rounded_rectangle((60, 480, 1020, 1060), 24, fill=int(60 + 30 * math.sin(t * 1.3)))
    fogl.putalpha(a)
    img.paste(fogl, (0, 0), fogl)
    st["drv"].paste(img, t)
    k = t - st["t_flip"]
    if k < 0:
        sp = st["s0"]
    else:
        sp = st["s1"] if k > 0.12 else st["s0"]
        if k < 0.24:                                                               # flips
            sq = abs(math.cos(math.pi * k / 0.24))
            sp = sp.resize((sp.width, max(2, int(sp.height * sq))))
    img.paste(sp, (int(540 - sp.width / 2), int(385 - sp.height / 2)), sp)
    return img


def outside_window_scene(a_people=1.0, step=0.0):
    img, d = canvas()
    d.rect((0, 0, W, H), WALL)
    for x0, x1 in ((60, 520), (560, 1020)):
        d.grad((x0, 360, x1, 1180), (126, 132, 142), (90, 96, 106))
    img = down(img)
    glow(img, 800, 470, 200, (255, 220, 150), 0.5)
    return img


def standup_setup(sc):
    v = sc.visual
    st = back_setup_common(sc, woman=True)
    win = outside_window_scene()
    d = ImageDraw.Draw(win)
    d.rectangle((790, 470, 800, 1180), fill=(70, 74, 80))
    figs = []                                                                       # far to near
    spots = [(170, 620, 2.6, 0), (930, 600, 2.4, 3), (420, 650, 3.2, 1), (700, 660, 3.4, 4), (330, 700, 4.4, 2)]
    for x, y, u, i in spots:
        figs.append(cropl(layer(lambda d, x=x, y=y, u=u, i=i: draw_passenger(d, x, y, u, i))))
    figs.append(cropl(layer(lambda d: draw_woman(d, 790, 760, 6.2, legs=False))))
    fogl = Image.new("RGBA", (W, H), (140, 146, 156, 0))
    fa = Image.new("L", (W, H), 0)
    ImageDraw.Draw(fa).rectangle((0, 0, W, H), fill=70)
    fogl.putalpha(fa)
    frame = layer(lambda d: [d.rect((0, 0, W, 360), WALL), d.rect((0, 1180, W, H), WALL_D), d.rect((0, 0, 60, H), WALL),
                             d.rect((1020, 0, W, H), WALL), d.rect((520, 0, 560, H), (120, 126, 110)),
                             d.rect((0, 1180, W, 1210), (100, 106, 92)), d.rect((0, 340, W, 362), (100, 106, 92))])
    rain = make_rain(15, 200, 90, 300, 10, 30, slant=0.0, w=2)
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).rectangle((60, 360, 1020, 1180), fill=255)
    st.update({"win": win, "figs": figs, "fog": fogl, "wframe": frame, "wrain2": rain, "wmask": m,
               "t_stand": sc.cue(v.get("stand"), 1.0), "t_cut": sc.cue(v.get("cut"), 3.0), "t_turn": sc.cue(v.get("turn"), 3.6),
               "t_off": sc.cue("off", 2.6), "focus": (540, 860)})
    return st


def standup_frame(st, sc, t, f):
    if t < st["t_cut"]:
        stand = min(1, max(0, (t - st["t_stand"]) / 0.25))                         # all at the same time
        pa = 1.0 - min(1, max(0, (t - st["t_off"]) / 0.5))
        return back_compose(st, t, 1.0, stand=stand, people_a=pa, moving=False)
    img = st["win"].copy()
    tu = min(1, max(0, (t - st["t_turn"]) / 0.3))
    for spr in st["figs"]:                                                         # they turn... and stare
        im, (x, y) = spr
        sp = im if tu >= 1 else im.transform(im.size, Image.AFFINE, (1 / max(0.05, tu), 0, im.width / 2 * (1 - 1 / max(0.05, tu)), 0, 1, 0))
        dk = darken(sp.convert("RGB"), 0.35 + 0.65 * tu)
        dk.putalpha(sp.getchannel("A"))
        img.paste(dk, (x, y), dk)
    img.paste(st["fog"], (0, 0), st["fog"])
    paste_rain(img, st["wrain2"], t, mask=st["wmask"])
    img.paste(st["wframe"], (0, 0), st["wframe"])
    return bus_grade(img)


def mirror_setup(sc):
    v = sc.visual
    back = cab_back(fog=1.0)
    MW, MH = 760, 330
    def face(d, smile):
        cx, cy = 380, 210
        d.rect((0, 0, MW, MH), (30, 34, 40))
        d.ell((cx - 140, cy - 120, cx + 140, cy + 190), (22, 20, 22))               # face in shadow
        d.ell((cx - 175, cy - 130, cx + 175, cy - 40), (14, 16, 26))                # cap brim pulled low
        d.ell((cx - 140, cy - 230, cx + 140, cy - 60), (18, 20, 32))
        d.rect((0, MH - 30, MW, MH), D_COAT)
        if smile > 0:                                                              # the faint smile
            d.arc((cx - 70, cy + 10, cx + 70, cy + 70 + 20 * smile), 20, 160, (150, 120, 110, int(90 + 120 * smile)), 6)
    def mirror(smile):
        im = Image.new("RGBA", (MW * SS, MH * SS), (0, 0, 0, 0))
        face(SD(im), smile)
        im = im.resize((MW, MH), Image.LANCZOS)
        m = Image.new("L", (MW, MH), 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, MW, MH), 60, fill=255)
        out = Image.new("RGBA", (MW + 40, MH + 40), (0, 0, 0, 0))
        ImageDraw.Draw(out).rounded_rectangle((0, 0, MW + 40, MH + 40), 76, fill=(10, 10, 12))
        out.paste(im, (20, 20), m)
        ImageDraw.Draw(out).polygon([(120, 26), (260, 26), (140, MH + 10), (60, MH + 10)], fill=(255, 255, 255, 14))
        return out
    return {"back": back, "mirrors": [mirror(s / 4) for s in range(5)], "t_dark": sc.cue(v.get("dark"), 0.3),
            "dash": glow_sprite(150, (90, 255, 150)), "focus": (540, 560)}


def mirror_frame(st, sc, t, f):
    img = st["back"].copy()
    d = ImageDraw.Draw(img)
    d.rectangle((532, 300, 548, 380), fill=(20, 20, 22))
    p = min(1, max(0, (t - st["t_dark"] - 0.2) / 2.0))
    mr = st["mirrors"][int(round(p * 4))]
    img.paste(mr, (int(540 - mr.width / 2), 370), mr)
    if t >= st["t_dark"]:
        dark = Image.blend(Image.new("RGB", (W, H), (2, 3, 6)), img, 0.22)
        paste_glow(dark, st["dash"], 610, 1110, 0.55, 0.6)
        m = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m).ellipse((150, 300, 930, 760), fill=150)
        m = blur(m, 60)
        dark.paste(img, (0, 0), m)                                                 # the mirror stays faintly lit
        return dark
    return bus_grade(img)


# ---------------------------------------------------------------- rule card (laminated bus pass)
def pass_card():
    CW_, CH_ = 960, 1180
    im = Image.new("RGBA", (CW_ * SS, CH_ * SS), (0, 0, 0, 0))
    d = SD(im)
    d.rect((20, 30, CW_ - 10, CH_ - 4), (0, 0, 0, 90), r=56)
    d.rect((0, 0, CW_ - 20, CH_ - 30), (236, 234, 226), r=56)                       # laminate edge
    d.rect((18, 18, CW_ - 38, CH_ - 48), CREAM, r=44)
    d.rect((18, 18, CW_ - 38, 250), CARD_RED, r=44)
    d.rect((18, 200, CW_ - 38, 250), CARD_RED)
    d.circ(110, 134, 34, (236, 234, 226))                                            # punched hole
    d.circ(110, 134, 22, (60, 20, 24))
    d.text(((CW_ - 20) / 2 + 30, 108), "RIDER RULES", ("heavy", 92), (255, 255, 255))
    d.text(((CW_ - 20) / 2 + 30, 196), "ROUTE 9  ·  LAST BUS", ("bold", 36), (255, 220, 220))
    d.rect((60, CH_ - 160, CW_ - 80, CH_ - 152), (210, 200, 176))
    d.text((70, CH_ - 110), "VALID ONE RIDE ONLY", ("bold", 30), (150, 130, 110), anchor="lm")
    d.text((CW_ - 90, CH_ - 110), "No. 0009", ("mono", 30), (150, 130, 110), anchor="rm")
    im = im.resize((CW_, CH_), Image.LANCZOS)
    return im


def rulecard_setup(sc):
    v = sc.visual
    n = v["n"]
    bg = darken(blur(cab_back(), 22), 0.4)
    card = pass_card()
    f = heavy(58)
    lines_by_rule = [wrap(r, f, 800) for r in RULES]
    text = Image.new("RGBA", card.size, (0, 0, 0, 0))
    td = ImageDraw.Draw(text)
    spans, y = [], 330
    for ri, lines in enumerate(lines_by_rule[:n]):
        for ln in lines:
            td.text((80, y), ln, font=f, fill=(34, 30, 30), anchor="lm")
            spans.append((ri, 80, 80 + f.getlength(ln), y - 40, y + 40))
            y += 78
        y += 44
    t0 = sc.cue(v.get("write_from"), 0.6)
    return {"bg": bg, "card": card, "text": text, "spans": spans, "n": n, "t0": t0,
            "t1": max(t0 + 0.8, sc.voice_end - 0.45), "focus": (540, 860)}


def wrap(text, f, width):
    words, lines, cur = text.split(), [], ""
    for w_ in words:
        if cur and f.getlength(cur + " " + w_) > width:
            lines.append(cur)
            cur = w_
        else:
            cur = (cur + " " + w_).strip()
    lines.append(cur)
    return lines


def rulecard_frame(st, sc, t, f):
    img = st["bg"].copy()
    card = st["card"].copy()
    cur = [s for s in st["spans"] if s[0] == st["n"] - 1]
    tot = sum(s[2] - s[1] for s in cur)
    p = min(1, max(0, (t - st["t0"]) / (st["t1"] - st["t0"])))
    ink = p * tot
    mask = Image.new("L", card.size, 0)
    md = ImageDraw.Draw(mask)
    for ri, x0, x1, y0, y1 in st["spans"]:
        if ri < st["n"] - 1:
            md.rectangle((0, y0, card.width, y1), fill=255)
            continue
        wdt = x1 - x0
        if ink <= 0:
            break
        md.rectangle((0, y0, x0 + min(wdt, ink) + (40 if ink >= wdt else 0), y1), fill=255)
        ink -= wdt
    card.paste(st["text"], (0, 0), ImageChops.multiply(st["text"].getchannel("A"), mask))
    gl = Image.new("RGBA", card.size, (0, 0, 0, 0))                                 # laminate glare sweeps
    gx = -400 + ((t * 300) % 1800)
    ImageDraw.Draw(gl).polygon([(gx, 0), (gx + 160, 0), (gx - 240, card.height), (gx - 400, card.height)], fill=(255, 255, 255, 34))
    gl.putalpha(ImageChops.multiply(gl.getchannel("A"), card.getchannel("A")))
    card.paste(gl, (0, 0), gl)
    if st["n"] == 1:
        pop = min(1, t / 0.25)
        s = 0.88 + 0.12 * (1 - (1 - pop) ** 3)
    else:
        s = 1.0
    rot = card.rotate(-2, resample=Image.BICUBIC, expand=True)
    if s != 1:
        rot = rot.resize((int(rot.width * s), int(rot.height * s)), Image.BICUBIC)
    img.paste(rot, (int(540 - rot.width / 2), int(860 - rot.height / 2)), rot)
    return img



# =====================================================================
#  PART 2 ART + SCENE KINDS
# =====================================================================
def bigtext_setup(sc):
    v = sc.visual
    sp = render_markup(v["text"], 150, 960, stroke=0, shadow=False, line_h=1.0)
    return {"sp": colored_glow(sp, RED, radius=28, strength=1.0), "f0": int(sc.cue(v.get("at"), 0.05) * FPS),
            "focus": (540, 860)}


def bigtext_frame(st, sc, t, f):
    img = Image.new("RGB", (W, H), (3, 2, 5))
    paste_pop(img, st["sp"], W / 2, 860, f - st["f0"])
    return img


def recap_setup(sc):
    v = sc.visual
    raw = subprocess.run([FFMPEG, "-v", "error", "-ss", str(v["at"]), "-i", os.path.join(HERE, v["video"]),
                          "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
                         capture_output=True, check=True).stdout
    base = Image.open(io.BytesIO(raw)).convert("RGB").resize((W, H), Image.LANCZOS)
    scan = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(scan)
    for y in range(0, H, 4):
        sd.line([(0, y), (W, y)], fill=90, width=1)
    rng = np.random.default_rng(9)
    noise = [Image.fromarray((rng.random((H // 2, W // 2)) * 255).astype(np.uint8)).resize((W, H)).convert("RGB")
             for _ in range(3)]
    return {"base": base, "scan": scan, "noise": noise, "focus": (W / 2, H / 2),
            "label": render_markup("[PREVIOUSLY...]", 66, 900, stroke=10)}


def recap_frame(st, sc, t, f):
    rng = random.Random(f * 7 + 3)
    amt = 1.0 if f < 4 or f >= sc.n - 3 else (1.0 if rng.random() < 0.3 else 0.45)
    r, g, b = st["base"].split()
    dx = int(rng.uniform(8, 34) * amt)
    img = Image.merge("RGB", (ImageChops.offset(r, dx, 0), g, ImageChops.offset(b, -dx, rng.randint(-6, 6))))
    for _ in range(int(3 + 6 * amt)):                             # horizontal tears
        y0, hgt = rng.randrange(0, H - 40), rng.randint(12, 150)
        img.paste(img.crop((0, y0, W, y0 + hgt)), (int(rng.uniform(-130, 130) * amt), y0))
    if rng.random() < 0.25 * amt:                                 # frame roll
        img = ImageChops.offset(img, 0, rng.choice((-1, 1)) * rng.randint(30, 90))
    img = Image.blend(img, st["noise"][f % 3], 0.10 + 0.08 * amt)
    img = Image.blend(img, Image.new("RGB", (W, H), RED), 0.10)
    img.paste(BLACK, (0, 0, W, H), st["scan"])
    if f < 2:
        img = Image.blend(img, Image.new("RGB", (W, H), WHITE), 0.5 - 0.25 * f)
    lb = st["label"]
    jx, jy = (rng.randint(-10, 10), rng.randint(-4, 4)) if amt > 0.5 else (0, 0)
    img.paste(lb, (int(W / 2 - lb.width / 2) + jx, 300 + jy), lb)
    return img


class Sub:
    """A scene seen through a different visual dict (for kind="cut")."""
    def __init__(self, sc, visual):
        self._sc, self.visual = sc, visual

    def __getattr__(self, k):
        return getattr(self._sc, k)


def cut_setup(sc):
    v = sc.visual
    a, b = Sub(sc, v["a"]), Sub(sc, v["b"])
    sa, sb = KINDS[v["a"]["kind"]][0](a), KINDS[v["b"]["kind"]][0](b)
    return {"a": (a, sa, KINDS[v["a"]["kind"]][1]), "b": (b, sb, KINDS[v["b"]["kind"]][1]),
            "t": sc.cue(v.get("at"), sc.dur / 2), "focus": sa.get("focus", (540, 900))}


def cut_frame(st, sc, t, f):
    s_, d_, fn = st["a"] if t < st["t"] else st["b"]
    return fn(d_, s_, t, f)


DIM_K = 0.62                                       # the lights are dim since the driver left


def dim_bg(view="back"):
    return darken(bus_blur_bg(view, 0.55), DIM_K)


# ---------------------------------------------------------------- Jordan close-up
def jordanclose_setup(sc):
    v = sc.visual
    eyes = v.get("eyes", "wide")
    def draw(d, closed=False, eyes_=eyes):
        draw_jordan(d, 540, 820, 12, closed=closed, eyes=eyes_, arms=v.get("arms", "grip"), mouth="tight")
    jr = Rig(draw, neck=(540, 820 + 140), base=(540, 820 + 860), s=2.8, seed=61, scared=v.get("scared", False))
    return {"bg": dim_bg(), "jr": jr, "shake": sc.cue(v.get("shake"), None) if v.get("shake") is not None else None,
            "narrow": sc.cue(v.get("narrow"), None) if v.get("narrow") else None, "focus": (540, 760)}


def jordanclose_frame(st, sc, t, f):
    img = st["bg"].copy()
    G = None
    if st["shake"] is not None:
        k = t - st["shake"]
        if 0 <= k < 1.1:                                                           # shaking his head: no
            G = m_rot(4.5 * math.sin(k * 15) * (1 - k / 1.1), 540, 1400)
    kw = {}
    if st["narrow"] is not None:
        kw["eyes_"] = "narrow" if t >= st["narrow"] else "normal"
    st["jr"].paste(img, t, G=G, **kw)
    return darken(bus_grade(img), 0.9)


# ---------------------------------------------------------------- the card in his hand, rule 3 glowing
def cardhold_setup(sc):
    v = sc.visual
    card = pass_card()
    f = heavy(58)
    text = Image.new("RGBA", card.size, (0, 0, 0, 0))
    td = ImageDraw.Draw(text)
    y, r3 = 330, None
    for ri, rule in enumerate(RULES):
        lines = wrap(rule, f, 800)
        y0 = y
        for ln in lines:
            td.text((80, y), ln, font=f, fill=(34, 30, 30), anchor="lm")
            y += 78
        if ri == 2:
            r3 = (50, y0 - 50, 880, y - 30)
        y += 44
    hl = Image.new("RGBA", card.size, (0, 0, 0, 0))
    ImageDraw.Draw(hl).rounded_rectangle(r3, 18, fill=(255, 214, 60, 255))
    hl = colored_glow(hl, (255, 210, 63), radius=26, strength=1.2)
    hand = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    hd = SD(Image.new("RGBA", (1, 1)))
    hand = layer(lambda d: [d.rect((700, 1280, 960, 1500), HOODIE_D, r=60), d.ell((640, 1150, 860, 1360), J_SKIN),
                            d.rect((620, 1180, 720, 1250), J_SKIN, r=30)])
    return {"bg": dim_bg(), "card": card, "text": text, "hl": hl, "t_glow": sc.cue(v.get("glow"), 0.6),
            "hand": cropl(hand), "focus": (540, 860)}


def cardhold_frame(st, sc, t, f):
    img = st["bg"].copy()
    card = st["card"].copy()
    g = min(1, max(0, (t - st["t_glow"]) / 0.3)) * (0.8 + 0.2 * math.sin(t * 6))
    if g > 0:
        h = with_alpha(st["hl"], g * 0.75)
        card.paste(h, ((card.width - h.width) // 2, (card.height - h.height) // 2), h)
    card.paste(st["text"], (0, 0), st["text"])
    dx, dy = tremble(t, 5, 3)                                                       # his hand is shaking
    rot = card.rotate(4, resample=Image.BICUBIC, expand=True)
    rot = rot.resize((int(rot.width * 0.9), int(rot.height * 0.9)), Image.BICUBIC)
    img.paste(rot, (int(540 - rot.width / 2 + dx), int(800 - rot.height / 2 + dy)), rot)
    pastes(img, st["hand"], dx, dy)
    return img


# ---------------------------------------------------------------- the driver leaves
def driver_seat(d, x=330):
    d.rect((x - 150, 860, x + 150, 1460), (30, 34, 44), r=40)
    d.rect((x - 130, 880, x + 130, 1440), (44, 50, 64), r=34)
    d.rect((x - 70, 770, x + 70, 870), (30, 34, 44), r=24)


def driverleave_setup(sc):
    v = sc.visual
    back = cab_back(fog=1.0)
    d = ImageDraw.Draw(back)
    d.rounded_rectangle((130, 320, 950, 450), 12, fill=(8, 6, 6))
    seat = cropl(layer(lambda d: driver_seat(d)))
    drv = Rig(lambda d, closed=False, **k: draw_driver_back(d, 330, 820, 8.5), neck=(330, 910), base=(330, 1900),
              s=1.6, seed=52, blink=False, order=("body", "head"), tilt=0.4)
    door_open = cropl(layer(lambda d: [d.rect((880, 470, 1080, 1560), (24, 28, 32)),
                                       d.rect((900, 490, 1080, 1540), (150, 156, 164))]))
    door_shut = cropl(layer(lambda d: [d.rect((880, 470, 1080, 1560), (24, 28, 32)),
                                       d.rect((900, 490, 985, 1540), (110, 130, 128)),
                                       d.rect((995, 490, 1080, 1540), (110, 130, 128)),
                                       d.rect((910, 500, 975, 1530), (160, 176, 176, 200)),
                                       d.rect((1005, 500, 1080, 1530), (160, 176, 176, 200))]))
    return {"back": back, "seat": seat, "drv": drv, "do": door_open, "ds": door_shut,
            "sign": led_sign("NEXT STOP: " + NEW_STOP, col=(255, 70, 50)),
            "t_stand": sc.cue(v.get("stand"), 0.8), "t_walk": sc.cue(v.get("walk"), 1.8),
            "t_gone": sc.cue(v.get("gone"), 2.6), "t_shut": sc.cue(v.get("shut"), 3.0), "focus": (600, 900)}


def driverleave_frame(st, sc, t, f):
    img = st["back"].copy()
    img.paste(st["sign"], (int(540 - st["sign"].width / 2), int(385 - st["sign"].height / 2)), st["sign"])
    pastes(img, st["ds"] if t >= st["t_shut"] else st["do"])
    pastes(img, st["seat"])
    up = min(1, max(0, (t - st["t_stand"]) / 0.6))
    wk = min(1, max(0, (t - st["t_walk"]) / max(0.4, st["t_gone"] - st["t_walk"])))
    a = 1 - min(1, max(0, (t - st["t_gone"] + 0.25) / 0.35))
    if a > 0:
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        bob = abs(math.sin(t * 6)) * 14 * (0 < wk < 1)
        G = m_move(620 * wk * wk, -170 * up - bob) @ m_scale(1 - 0.25 * wk, 1 - 0.25 * wk, 330, 900)
        st["drv"].paste(lay, t, G=G)
        img.paste(lay, (0, 0), with_alpha(lay, a))
    return darken(bus_grade(img), 0.85)


# ---------------------------------------------------------------- faces pressed against the windows
def pressed_face(i, u, woman=False):
    """A gray face + two flat palms pressed against glass, centred in its own sprite."""
    size = int(60 * u)
    def dr(d):
        cx, cy = size / 2, size / 2
        for sx in (-1, 1):                                                         # palms flat on the glass
            hx = cx + sx * 21 * u
            d.ell((hx - 6 * u, cy - 2 * u, hx + 6 * u, cy + 12 * u), (190, 196, 200))
            for k in range(4):
                fx = hx + (k - 1.5) * 3 * u
                d.rect((fx - 1.3 * u, cy - 11 * u + abs(k - 1.5) * 1.5 * u, fx + 1.3 * u, cy + 2 * u), (190, 196, 200), r=1.3 * u)
        if woman:
            draw_woman(d, cx, cy, u, legs=False, arms="down")
        else:
            draw_passenger(d, cx, cy, u, i)
    im = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    dr(SD(im))
    im = im.resize((size, size), Image.LANCZOS)
    hl = Image.new("RGBA", im.size, (220, 230, 240, 0))                             # breath fog on the glass
    m = Image.new("L", im.size, 0)
    ImageDraw.Draw(m).ellipse((size * 0.3, size * 0.55, size * 0.7, size * 0.72), fill=110)
    hl.putalpha(blur(m, size * 0.04))
    im.alpha_composite(hl)
    return im


def faces_setup(sc):
    v = sc.visual
    shell, mask = bus_shell()
    rows = []
    for Z in ROWS[::-1]:
        items = [("seat", seat_front_layer(-1, Z), Z), ("seat", seat_front_layer(1, Z), Z)]
        if abs(Z - J_SEAT[1]) < 0.01:
            items.append(("j", None, Z))
        items += [("pole", pole_layer(-1, Z), Z), ("pole", pole_layer(1, Z), Z)]
        rows.append(items)
    faces = []
    spots = [(-1, 1.55, 0), (-1, 2.6, 1), (-1, 3.6, 2), (-1, 4.6, 3), (-1, 5.7, 4), (1, 1.55, 1), (1, 2.6, -1),
             (1, 3.6, 3), (1, 4.6, 0), (1, 5.7, 2)]
    for sx, z, i in spots:
        u = FB / z / 100 * 1.5
        faces.append((sx, z, pressed_face(max(0, i), u, woman=i < 0)))
    st = {"shell": shell, "mask": mask, "out": outside_img(5, v.get("fog", 0.8)), "rows": rows, "faces": faces,
          "jr": jordan_rig(eyes="wide", arms="grip"),
          "lamp": glow_sprite(60, (255, 220, 150)), "wrain": make_rain(8, 300, 90, 600, 10, 30, slant=0.0, w=2),
          "t_press": sc.cue(v.get("press"), 1.5) if v.get("press") else -1,
          "slide": sc.cue(v.get("slide"), None) if v.get("slide") is not None else None, "focus": (540, 760)}
    return st


def faces_frame(st, sc, t, f):
    out = st["out"].copy()
    for sx, z, im in st["faces"]:
        a, dz = 1.0, 0.0
        if st["slide"] is None:
            p = min(1, max(0, (t - st["t_press"] + 0.6) / 0.6)) if st["t_press"] >= 0 else 1
            sc_ = 0.82 + 0.18 * p                                                  # they lean in... and press
            a = 0.55 + 0.45 * p
        else:
            k = max(0, t - st["slide"])
            dz = 2.2 * k * k                                                        # sliding off, toward the back
            a = max(0, 1 - k / 1.4)
            sc_ = 1.0
        if a <= 0:
            continue
        zz = z + dz
        x, y = pb(sx * 1.25, 1.45, zz)
        s = sc_ * z / zz
        sp = im if abs(s - 1) < 0.01 else im.resize((max(2, int(im.width * s)), max(2, int(im.height * s))), Image.BILINEAR)
        sp = sp if a >= 1 else with_alpha(sp, a)
        out.paste(sp, (int(x - sp.width / 2 + sx * 10), int(y - sp.height / 2)), sp)
    paste_rain(out, st["wrain"], t)
    img = st["shell"].copy()
    img.paste(out, (0, 0), st["mask"])
    for items in st["rows"]:
        for kind, spr, Z in items:
            if kind == "j":
                st["jr"].paste(img, t, scared=True)
            else:
                pastes(img, spr)
    return darken(bus_grade(img), DIM_K + 0.15)


# ---------------------------------------------------------------- the empty driver's seat, the wheel turns
def wheel_sprite(r=300):
    im = Image.new("RGBA", (r * 2 * SS, r * 2 * SS), (0, 0, 0, 0))
    d = SD(im)
    d.circ(r, r, r - 4, (16, 16, 18))
    d.circ(r, r, r - 44, (0, 0, 0, 0))
    m = Image.new("L", im.size, 0)
    ImageDraw.Draw(m).ellipse((44 * SS, 44 * SS, (2 * r - 44) * SS, (2 * r - 44) * SS), fill=255)
    im.paste((0, 0, 0, 0), (0, 0), m)
    d = SD(im)
    for a in (90, 210, 330):
        x, y = r + math.cos(math.radians(a)) * (r - 40), r + math.sin(math.radians(a)) * (r - 40)
        d.line([(r, r), (x, y)], (22, 22, 26), 40)
    d.circ(r, r, 70, (26, 26, 30))
    d.circ(r, r, 30, (60, 60, 70))
    d.rect((r - 14, 18, r + 14, 60), (200, 40, 40), r=6)                           # marker on the rim
    return im.resize((r * 2, r * 2), Image.LANCZOS)


def ghostdrive_setup(sc):
    v = sc.visual
    back = cab_back(fog=1.0)
    seat = cropl(layer(lambda d: driver_seat(d, 300)))
    return {"back": back, "seat": seat, "wheel": wheel_sprite(), "t_start": sc.cue(v.get("start"), 1.0),
            "dash": glow_sprite(140, (90, 255, 150)), "focus": (420, 1150)}


def ghostdrive_frame(st, sc, t, f):
    img = st["back"].copy()
    pastes(img, st["seat"])
    k = t - st["t_start"]
    ang = 0 if k < 0 else -(40 * k + 70 * math.sin(k * 1.7))                         # turning on its own
    wh = st["wheel"].rotate(ang, resample=Image.BICUBIC)
    wh = wh.resize((wh.width, int(wh.height * 0.62)), Image.BICUBIC)                # seen at an angle
    img.paste(wh, (int(420 - wh.width / 2), int(1180 - wh.height / 2)), wh)
    if k >= 0:
        paste_glow(img, st["dash"], 610, 1110, 0.8, min(1, k / 0.2) * 0.8)
        jx, jy = tremble(t, 9, 3)                                                   # engine shudder
        img = ImageChops.offset(img, int(jx), int(jy))
    return darken(bus_grade(img), 0.8 if k < 0 else 0.95)


# ---------------------------------------------------------------- the map: stops vanish one by one
def map_panel2(hide=0.0, t=0.0):
    """hide = how many of the 4 real stops are gone (fractional = the next one blinking out)."""
    PW, PH_ = W, 560
    im = Image.new("RGBA", (PW * SS, PH_ * SS), (0, 0, 0, 0))
    d = SD(im)
    d.rect((20, 20, PW - 20, PH_ - 20), (20, 22, 26), r=18)
    d.rect((34, 34, PW - 34, PH_ - 34), (228, 236, 214), r=12)
    d.text((70, 480), "ROUTE 9", ("heavy", 34), (196, 36, 44), anchor="lm")
    d.text((PW - 70, 480), "LAST BUS", ("bold", 28), (70, 80, 70), anchor="rm")
    fade = min(1, hide / 4)
    lc = tuple(int(c + (210 - c) * fade) for c in (40, 120, 70))
    d.line([(MAP_X[0], MAP_Y), (MAP_X[4] + 120, MAP_Y)], lc, 14)
    im = im.resize((PW, PH_), Image.LANCZOS)
    stops = [MAP_X[0], MAP_X[1], MAP_X[2], MAP_X[4]]
    for i, (x, name) in enumerate(zip(stops, STOPS)):
        a = 1.0
        if hide >= i + 1:
            continue
        if hide > i:                                                               # blinking out
            a = 0.0 if int((hide - i) * 8) % 2 else 1.0
        lay = Image.new("RGBA", (PW, PH_), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lay)
        ld.ellipse((x - 26, MAP_Y - 26, x + 26, MAP_Y + 26), fill=(40, 120, 70))
        ld.ellipse((x - 15, MAP_Y - 15, x + 15, MAP_Y + 15), fill=(255, 255, 255))
        lb = map_label(name, (30, 34, 30))
        lay.paste(lb, (int(x - 30), int(MAP_Y - 40 - lb.height)), lb)
        im.alpha_composite(with_alpha(lay, a))
    x = MAP_X[3]
    lay = Image.new("RGBA", (PW, PH_), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lay)
    ld.ellipse((x - 28, MAP_Y - 28, x + 28, MAP_Y + 28), fill=(230, 30, 44))
    ld.ellipse((x - 14, MAP_Y - 14, x + 14, MAP_Y + 14), fill=(255, 220, 220))
    lb = map_label(NEW_STOP, (230, 30, 44))
    lay.paste(lb, (int(x - 30), int(MAP_Y - 40 - lb.height)), lb)
    lay = colored_glow(lay, (255, 30, 50), radius=18, strength=(1.0 + 0.8 * fade) * (0.75 + 0.25 * math.sin(t * 7)))
    im.paste(lay, ((PW - lay.width) // 2, (PH_ - lay.height) // 2), lay)
    return im


def mapgone_setup(sc):
    v = sc.visual
    return {"bg": darken(map_bg(), 0.8), "t0": sc.cue(v.get("start"), 1.0), "t1": sc.cue(v.get("end"), sc.voice_end),
            "focus": (540, 820)}


def mapgone_frame(st, sc, t, f):
    hide = 4 * min(1, max(0, (t - st["t0"]) / max(0.5, st["t1"] - st["t0"])))
    return mapcut_frame(st["bg"], map_panel2(hide, t), -1, t)


# ---------------------------------------------------------------- the phone dies
def phonedie_setup(sc):
    v = sc.visual
    hand = cropl(layer(lambda d: [d.rect((380, 1300, 720, 1700), HOODIE_D, r=90), d.ell((330, 1180, 520, 1360), J_SKIN),
                                  d.ell((560, 1180, 750, 1360), J_SKIN)]))
    dead = Image.new("RGBA", (330, 600), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dead)
    dd.rounded_rectangle((0, 0, 330, 600), 46, fill=(18, 18, 22))
    dd.rounded_rectangle((14, 14, 316, 586), 36, fill=(4, 4, 6))
    dd.polygon([(40, 30), (140, 30), (40, 200)], fill=(255, 255, 255, 14))
    return {"bg": dim_bg(), "on": phone_inset("1%"), "dead": dead, "hand": hand,
            "t_die": sc.cue(v.get("die"), 1.0), "focus": (540, 860)}


def phonedie_frame(st, sc, t, f):
    img = st["bg"].copy()
    k = t - st["t_die"]
    dx, dy = tremble(t, 13, 2)
    if k < 0 or (k < 0.25 and int(k * 24) % 2 == 0):
        ph = st["on"].resize((int(st["on"].width * 1.45), int(st["on"].height * 1.45)), Image.BICUBIC)
        glow(img, 540, 880, 300, (120, 150, 255), 0.35)
    else:
        ph = st["dead"].resize((int(330 * 1.45), int(600 * 1.45)), Image.BICUBIC)
        if k < 0.35:                                                               # the last line of light
            ImageDraw.Draw(ph).rectangle((30, 432, ph.width - 30, 438), fill=(220, 230, 255))
    img.paste(ph, (int(540 - ph.width / 2 + dx), int(860 - ph.height / 2 + dy)), ph)
    pastes(img, st["hand"], dx, dy)
    return img


# ---------------------------------------------------------------- wet handprints on the back of his seat
def handprint(d, cx, cy, s, rot):
    def P(x, y):
        a = math.radians(rot)
        return (cx + (x * math.cos(a) - y * math.sin(a)) * s, cy + (x * math.sin(a) + y * math.cos(a)) * s)
    col = (24, 40, 76, 230)
    x, y = P(0, 12)
    d.d.ellipse((x - 22 * s, y - 22 * s, x + 22 * s, y + 22 * s), fill=col)
    for k, (fx, ln) in enumerate(((-17, 34), (-6, 42), (5, 40), (15, 32))):
        d.d.line([P(fx, -6), P(fx, -6 - ln)], fill=col, width=int(11 * s))
        x, y = P(fx, -6 - ln)
        d.d.ellipse((x - 5.5 * s, y - 5.5 * s, x + 5.5 * s, y + 5.5 * s), fill=col)
    d.d.line([P(-22, 14), P(-42, -6)], fill=col, width=int(12 * s))
    for k in range(3):                                                             # drips running down
        x, y = P(-12 + 12 * k, 34)
        d.d.line((x, y, x, y + (40 + 25 * k) * s), fill=col, width=int(5 * s))


def handprints_setup(sc):
    v = sc.visual
    back = dim_bg("front")
    def seat(d):
        d.rect((100, 760, 980, 1920), SEAT_D, r=70)
        d.rect((100, 760, 980, 860), SEAT, r=60)
        d.line([(300, 790), (300, 740), (780, 740), (780, 790)], (190, 194, 196), 22)
        d.line([(540, 860), (540, 1920)], (26, 42, 82), 6)
    seat_l = layer(seat)
    prints = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    pd = SD(prints)
    handprint(pd, 380 * SS, 1180 * SS, 3.2 * SS, -12)
    handprint(pd, 700 * SS, 1120 * SS, 3.2 * SS, 14)
    prints = prints.resize((W, H), Image.LANCZOS)
    shine = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shine.paste((210, 230, 255, 255), (0, 0), prints.getchannel("A").filter(ImageFilter.MaxFilter(3)).point(lambda v: v // 6))
    jb = Rig(lambda d, closed=False, **k: draw_jordan_back(d, 560, 560, 9), neck=(560, 650), base=(560, 1300),
             s=2.0, seed=71, order=("body", "head"), scared=True)
    return {"bg": back, "seat": cropl(seat_l), "prints": prints, "shine": shine, "jb": jb,
            "t_p": sc.cue(v.get("prints"), 2.0), "focus": (540, 1100)}


def handprints_frame(st, sc, t, f):
    img = st["bg"].copy()
    tl = min(1, max(0, (t - 0.3) / 0.6))
    G = m_rot(-9 * tl, 560, 700) if t < st["t_p"] + 1.0 else m_rot(-9 * max(0, 1 - (t - st["t_p"] - 1.0) / 0.5), 560, 700)
    st["jb"].paste(img, t, G=G)                                                     # he turns his head... slightly
    pastes(img, st["seat"])
    a = min(1, max(0, (t - st["t_p"] + 0.2) / 0.4))
    if a > 0:
        img.paste(with_alpha(st["prints"], a), (0, 0), with_alpha(st["prints"], a))
        img.paste(st["shine"], (0, 0), with_alpha(st["shine"], a))
    return darken(bus_grade(img), 0.9)


# ---------------------------------------------------------------- headlights wash over him, eyes shut tight
def lightwash_setup(sc):
    v = sc.visual
    jr = Rig(lambda d, closed=False, **k: draw_jordan(d, 540, 760, 12.5, eyes="shut", arms="grip", mouth="tight"),
             neck=(540, 760 + 150), base=(540, 760 + 900), s=2.8, seed=81, scared=True, blink=False)
    return {"bg": dim_bg(), "jr": jr, "t_l": sc.cue(v.get("lights"), 0.5), "wash": glow_sprite(300, (255, 248, 220)),
            "focus": (540, 760)}


def lightwash_frame(st, sc, t, f):
    img = st["bg"].copy()
    lt = min(1, max(0, (t - st["t_l"]) / 1.0))
    if lt > 0:
        paste_glow(img, st["wash"], 540 + 120 * math.sin(t * 0.8), 520, 1.6 + 0.5 * lt, 0.65 * lt)
    st["jr"].paste(img, t)
    img = darken(bus_grade(img), 0.9)
    if lt > 0:                                                                     # the light washes over him
        sweep = (t * 0.45) % 1.0
        wl = Image.new("RGB", (W, H), (255, 246, 214))
        m = Image.new("L", (W, H), 0)
        y0 = int(-600 + 2600 * sweep)
        ImageDraw.Draw(m).polygon([(0, y0), (W, y0 - 300), (W, y0 + 200), (0, y0 + 500)], fill=int(70 * lt))
        img.paste(wl, (0, 0), blur(m, 60))
    return img


# ---------------------------------------------------------------- Riley
R_SKIN, R_SKIN_D = (240, 204, 172), (214, 172, 140)
R_HAIR = (112, 72, 42)
TEAL, PURPLE = (36, 168, 166), (124, 70, 170)


def draw_riley(d, cx, cy, u, eyes="normal", look=(0, 0), mouth="nervous", arms="lap", closed=False):
    """Riley, about 15, 1998: short brown hair, oversized teal + purple windbreaker, Walkman + headphones."""
    def R(x0, y0, x1, y1): return (cx + x0 * u, cy + y0 * u, cx + x1 * u, cy + y1 * u)
    def P(*pts): return [(cx + x * u, cy + y * u) for x, y in pts]
    d.part("body")
    d.rect(R(-4.5, 7, 4.5, 17), R_SKIN_D)
    d.rect(R(-25, 14, 25, 78), TEAL, r=13 * u)                                     # oversized windbreaker
    d.poly(P((-25, 34), (25, 22), (25, 44), (-25, 56)), PURPLE)
    d.poly(P((-25, 50), (25, 38), (25, 42), (-25, 54)), (240, 240, 240))
    d.rect(R(-1, 16, 1, 78), (220, 220, 220))                                       # zipper
    d.poly(P((-9, 13), (9, 13), (6, 20), (-6, 20)), PURPLE)                          # collar
    d.ell(R(-13, 13, -4, 21), (20, 20, 22))                                          # headphones around the neck
    d.ell(R(4, 13, 13, 21), (20, 20, 22))
    d.ell(R(-12, 14, -5, 20), (236, 120, 40))
    d.ell(R(5, 14, 12, 20), (236, 120, 40))
    d.arc(R(-11, 6, 11, 26), 20, 160, (30, 30, 34), 1.4 * u)
    d.rect(R(8, 56, 22, 74), (60, 90, 170), r=2 * u)                                 # Walkman clipped on
    d.rect(R(10, 59, 20, 66), (190, 200, 210), r=1 * u)
    d.line(P((15, 56), (13, 40), (9, 22)), (30, 30, 34), 0.8 * u)                    # cord
    d.part("arms")
    if arms == "card":
        d.line(P((-24, 22), (-27, 46), (-12, 40)), TEAL, 9 * u)
        d.line(P((24, 22), (27, 46), (12, 40)), TEAL, 9 * u)
        d.ell(R(-15, 34, -6, 44), R_SKIN)
        d.ell(R(6, 34, 15, 44), R_SKIN)
    else:
        d.line(P((-24, 22), (-26, 52), (-10, 64)), TEAL, 9 * u)
        d.line(P((24, 22), (26, 52), (10, 64)), TEAL, 9 * u)
        d.ell(R(-12, 60, -3, 68), R_SKIN)
        d.ell(R(3, 60, 12, 68), R_SKIN)
    d.part("head")
    d.ell(R(-11.5, -3, -8.5, 4), R_SKIN_D)
    d.ell(R(8.5, -3, 11.5, 4), R_SKIN_D)
    d.ell(R(-10, -12, 10, 12.5), R_SKIN)
    d.ell(R(-11, -14.5, 11, -2), R_HAIR)                                             # short brown hair
    d.poly(P((-11, -6), (-4, -6), (-9, 1)), R_HAIR)
    d.poly(P((-5, -7), (6, -7), (-1, -1.5)), R_HAIR)
    d.poly(P((4, -6), (11, -6), (10.5, 0)), R_HAIR)
    for sx in (-4.2, 4.2):
        if closed:
            d.line(P((sx - 2.3, 0.5), (sx + 2.3, 0.5)), (70, 44, 30), 0.9 * u)
        else:
            er = 2.7 if eyes == "wide" else 2.4
            d.circ(cx + sx * u, cy + 0.3 * u, er * u, (250, 250, 250))
            d.circ(cx + (sx + look[0] * 1.2) * u, cy + (0.3 + look[1] * 0.8) * u, 1.25 * u, (60, 40, 26))
    d.line(P((-6.5, -3.4), (-2, -4.2)), R_HAIR, 1.1 * u)                             # worried brows
    d.line(P((6.5, -3.4), (2, -4.2)), R_HAIR, 1.1 * u)
    d.ell(R(-7, 3, -4, 5), (240, 170, 160))
    d.ell(R(4, 3, 7, 5), (240, 170, 160))
    if mouth == "nervous":                                                          # nervous little smile
        d.line(P((-3.4, 7), (-1.2, 7.6), (1.2, 7.2), (3.4, 6.4)), (120, 60, 50), 0.9 * u)
    elif mouth == "open":
        d.ell(R(-2, 5.4, 2, 9), (90, 40, 40))
    else:
        d.line(P((-2.5, 7), (2.5, 7)), (120, 60, 50), 0.9 * u)


class GhostRig:
    """A Rig drawn slightly faded: see-through at the edges, flickering a little."""
    def __init__(self, rig, seed=3, alpha=0.86):
        self.rig, self.seed, self.alpha = rig, seed, alpha
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        rig.paste(lay, 0.0)
        a = lay.getchannel("A")
        inner = a.filter(ImageFilter.MinFilter(int(max(3, rig.s * 6)) | 1))
        self.fade = blur(inner, max(6, rig.s * 9)).point(lambda v: min(255, int(v * 1.25)))

    def paste(self, img, t, appear=1.0, **kw):
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        self.rig.paste(lay, t, **kw)
        rng = random.Random(self.seed * 991 + int(t * FPS))
        fl = 0.55 if rng.random() < 0.06 else 1.0                                   # flickers now and then
        a = ImageChops.multiply(lay.getchannel("A"), self.fade)
        a = a.point(lambda v: int(v * self.alpha * fl * appear))
        dx = rng.choice((-6, 6)) if fl < 1 else 0
        tintl = Image.new("RGB", (W, H), (190, 255, 220))
        rgb = Image.blend(lay.convert("RGB"), tintl, 0.08)
        img.paste(rgb, (dx, 0), a)


def riley_rig(cx, cy, u, seed=91, **kw):
    r = Rig(lambda d, closed=False, **k: draw_riley(d, cx, cy, u, closed=closed, **{**kw, **k}),
            neck=(cx, cy + 12 * u), base=(cx, cy + 80 * u), s=u / 4, seed=seed, scared=True)
    return GhostRig(r, seed)


def old_card():
    card = pass_card()
    a = np.asarray(card).astype(np.float32)
    rgb = a[..., :3]
    yel = np.array([214, 186, 120], np.float32)
    rgb = rgb * 0.55 + yel * 0.45                                                   # yellowed
    rng = np.random.default_rng(4)
    noise = rng.normal(0, 7, rgb.shape[:2])[..., None]
    rgb = np.clip(rgb + noise, 0, 255)
    im = Image.fromarray(np.dstack([rgb, a[..., 3]]).astype(np.uint8), "RGBA")
    d = ImageDraw.Draw(im)
    f = heavy(58)
    y = 330
    for ri, rule in enumerate(RULES):
        for ln in wrap(rule, f, 800):
            d.text((80, y), ln, font=f, fill=(90, 70, 50), anchor="lm")
            y += 78
        y += 44
    st_l = Image.new("RGBA", im.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(st_l)
    for k in range(5):                                                              # stains + creases
        x, yy, r = rng.uniform(100, 800), rng.uniform(300, 1000), rng.uniform(40, 110)
        sd.ellipse((x - r, yy - r * 0.7, x + r, yy + r * 0.7), fill=(150, 110, 60, 40))
    sd.line((0, 560, 940, 640), fill=(160, 140, 100, 120), width=5)
    sd.line((470, 0, 430, 1150), fill=(160, 140, 100, 120), width=5)
    st_l.putalpha(ImageChops.multiply(st_l.getchannel("A"), im.getchannel("A")))
    im.alpha_composite(st_l)
    m = Image.new("L", im.size, 0)                                                  # torn edges
    pts, wdt, hgt = [], im.width - 20, im.height - 30
    for x in range(0, wdt + 1, 30):
        pts.append((x, rng.uniform(0, 26)))
    for y_ in range(0, hgt + 1, 30):
        pts.append((wdt - rng.uniform(0, 30), y_))
    for x in range(wdt, -1, -30):
        pts.append((x, hgt - rng.uniform(0, 26)))
    for y_ in range(hgt, -1, -30):
        pts.append((rng.uniform(0, 30), y_))
    ImageDraw.Draw(m).polygon(pts, fill=255)
    im.putalpha(ImageChops.multiply(im.getchannel("A"), m))
    return im


def rileyside_setup(sc):
    v = sc.visual
    bg = dim_bg()
    d = ImageDraw.Draw(bg)
    d.rectangle((0, 380, 150, 1250), fill=(10, 12, 22))                             # the window he's pressed against
    lean = v.get("lean", False)
    jr = Rig(lambda d, closed=False, **k: draw_jordan(d, 300, 820, 9, closed=closed, eyes="wide", look=(1, 0),
                                                      arms="grip", mouth="tight"),
             neck=(300, 820 + 110), base=(300, 820 + 700), s=2.2, seed=93, scared=True)
    rr = riley_rig(780, 860, 9, arms="card" if lean else "lap", look=(-1, 0))
    st = {"bg": bg, "jr": jr, "rr": rr, "lean": lean, "t_app": sc.cue(v.get("appear"), 0.0) if "appear" in v else None,
          "focus": (540, 860)}
    if lean:
        oc = old_card()
        st["card"] = oc.resize((int(oc.width * 0.3), int(oc.height * 0.3)), Image.LANCZOS).rotate(-6, expand=True,
                                                                                                    resample=Image.BICUBIC)
    return st


def rileyside_frame(st, sc, t, f):
    img = st["bg"].copy()
    ap = 1.0
    if st["t_app"] is not None:
        k = t - st["t_app"]
        ap = 0.0 if k < 0 else min(1, k / 0.5) * (0.4 if int(k * 20) % 3 == 0 and k < 0.6 else 1.0)
    G = m_rot(-6, 300, 1500) @ m_move(-40, 0) if st["lean"] else None               # pressed against the window
    st["jr"].paste(img, t, G=G)
    if ap > 0:
        st["rr"].paste(img, t, appear=ap)
    if st["lean"]:
        c = st["card"]
        dx, dy = tremble(t, 17, 2)
        img.paste(c, (int(780 - c.width / 2 + dx), int(1100 - c.height / 2 + dy)), c)
    return darken(bus_grade(img), 0.92)


def oldcard_setup(sc):
    oc = old_card()
    hand = cropl(layer(lambda d: [d.rect((660, 1300, 900, 1520), TEAL, r=60), d.ell((620, 1170, 820, 1360), R_SKIN)]))
    return {"bg": dim_bg(), "card": oc, "hand": hand, "focus": (540, 860)}


def oldcard_frame(st, sc, t, f):
    img = st["bg"].copy()
    dx, dy = tremble(t, 19, 2)
    rot = st["card"].rotate(-5, resample=Image.BICUBIC, expand=True)
    rot = rot.resize((int(rot.width * 0.88), int(rot.height * 0.88)), Image.BICUBIC)
    img.paste(rot, (int(540 - rot.width / 2 + dx), int(800 - rot.height / 2 + dy)), rot)
    pastes(img, st["hand"], dx, dy)
    return img


def rileyclose_setup(sc):
    return {"bg": dim_bg(), "rr": riley_rig(540, 780, 15, seed=95, look=(0, 0)), "focus": (540, 760)}


def rileyclose_frame(st, sc, t, f):
    img = st["bg"].copy()
    st["rr"].paste(img, t)
    return darken(bus_grade(img), 0.95)


def walkman_sprite():
    WW, WH = 620, 420
    im = Image.new("RGBA", (WW * SS, WH * SS), (0, 0, 0, 0))
    d = SD(im)
    d.rect((0, 0, WW, WH), (50, 80, 160), r=36)
    d.rect((14, 14, WW - 14, WH - 14), (66, 104, 196), r=28)
    d.rect((60, 60, WW - 60, 300), (30, 34, 40), r=20)                              # cassette window
    d.rect((90, 80, WW - 90, 280), (214, 210, 196), r=10)                           # the cassette
    d.rect((110, 96, WW - 110, 170), (250, 248, 236), r=6)                          # label
    d.text((WW / 2, 133), "MIX TAPE - 1998", ("heavy", 34), (200, 40, 50))
    for x in (220, 400):
        d.circ(x, 225, 34, (40, 36, 34))
        d.circ(x, 225, 14, (230, 230, 230))
    d.rect((80, 330, 180, 380), (190, 200, 210), r=8)                               # buttons
    d.rect((200, 330, 300, 380), (190, 200, 210), r=8)
    d.rect((320, 330, 420, 380), (230, 80, 60), r=8)
    d.text((WW - 90, 355), "AUTO REVERSE", ("bold", 18), (220, 230, 255))
    return im.resize((WW, WH), Image.LANCZOS)


def walkman_setup(sc):
    v = sc.visual
    face = riley_rig(540, 400, 13, seed=97, look=(1, -0.4))
    jacket = layer(lambda d: d.rect((120, 500, 960, H + 100), TEAL, r=140))
    return {"bg": dim_bg(), "face": face, "jacket": cropl(jacket), "wm": walkman_sprite(), "focus": (540, 980)}


def walkman_frame(st, sc, t, f):
    img = st["bg"].copy()
    st["face"].paste(img, t)                                                        # Riley looks away
    pastes(img, st["jacket"])
    wm = st["wm"].rotate(-4, expand=True, resample=Image.BICUBIC)
    dx, dy = tremble(t, 23, 1.5)
    img.paste(wm, (int(540 - wm.width / 2 + dx), int(1020 - wm.height / 2 + dy)), wm)
    return darken(bus_grade(img), 0.95)


KINDS = {  # setup, frame, zoom_end
    "stop": (stop_setup, stop_frame, 1.07),
    "busarrive": (busarrive_setup, busarrive_frame, 1.05),
    "hand": (hand_setup, hand_frame, 1.10),
    "rulecard": (rulecard_setup, rulecard_frame, 1.03),
    "seated": (seated_setup, seated_frame, 1.06),
    "blackout": (blackout_setup, blackout_frame, 1.06),
    "newstop": (newstop_setup, newstop_frame, 1.08),
    "womanwalk": (womanwalk_setup, womanwalk_frame, 1.04),
    "womanclose": (womanclose_setup, womanclose_frame, 1.10),
    "behind": (behind_setup, behind_frame, 1.08),
    "backwindow": (backwindow_setup, backwindow_frame, 1.12),
    "sign": (sign_setup, sign_frame, 1.10),
    "standup": (standup_setup, standup_frame, 1.05),
    "mirror": (mirror_setup, mirror_frame, 1.14),
    "recap": (recap_setup, recap_frame, 1.06),
    "bigtext": (bigtext_setup, bigtext_frame, 1.04),
    "cut": (cut_setup, cut_frame, 1.06),
    "jordanclose": (jordanclose_setup, jordanclose_frame, 1.08),
    "cardhold": (cardhold_setup, cardhold_frame, 1.08),
    "driverleave": (driverleave_setup, driverleave_frame, 1.05),
    "faces": (faces_setup, faces_frame, 1.06),
    "ghostdrive": (ghostdrive_setup, ghostdrive_frame, 1.10),
    "mapgone": (mapgone_setup, mapgone_frame, 1.06),
    "phonedie": (phonedie_setup, phonedie_frame, 1.10),
    "handprints": (handprints_setup, handprints_frame, 1.10),
    "lightwash": (lightwash_setup, lightwash_frame, 1.10),
    "rileyside": (rileyside_setup, rileyside_frame, 1.06),
    "oldcard": (oldcard_setup, oldcard_frame, 1.06),
    "rileyclose": (rileyclose_setup, rileyclose_frame, 1.10),
    "walkman": (walkman_setup, walkman_frame, 1.12),
    "choice": (choice_setup, choice_frame, 1.03),
    "neon": (neon_setup, neon_frame, 1.03),
}
INSIDE = {"hand", "rulecard", "seated", "blackout", "newstop", "womanwalk", "womanclose", "behind", "backwindow",
          "sign", "standup", "mirror", "cut", "jordanclose", "cardhold", "driverleave", "faces", "ghostdrive", "mapgone",
          "phonedie", "handprints", "lightwash", "rileyside", "oldcard", "rileyclose", "walkman"}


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


def draw_hud(img, clock, secs_left, frac, blink, count_a=1.0, glitch=False, rng=None):
    if clock not in _HUD:
        lay = Image.new("RGBA", (W, 230), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        d.text((56, 122), clock, font=heavy(72), fill=WHITE, anchor="ls", stroke_width=4, stroke_fill=BLACK)
        tracked(d, 0, 168, STORE, bold(30), (205, 220, 214), 4, anchor_left=60)
        _HUD[clock] = lay
    lay = _HUD[clock]
    img.paste(lay, (0, 0), lay)
    if count_a <= 0:
        return
    cl = Image.new("RGBA", (W, 230), (0, 0, 0, 0))
    d = ImageDraw.Draw(cl)
    tw = sum(bold(26).getlength(c) for c in COUNTDOWN_LABEL) + 3 * (len(COUNTDOWN_LABEL) - 1)
    tracked(d, 0, 74, COUNTDOWN_LABEL, bold(26), RED, 3, anchor_left=1028 - tw)
    hh, rem = divmod(max(0, secs_left), 3600)
    mm, ss = divmod(rem, 60)
    txt = f"{hh:02d}:{mm:02d}:{ss:02d}"
    if glitch and rng.random() < 0.45:                     # digits scramble
        txt = "".join(rng.choice("0123456789") if c.isdigit() and rng.random() < 0.5 else c for c in txt)
    f = mono(58)
    d.text((1028, 136), txt, font=f, fill=RED, anchor="rs", stroke_width=3, stroke_fill=(30, 0, 6))
    if blink:
        d.ellipse((1028 - f.getlength(txt) - 30, 106, 1028 - f.getlength(txt) - 14, 122), fill=RED)
    bx0, bx1, by = 1028 - 270, 1028, 154
    d.rectangle((bx0, by, bx1, by + 5), fill=(90, 16, 28))
    d.rectangle((bx0, by, bx0 + (bx1 - bx0) * frac, by + 5), fill=RED)
    dx = 0
    if glitch and rng.random() < 0.5:                      # jitter + cyan ghost
        dx = rng.randint(-16, 16)
        ghost = Image.new("RGBA", cl.size, (60, 230, 255, 0))
        ghost.putalpha(cl.getchannel("A").point(lambda v: v // 2))
        img.paste(ghost, (dx + rng.choice((-10, 10)), rng.randint(-4, 4)), ghost)
    if count_a < 1:
        cl = with_alpha(cl, count_a)
    img.paste(cl, (dx, 0), cl)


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
        if typ in ("flicker", "drips", "ticks", "glitch"):
            ev.append((0, typ, spec))
        elif len(item) == 3:                                      # (type, start cue, end cue or None = scene end)
            ev.append((sc.cue(spec), typ, sc.dur if item[2] is None else sc.cue(item[2])))
        else:
            ev.append((sc.cue(spec), typ, None))
    return ev


def render(scenes, write_frame=None, preview_only=False):
    vignette = make_vignette()
    black = Image.new("RGB", (W, H), BLACK)
    rec_n = scenes[0].n if scenes[0].visual["kind"] == "recap" else 0   # countdown starts after the recap
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    gf = 0
    for sc in scenes:
        setup, framefn, z1 = KINDS[sc.visual["kind"]]
        z1 = sc.cfg.get("zoom", z1)
        st = setup(sc)
        caps = sc.captions()
        cap_sprites = {}
        evs = scene_events(sc)
        shakes = [(t, typ) for t, typ, _ in evs if typ in ("hit", "shake", "knock", "flash", "jerk")]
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
            if "post" in st:                                      # overlays that must not zoom (CCTV labels)
                img = st["post"](img, t, f)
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
                    if txt.startswith("\x02"):                # the woman (pale blue) / the driver (yellow)
                        _, who, body = txt.split("\x02", 2)
                        cap_sprites[cur] = render_markup(body, 104, 980, stroke=13, base=CAPTION_COLORS[who])
                    elif txt.startswith("\x01"):              # the copy, through the door: pale pink italics
                        cap_sprites[cur] = render_markup(txt[1:], 104, 980, stroke=13, base=(255, 214, 222),
                                                         font_fn=italic)
                    elif txt.startswith("\x03"):              # "Rick" on the phone: pale blue-white
                        cap_sprites[cur] = render_markup(txt[1:], 104, 980, stroke=13, base=(168, 208, 255))
                    else:
                        cap_sprites[cur] = render_markup(txt, 104, 980, stroke=13)
                paste_pop(img, cap_sprites[cur], W / 2, sc.cfg.get("cap_y", CAPTION_Y), f - int(round(ct * FPS)))
            if sc.cfg.get("hud", True):
                img.paste(BLACK, (0, 0, W, 260), HUD_BAND)
                g = gf + f - rec_n
                mode = sc.cfg.get("count", "tick")
                secs, ca = SHIFT_START - g // FPS, 1.0
                if mode == "lapse":                               # time-lapse: spins down to 00:00:00, fades away
                    s0 = SHIFT_START - (gf - rec_n) // FPS
                    tz = sc.cue(sc.cfg.get("lapse_to"), sc.dur * 0.6)
                    secs = int(round(s0 * (1 - min(1, t / max(0.1, tz))) ** 1.5))
                    ca = 1.0 if t < tz + 0.9 else max(0.0, 1 - (t - tz - 0.9) / 0.8)
                elif mode == "none":
                    ca = 0.0
                draw_hud(img, sc.cfg["clock"], secs, 1 - (g % FPS) / FPS, (g // 15) % 2 == 0,
                         ca, mode == "glitch", random.Random(g * 7 + 1))
            for ts, typ in shakes:
                k = f - int(round(ts * FPS))
                if 0 <= k < 4:
                    if typ in ("hit", "flash"):
                        img = Image.blend(img, Image.new("RGB", (W, H), RED), FLASH[k])
                    if typ == "flash":
                        continue
                    amp = 1.0 if typ in ("hit", "jerk") else 0.6
                    dx, dy = SHAKE[k]
                    out = Image.new("RGB", (W, H), BLACK)
                    out.paste(img, (int(dx * amp), int(dy * amp)))
                    img = out
            g = gf + f
            if g < 8 and scenes[0].visual["kind"] != "recap":    # the recap flash cuts in hard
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
        prev = None
        for sc in scenes:
            v = sc.cfg.get(key, default_fn(sc))
            a = int(sc.start * SR)
            if prev is not None and sc.cfg.get(key + "_from") is not None:
                c = int((sc.start + sc.cue(sc.cfg[key + "_from"])) * SR)
                lvl[a:c] = prev
                a = c
            lvl[a:int((sc.start + sc.dur) * SR)] = v
            prev = v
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
    out += 0.016 * hum * master * level("hum", lambda sc: 1.0 if sc.visual["kind"] in INSIDE else 0.0)

    # ---- rain (on the roof inside, heavy outside) + the old engine idling
    n1 = rng.standard_normal(N).astype(np.float32)
    rain = lowpass(n1, 3) - 0.6 * lowpass(n1, 24)
    pat = lowpass(np.clip(rng.standard_normal(N), 2.6, None) - 2.6, 2) * 6          # drops patting the roof
    rain = rain * (0.8 + 0.2 * np.sin(2 * np.pi * 0.17 * t)) + pat
    out += 0.05 * rain / max(1e-6, np.abs(rain).max()) * master * level(
        "rain", lambda sc: 0.55 if sc.visual["kind"] in INSIDE else 1.0)
    eng = (np.sin(2 * np.pi * 31 * t) + 0.7 * np.sin(2 * np.pi * 62 * t + 0.3) + 0.35 * np.sign(np.sin(2 * np.pi * 15.5 * t))
           + 0.4 * lowpass(rng.standard_normal(N).astype(np.float32), 60) * 4)
    eng *= 0.8 + 0.2 * np.sin(2 * np.pi * 3.1 * t)
    out += 0.05 * eng / max(1e-6, np.abs(eng).max()) * master * level(
        "engine", lambda sc: 0.8 if sc.visual["kind"] in INSIDE else 0.0)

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

    def buzz():                                           # phone vibrating
        x = tt(0.5)
        s = np.sign(np.sin(2 * np.pi * 160 * x)) * 0.5 + np.sin(2 * np.pi * 320 * x) * 0.3
        gate = (np.sin(2 * np.pi * 6 * x) > -0.2).astype(float)
        return s * gate * np.minimum(1, x / 0.02) * np.minimum(1, (0.5 - x) / 0.04)

    def tick():
        x = tt(0.05)
        return lowpass(rng.standard_normal(len(x)), 2) * np.exp(-x * 160) + np.sin(2 * np.pi * 2400 * x) * np.exp(-x * 120) * 0.4

    def sigh():                                           # a long shaky breath out
        x = tt(1.6)
        n = rng.standard_normal(len(x))
        air = lowpass(n, 3) - lowpass(n, 30)
        env = np.minimum(1, x / 0.15) * np.clip((1.6 - x) / 1.1, 0, 1) * (0.8 + 0.2 * np.sin(2 * np.pi * 7 * x))
        return air * env

    def whoosh():
        x = tt(0.6)
        n = rng.standard_normal(len(x))
        k = np.sin(np.pi * x / 0.6) ** 2
        return (lowpass(n, 6) * 2.5) * k

    def glitch_burst(d):
        x = tt(d)
        f0 = rng.uniform(300, 1400)
        sq = np.sign(np.sin(2 * np.pi * f0 * x)) * (np.sin(2 * np.pi * 60 * x) > 0)
        return (0.6 * sq + 0.5 * rng.standard_normal(len(x))) * np.minimum(1, x / 0.003)

    def ringback_span(a, b):                              # US ringback in her earpiece, phone-filtered
        p = math.floor(a / 3.0) * 3.0
        while p < b:
            s0, s1 = max(a, p), min(b, p + 1.6)
            if s1 > s0:
                x = tt(s1 - s0)
                tone = np.sin(2 * np.pi * 440 * x) + np.sin(2 * np.pi * 480 * x)
                add(tone * np.minimum(1, x / 0.01) * np.minimum(1, (s1 - s0 - x) / 0.01), s0, 0.035)
            p += 3.0

    def ringtone_span(a, b):                              # Rick's phone, muffled, somewhere in the back
        notes = [1318.5, 987.8, 1174.7, 1568.0, 1318.5, 987.8]
        p = math.floor(a / RING_PERIOD) * RING_PERIOD
        while p < b:
            for k, fq in enumerate(notes):
                s0 = p + k * (RING_ON / len(notes))
                if a <= s0 < b:
                    x = tt(0.22)
                    nt = (np.sin(2 * np.pi * fq * x) + 0.3 * np.sin(2 * np.pi * fq * 3 * x)) * np.exp(-x * 14)
                    add(lowpass(nt, 6), s0, 0.07)
            p += RING_PERIOD

    def click():
        x = tt(0.06)
        return lowpass(rng.standard_normal(len(x)), 2) * np.exp(-x * 120)

    def crack():                                          # ice cracking
        x = tt(0.9)
        out_ = np.zeros(len(x))
        for _ in range(14):
            i0 = int(rng.uniform(0, 0.6) * SR)
            ln = min(int(0.03 * SR), len(x) - i0)
            out_[i0:i0 + ln] += rng.standard_normal(ln) * np.exp(-np.arange(ln) / 200)
        return out_ * 0.8

    def blip():
        x = tt(0.16)
        return (np.sin(2 * np.pi * 880 * x) * (x < 0.07) + np.sin(2 * np.pi * 1320 * x) * (x >= 0.07)) * np.exp(-x * 18)

    def heartbeat():                                      # lub-dub
        x = tt(0.5)

        def thump(x0, amp):
            y = np.clip(x - x0, 0, None)
            tone = (np.sin(2 * np.pi * (60 - 14 * y) * y) + 0.55 * np.sin(2 * np.pi * 120 * y)
                    + 0.25 * np.sin(2 * np.pi * 180 * y))
            return amp * tone * np.exp(-y * 26) * np.minimum(1, y / 0.004) * (x >= x0)
        return thump(0, 1.0) + thump(0.15, 0.7) + lowpass(rng.standard_normal(len(x)), 8) * np.exp(-x * 70) * 0.12

    def heartbeat_span(a, b):                             # speeds up from ~68 to ~150 bpm, last beat just before b
        times, x = [], a
        while x < b - 0.12:
            times.append(x)
            p = (x - a) / max(0.1, b - a)
            x += 60 / (68 + 82 * p ** 1.2)
        for k, tb in enumerate(times):
            add(heartbeat(), tb, 0.45 + 0.35 * k / max(1, len(times) - 1))

    # ---- tension music bed: slow minor progression, pulsing low notes (very quiet, under everything)
    if MUSIC_LEVEL > 0:
        beat = 60 / MUSIC_BPM
        bar = 4 * beat
        prog = [(55.00, (110.00, 130.81, 164.81)),        # Am
                (43.65, (87.31, 110.00, 130.81)),         # F
                (36.71, (73.42, 87.31, 110.00)),          # Dm
                (41.20, (82.41, 103.83, 123.47))]         # E
        ci = (t // (2 * bar)).astype(int) % 4
        root = np.array([q[0] for q in prog])[ci]
        ph = 2 * np.pi * np.cumsum(root) / SR
        step = beat / 2
        k = (t % step) / step
        acc = np.where(((t // step) % 2) == 0, 1.0, 0.55)
        env = np.exp(-k * 5.0) * acc * np.minimum(1, k * step / 0.01)
        bass = (np.sin(ph) + 0.5 * np.sin(2 * ph) + 0.2 * np.sin(3 * ph)) * env
        pad = np.zeros(N)
        for j in range(3):
            fj = np.array([q[1][j] for q in prog])[ci]
            for det in (0.997, 1.003):
                pad += np.sin(2 * np.pi * np.cumsum(fj * det) / SR + j)
        pos = t % (2 * bar)
        edge = np.minimum(1, np.minimum(pos, 2 * bar - pos) / 0.25)
        pad = lowpass(pad / 6 * (0.55 + 0.45 * np.sin(2 * np.pi * t / (2 * bar) - np.pi / 2)) * edge, 12)
        mus = 0.7 * bass + 0.45 * pad
        mus = mus / max(1e-6, np.abs(mus).max())
        out += MUSIC_LEVEL * mus * master * level("music", lambda sc: 0.0 if sc.visual["kind"] == "recap" else 1.0)

    def chirp():
        x = tt(0.07)
        fr = rng.uniform(3200, 4800) * (1 + 0.35 * np.sin(np.pi * x / 0.07))
        return np.sin(2 * np.pi * np.cumsum(fr) / SR) * np.sin(np.pi * x / 0.07)

    def scrape():                                         # chair dragged across the floor
        x = tt(0.8)
        n = rng.standard_normal(len(x))
        return (lowpass(n, 3) - lowpass(n, 30)) * (0.6 + 0.4 * np.sin(2 * np.pi * 13 * x)) * \
            np.minimum(1, x / 0.05) * np.clip((0.8 - x) / 0.25, 0, 1)

    def hiss():                                           # air doors
        x = tt(0.9)
        n = rng.standard_normal(len(x))
        return (n - lowpass(n, 4)) * np.minimum(1, x / 0.02) * np.exp(-x * 3.2)

    def brakes():                                         # squeal + air
        x = tt(1.4)
        sq = np.sin(2 * np.pi * (1850 + 60 * np.sin(2 * np.pi * 5 * x)) * x) * np.clip((1.1 - x) / 0.8, 0, 1) * np.minimum(1, x / 0.2)
        return 0.35 * sq + 0.8 * np.concatenate([np.zeros(int(1.0 * SR)), hiss()])[:len(x)]

    def enginedie():                                      # sputters and winds down
        x = tt(1.6)
        f0 = 31 * np.clip(1 - x / 1.4, 0.05, 1)
        ph = np.cumsum(f0) / SR
        s = (np.sin(2 * np.pi * ph) + 0.6 * np.sign(np.sin(2 * np.pi * ph * 0.5))) * np.clip(1 - x / 1.5, 0, 1)
        return s * (0.6 + 0.4 * (np.sin(2 * np.pi * 7 * x) > 0))

    hb = {}
    for sc in scenes:
        for ts, typ, arg in scene_events(sc):
            at = sc.start + ts
            if typ in ("heartbeat_start", "heartbeat_stop"):
                hb[typ] = at
            elif typ == "birds":
                tb = at
                while tb < sc.start + sc.dur - 0.2:
                    for k in range(int(rng.integers(2, 5))):
                        add(chirp(), tb + k * 0.09, 0.05)
                    tb += rng.uniform(0.6, 1.4)
            elif typ == "scrape":
                add(scrape(), at, 0.3)
            elif typ == "heartbeat":
                heartbeat_span(at, sc.start + arg)
            elif typ == "ringback":
                ringback_span(at, sc.start + arg)
            elif typ == "ringtone":
                ringtone_span(at, sc.start + arg)
            elif typ == "hiss":
                add(hiss(), at, 0.22)
            elif typ == "brakes":
                add(brakes(), at, 0.12)
            elif typ == "jerk":
                add(knock(), at, 0.8)
                add(boom(), at, 0.2)
            elif typ == "enginestart":                            # cranks, then roars
                x = tt(1.4)
                f0 = 31 * np.clip(0.3 + x / 0.6, 0, 1.3)
                ph = np.cumsum(f0) / SR
                cr = np.sign(np.sin(2 * np.pi * 9 * x)) * (x < 0.5) * 0.4
                add((np.sin(2 * np.pi * ph) + 0.6 * np.sign(np.sin(2 * np.pi * ph * 0.5)) + cr) * np.minimum(1, x / 0.05), at, 0.35)
            elif typ == "tap":                                    # knuckles on glass
                for j in range(int(rng.integers(2, 4))):
                    xx = tt(0.08)
                    add(np.sin(2 * np.pi * rng.uniform(1700, 2600) * xx) * np.exp(-xx * 90)
                        + lowpass(rng.standard_normal(len(xx)), 2) * np.exp(-xx * 140), at + j * rng.uniform(0.07, 0.16), 0.22)
            elif typ == "enginedie":
                add(enginedie(), at, 0.3)
            elif typ == "click":
                add(click(), at, 0.3)
            elif typ == "thud":
                add(knock(), at, 1.0)
                add(boom(), at, 0.3)
            elif typ == "crack":
                add(crack(), at, 0.25)
            elif typ == "blip":
                add(blip(), at, 0.07)
            elif typ == "buzz":
                add(buzz(), at, 0.12)
                add(buzz(), at + 0.65, 0.12)
            elif typ == "ticks":
                p0 = 0.3
                while p0 < sc.voice_end + 0.1:
                    add(tick(), sc.start + p0, 0.18)
                    p0 += arg
            elif typ == "sigh":
                add(sigh(), at, 0.30)
            elif typ == "whoosh":
                add(whoosh(), at, 0.35)
            elif typ == "glitch":
                rg = random.Random(f"{sc.idx}")
                for k in range(sc.n // 2):
                    if rg.random() < 0.6:
                        add(glitch_burst(2 / FPS), sc.start + k * 2 / FPS, 0.05)
            elif typ == "knock":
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
        if sc is scenes[-1] and len(hb) == 2:               # heartbeat that runs across scenes, then stops
            heartbeat_span(hb["heartbeat_start"], hb["heartbeat_stop"])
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

