#!/usr/bin/env python3
"""
night_shift_part4.py - "Night Shift" horror series, PART 4 (FINALE), drawn entirely with code (same engine as the 7C videos).

    python3 night_shift_part4.py             # full render -> night_shift_part4.mp4
    python3 night_shift_part4.py --previews  # one PNG per scene in previews_night_shift_part4/ (fast check)

Pillow draws every frame, numpy synthesizes the drone + sound effects,
edge-tts reads the narration (falls back to the system voice offline),
ffmpeg encodes and muxes.

To make the next story: copy this file, edit OUTPUT / PREVIEW_DIR and the STORY list, then rerun.
  - Point the first (recap) scene at the previous mp4 and the time of its last scary frame.
  - Mark each line's tone ("calm" / "tense" / "scare"), [whisper], and reveal=0.2-0.5 before big reveals.
  - Draw new characters with d.part("hairback"/"body"/"arms"/"head") markers and paste them through a Rig
    (breathing, blinks, head tilt, hair/clothes sway, shaking hands when scared=True), like calling_setup.
  - Put ("heartbeat", start, end) on the final reveal, ending on its "hit".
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
OUTPUT = "night_shift_part4.mp4"
PREVIEW_DIR = "previews_night_shift_part4"
STORE = "GAS & GO"
COUNTDOWN_LABEL = "SHIFT ENDS IN"
SHIFT_START = 2 * 3600 + 38 * 60            # "02:38:00", ticks every real second
VOICE = "en-US-AriaNeural"                  # narrator (Maya)
RATE = "-8%"
PITCH = "+0Hz"
VOICE2 = "en-US-DavisNeural"                # the man in the yellow raincoat
VOICE2_FALLBACK = "en-US-ChristopherNeural"  # Davis was removed from edge-tts; closest deep, calm voice
RATE2 = "-15%"
PITCH2 = "-8Hz"
VOICE3 = "en-US-GuyNeural"                  # "Rick" on the phone
RATE3 = "-10%"
PITCH3 = "+0Hz"
RICK_FX = ("vibrato=f=5.5:d=0.07,highpass=f=330,lowpass=f=3300,"      # pitch wobble + phone-speaker EQ
           "aecho=0.85:0.6:70|140:0.16|0.08,volume=1.6")               # + faint echo
PAUSE_AFTER_LINE = 0.1                      # silence after each narration line

# Delivery per line (narrator): tone="calm" (default) | "tense" | "scare".  [whisper] anywhere in "say" = whisper.
TONES = {"calm": ("-5%", "+0Hz"), "tense": ("-15%", "-3Hz"), "scare": ("-20%", "-5Hz")}
TENSE_PAUSE = 0.3                           # tense lines: silence before the last word
BREATH = 0.32                               # scare lines: a short breath in before the line (+ small gap)
WHISPER_GAIN = 0.5                          # whisper lines: quieter, with breathy noise
MUSIC_LEVEL = 0.06                          # quiet pulsing tension bed under everything (0 = off)
MUSIC_BPM = 84

# Narration notes:
#   <1.0>  inside "say" = 1 second pause in the voice.
#   who="man" = line spoken with VOICE2 (echo added with echo=True); captions in yellow.
#   say2 = a second line after the first (gap2 seconds later), spoken in Maya's voice through the door
#          (echo + muffled), captions in pale pink italics. lead = seconds of silence before the voice.
#   count = top-right countdown: "tick" (default), "glitch", "lapse" (spins to 00:00:00 at cue lapse_to,
#          then fades away) or "none".
#   who="rick" = line spoken with VOICE3 through RICK_FX (ffmpeg); captions in pale blue-white.
#   hl     = words to highlight in captions: "y" yellow, "r" red (one per caption chunk).
#   extra  = seconds added after the line + pause (room for effects / holds).
#   Cues ("at", fx times) can be: seconds (1.2), a spoken word ("knocked"),
#   a word plus offset ("knocked+0.8"), "word#2" (2nd time it's said), or "end+0.3" (after the voice ends).
#   fx: boom, hit (shake + red flash + boom), shake, flash (red flash), knock (shake + knock sound),
#       chime (door chime), beep (register), lockbeep, clunk (light going out), drips (seconds between drips),
#       flicker (seed: fluorescent flicker, picture + sound).
#   hum = fluorescent buzz level for the scene (default 1.0 inside, set lower outside).
#   hud=False hides the clock + countdown.  zoom = how far the slow zoom goes (default per scene kind).
#   tone   = "calm" | "tense" | "scare" (see TONES).  [whisper] in "say" whispers the line.
#   reveal = seconds of silence (0.2-0.5) right before a big reveal line.
#   fx ("heartbeat", start, end) = heartbeat that speeds up from start to end (start may be negative:
#       it then begins in the previous scene).
#   RECAP: the first scene is a 1 s glitchy flash of the previous part's last scary frame
#       (visual kind="recap", video=previous part's mp4, at=time of that frame in seconds).

MAN = "man"

RICK = "rick"

STORY = [
    # RECAP: 1 s glitchy flash of Part 3's last frame (Rick's face against the frosted freezer window) + boom
    dict(clock="", hud=False, hum=0.0, say="", seconds=1.0,
         visual=dict(kind="recap", video="night_shift_part3.mp4", at=71.2), fx=[("boom", 0.0), ("glitch", 0)]),

    dict(clock="3:22 AM", hum=0.0, say="You picked B. Lock myself in the back office until six.",
         hl={"B.": "r", "LOCK": "y", "SIX.": "y"}, extra=0.1,
         visual=dict(kind="bigtext", text="[YOU PICKED B.]", at=0.05), fx=[("hit", 0.05)]),

    dict(clock="3:22 AM", tone="tense", say="So I ran into the back office and locked the door.",
         hl={"RAN": "y", "LOCKED": "r"}, extra=0.2,
         visual=dict(kind="officerun", cut="office", lock="locked"),
         fx=[("whoosh", 0.0), ("thud", "office"), ("shake", "office"), ("click", "locked+0.1")]),

    dict(clock="3:23 AM", tone="tense", say="Two hours and thirty-eight minutes until sunrise.",
         hl={"THIRTY-EIGHT": "y", "SUNRISE.": "y"}, extra=0.2,
         visual=dict(kind="office"), fx=[("scrape", 0.15)]),

    dict(clock="3:40 AM", tone="scare", reveal=0.35, say="At 3:40, the freezer camera showed the door... open.",
         hl={"FREEZER": "y", "OPEN.": "r"}, extra=0.4, zoom=1.14,
         visual=dict(kind="fogcam", open="open"), fx=[("hit", "open")]),

    dict(clock="3:41 AM", who=RICK, tone="tense", lead=1.4, say="Maya, it's me. <0.12> You can open the door now.",
         hl={"MAYA,": "y", "NOW.": "r"}, extra=0.2,
         captions=[(0.2, "[KNOCK.]"), (0.7, "[KNOCK.] [KNOCK.]"), (1.2, "[KNOCK.] [KNOCK.] [KNOCK.]")],
         visual=dict(kind="officedoor", feet=True),
         fx=[("knock", 0.2), ("knock", 0.7), ("knock", 1.2)]),

    dict(clock="3:41 AM", tone="tense", count="glitch", say="I didn't move. <0.12> I didn't say a word.",
         hl={"MOVE.": "y", "WORD.": "r"}, extra=0.2,
         visual=dict(kind="corner"), fx=[("heartbeat_start", 0.0)]),

    dict(clock="3:42 AM", tone="scare", count="glitch", hum=0.0, say="Then the voice changed. <0.12> It sounded like me.",
         hl={"CHANGED.": "y", "ME.": "r"}, extra=0.2,
         say2="Maya... it's me. <0.12> Let me in.", gap2=0.2,
         visual=dict(kind="officedoor", feet=True, shift=True)),

    dict(clock="3:42 AM", tone="scare", reveal=0.4, count="glitch",
         say="On the camera... it was wearing my face.", hl={"CAMERA...": "y", "FACE.": "r"}, extra=0.5,
         visual=dict(kind="copycam", face="face"), fx=[("hit", "face"), ("heartbeat_stop", "face")]),

    dict(clock="3:43 AM", tone="scare",
         say="Then I turned around. <0.12> And the man in the yellow raincoat was in the room with me.",
         hl={"TURNED": "y", "YELLOW": "y", "ROOM": "r"}, extra=0.2,
         visual=dict(kind="inroom", turn="turned"), fx=[("whoosh", "turned"), ("hit", "man"), ("drips", 0.6)]),

    dict(clock="3:43 AM", who=MAN, echo=True, say="Don't be scared. <0.12> I worked this shift before you. <0.12> I wrote the note.",
         hl={"BEFORE": "r", "NOTE.": "r"}, extra=0.1,
         visual=dict(kind="hood2"), fx=[("drips", 0.7)]),

    dict(clock="3:44 AM", who=MAN, echo=True, hum=0.4,
         say="It copies whoever it wants to take. <0.12> It took me. <0.12> It's been trying to take Rick all night.",
         hl={"COPIES": "r", "ME.": "r", "RICK": "r"}, extra=0.1,
         visual=dict(kind="flashback"), fx=[("whoosh", 0.0)]),

    dict(clock="3:44 AM", who=MAN, echo=True, say="It can't stand daylight. <0.12> Just stay here... until the sun comes up.",
         hl={"DAYLIGHT.": "r", "SUN": "r"}, extra=0.2,
         visual=dict(kind="point"), fx=[("drips", 0.8)]),

    dict(clock="6:00 AM", count="lapse", lapse_to="up", drone=0.2, hum=0.35,
         say="When the sun came up... he was gone. <0.12> And so was the voice.",
         hl={"SUN": "y", "GONE.": "y"}, extra=0.3,
         visual=dict(kind="timelapse", up="up", gone="gone"), fx=[("whoosh", 0.0), ("birds", "up")]),

    dict(clock="6:01 AM", count="none", tone="tense",
         say="I opened the freezer. <0.12> The real Rick was inside. <0.12> Freezing... but alive.",
         hl={"REAL": "y", "ALIVE.": "y"}, extra=0.2,
         visual=dict(kind="freezeropen"), fx=[("clunk", 0.2), ("birds", 1.0)]),

    dict(clock="6:30 AM", count="none", say="He'd been in there since eleven. <0.12> He never left the store at all.",
         hl={"ELEVEN.": "y", "NEVER": "r"}, extra=0.1,
         visual=dict(kind="morning"), fx=[("birds", 0.3)]),

    dict(clock="11:00 PM", count="none",
         say="The next night, there was a new kid on the night shift. <0.12> And a new rule on the note.",
         hl={"NEW": "y", "RULE": "r"}, extra=1.0,
         visual=dict(kind="newkid", note_at="rule"), fx=[("chime", 0.3), ("whoosh", "rule-0.2")]),

    dict(clock="", hud=False, tone="tense", say="Some shifts... never really end.", hl={"NEVER": "r"}, extra=0.5,
         visual=dict(kind="wave", gone="end+0.15"), fx=[("hit", "end+0.15")]),

    # THE END in neon: hold 3 s after the voice (1 s shorter than before), text + drone fade out together
    dict(clock="", hud=False, captions=False, hum=0.0, drone=0.8,
         say="The end. <0.12> What would you have done? <0.12> Next story... Last Bus.",
         extra=3.0 - PAUSE_AFTER_LINE, fade_out=1.5,
         visual=dict(kind="neon", lines=["THE END"], at=0.05,
                     subs=[("WHAT WOULD YOU HAVE DONE?", (255, 255, 255), "what", "\U0001F447"),
                           ("NEXT STORY: LAST BUS", (255, 210, 63), "next", None)]),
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
    voice, rate0, pitch0 = {MAN: (VOICE2, RATE2, PITCH2), "rick": (VOICE3, RATE3, PITCH3)}.get(who, (VOICE, RATE, PITCH))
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
    if who == "rick" and os.path.exists(mp3) and os.path.getsize(mp3) > 0:
        audio = decode_audio(mp3, af=RICK_FX)                     # almost normal... but off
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
            if self.cfg.get("who") == MAN:                  # yellow captions: keep only red highlights
                caps = [(c0, "\x02" + re.sub(r"[{}]", "", txt)) for c0, txt in caps]
            if self.split:
                caps = [(c0, "\x01" + re.sub(r"[{}\[\]]", "", txt)) if c0 >= t2 else (c0, txt) for c0, txt in caps]
            if self.cfg.get("who") == "rick":
                caps = [(c0, "\x03" + txt) for c0, txt in caps]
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


# ---------------------------------------------------------------- Maya
def draw_maya(d, cx, cy, s=1.0, eyes="normal", look=(0, 0), mouth="flat", arms="counter", legs=False):
    S = s

    def P(x, y):
        return (cx + x * S, cy + y * S)

    def R(x0, y0, x1, y1):
        return (cx + x0 * S, cy + y0 * S, cx + x1 * S, cy + y1 * S)
    d.part("hairback")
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
    d.part("body")
    if legs:
        d.rect(R(-112, 500, -14, 880), (40, 40, 52), r=16 * S)
        d.rect(R(14, 500, 112, 880), (40, 40, 52), r=16 * S)
        d.rect(R(-126, 860, -4, 904), (30, 28, 34), r=12 * S)
        d.rect(R(4, 860, 126, 904), (30, 28, 34), r=12 * S)
    d.rect(R(-34, 60, 34, 126), M_SKIN_D)
    d.rect(R(-152, 100, 152, 560), POLO, r=84 * S)
    d.poly([P(-60, 96), P(0, 140), P(-12, 168), P(-80, 128)], POLO_D)  # collar
    d.poly([P(60, 96), P(0, 140), P(12, 168), P(80, 128)], POLO_D)
    d.rect(R(-9, 138, 9, 236), POLO_D, r=4 * S)
    for by in (170, 210):
        d.circ(*P(0, by), 5 * S, (240, 236, 230))
    # arms
    d.part("arms")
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
    elif arms == "mouth":                                          # right hand comes up over her mouth
        d.line([P(-128, 160), P(-160, 330)], M_SKIN, 50 * S)
        d.ell(R(-188, 110, -70, 250), POLO)
        d.circ(*P(-160, 336), 28 * S, M_SKIN)
        d.ell(R(70, 110, 188, 250), POLO)
    elif arms == "chest":
        d.ell(R(70, 110, 188, 250), POLO)
        d.line([P(150, 200), P(166, 420)], M_SKIN, 48 * S)
        d.ell(R(-188, 110, -70, 250), POLO)
        d.line([P(-150, 200), P(-120, 360), P(-66, 236)], M_SKIN, 48 * S)
        d.ell(R(-104, 196, -36, 262), M_SKIN)                         # hand flat on her chest
        for k in range(4):
            d.rect(R(-102 + k * 15, 180, -90 + k * 15, 230), M_SKIN, r=6 * S)
    d.part("body")
    if arms != "counter":
        d.rect(R(14, 172, 112, 210), YELLOW, r=9 * S)                # GAS & GO logo
        d.text(P(63, 191), STORE, ("heavy", 14 * S), POLO_D)
    else:
        d.rect(R(10, 172, 100, 208), YELLOW, r=9 * S)
        d.text(P(55, 190), STORE, ("heavy", 13 * S), POLO_D)
    # head
    d.part("head")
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
        ew, eh, pr = (24, 29, 8) if eyes == "wide" else ((25, 30, 4) if eyes == "tiny" else (18, 22, 10))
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
    elif mouth == "grin":                                          # smiling far too wide
        d.ell(R(-74, 40, 74, 112), (40, 14, 20))
        d.rect(R(-76, 36, 76, 70), M_SKIN)
        d.rect(R(-62, 70, 62, 84), (246, 244, 236))
        for k in range(-48, 60, 16):
            d.line([P(k, 70), P(k, 84)], (190, 186, 176), 2 * S)
        d.arc(R(-76, 30, 76, 112), 10, 170, (90, 40, 40), 4 * S)
    elif mouth == "frown":
        d.arc(R(-20, 70, 20, 94), 200, 340, (80, 30, 36), 5 * S)
    else:
        d.line([P(-17, 74), P(17, 74)], (80, 30, 36), 5 * S)
    if arms == "mouth":
        d.part("phonearm")
        hand, hand_d = (170, 114, 84), (112, 72, 52)
        d.line([P(150, 200), P(150, 330), P(40, 120)], hand, 48 * S)
        d.ell(R(-48, 46, 54, 116), hand_d)
        d.ell(R(-44, 50, 50, 112), hand)
        for k in range(4):
            d.rect(R(-42 + k * 23, 26, -22 + k * 23, 76), hand_d, r=9 * S)
            d.rect(R(-40 + k * 23, 28, -24 + k * 23, 74), hand, r=8 * S)


# ---------------------------------------------------------------- the man in the yellow raincoat
def draw_man(d, cx, top, h, eyes=0.0, arms="down", wave=0.0):
    """Tall man, hood up, face in total shadow. top = top of the hood, h = full height."""
    u = h / 1000

    def P(x, y):
        return (cx + x * u, top + y * u)

    def R(x0, y0, x1, y1):
        return (cx + x0 * u, top + y0 * u, cx + x1 * u, top + y1 * u)
    d.part("body")
    d.rect(R(-70, 900, -14, 1000), (30, 28, 34), r=10 * u)              # boots
    d.rect(R(14, 900, 70, 1000), (30, 28, 34), r=10 * u)
    d.poly([P(-120, 160), P(120, 160), P(200, 920), P(-200, 920)], COAT)  # coat
    d.poly([P(40, 160), P(120, 160), P(200, 920), P(70, 920)], COAT_D)
    d.line([P(0, 230), P(0, 915)], COAT_D, 6 * u)
    for y in (330, 470, 610, 750):
        d.rect(R(-24, y, -6, y + 34), (90, 70, 30), r=4 * u)
    d.part("arms")
    if arms in ("down", "point", "wave"):
        d.poly([P(-118, 170), P(-160, 190), P(-210, 640), P(-150, 650)], COAT)
        d.ell(R(-212, 630, -148, 720), WET_HAND)
    if arms == "down":
        d.poly([P(118, 170), P(160, 190), P(210, 640), P(150, 650)], COAT_D)
        d.ell(R(148, 630, 212, 720), WET_HAND)
    elif arms == "point":                                          # pointing at the window
        d.line([P(110, 200), P(300, 112)], COAT_D, 80 * u)
        d.ell(R(276, 78, 340, 142), WET_HAND)
        d.line([P(320, 104), P(376, 92)], WET_HAND, 18 * u)
    elif arms == "wave":
        hx = 250 + 70 * wave
        d.line([P(110, 200), P(230, 100), P(hx, -60)], COAT_D, 70 * u)
        d.ell(R(hx - 36, -120, hx + 36, -30), WET_HAND)
    # hood
    d.part("head")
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


# ---------------------------------------------------------------- idle motion (every character, every scene)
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


# ---------------------------------------------------------------- 1, 10: outside
CANOPY_LIGHTS = [130, 310, 490, 670]


def exterior_parts(lights_on, sign_on=True, morning=False):
    img, d = canvas()
    rng = random.Random(11)
    d.grad((0, 0, W, 1280), *(((110, 166, 232), (255, 196, 150)) if morning else ((8, 10, 34), (54, 30, 84))))
    if not morning:
        for _ in range(80):
            d.circ(rng.uniform(0, W), rng.uniform(0, 820), rng.uniform(1, 2.6), (225, 225, 255, rng.randint(60, 200)))
        d.circ(170, 240, 46, (236, 232, 210))
        d.circ(190, 228, 40, (16, 14, 44))
    else:
        d.glow(200, 900, 260, (255, 220, 160), 0.6)
        d.circ(200, 900, 80, (255, 236, 180))
    for x0, x1, top in ((0, 260, 1040), (230, 520, 1080), (820, W, 1000)):       # far trees
        d.ell((x0, top, x1, top + 300), (60, 96, 74) if morning else (20, 18, 46))
    d.rect((0, 1170, W, 1290), (84, 110, 86) if morning else (24, 22, 46))
    # store
    d.rect((540, 860, 1080, 1290), (150, 140, 156) if morning else (64, 60, 86))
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
    d.grad((0, 1290, W, 1560), *(((132, 130, 138), (112, 110, 118)) if morning else ((44, 42, 62), (34, 32, 50))))
    d.rect((0, 1560, W, H), (80, 78, 86) if morning else (20, 18, 30))
    if morning:
        d.rect((0, 1540, W, 1572), (190, 188, 180))                              # curb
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
    glow(img, 820, 1090, 330, (200, 255, 220), 0.12 if morning else 0.35)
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
#  PART 2 SCENE KINDS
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


def puddle(img, cx, cy, rx, ry, a=110):
    lay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=(200, 226, 238, a))
    d.ellipse((cx - rx * 0.6, cy - ry * 0.55, cx + rx * 0.2, cy - ry * 0.1), fill=(255, 255, 255, int(a * 0.6)))
    img.paste(lay, (0, 0), lay)


def man_back_layer(cx, top, h):
    """The man seen from behind: hood up, no face."""
    def fn(d):
        draw_man(d, cx, top, h)
        u = h / 1000
        d.ell((cx - 150 * u, top, cx + 150 * u, top + 300 * u), COAT)          # back of the hood covers the face
        d.ell((cx + 40 * u, top + 10 * u, cx + 150 * u, top + 290 * u), COAT_D)
        d.line([(cx, top + 20 * u), (cx, top + 280 * u)], COAT_D, 6 * u)
        for x, y0, y1 in ((-90, 50, 160), (60, 40, 140)):
            d.line([(cx + x * u, top + y0 * u), (cx + (x + 4) * u, top + y1 * u)], (255, 246, 200, 120), 5 * u)
    return layer(fn)


def key_on_counter(img, x, y, s=0.5, pud=1.0):
    k = key_sprite()
    k = k.resize((int(k.width * s), int(k.height * s)), Image.LANCZOS)
    puddle(img, x + k.width * 0.45, y + k.height * 0.55, 150 * s * 2 * pud, 26 * s * 2 * pud, 120)
    img.paste(k, (int(x), int(y)), k)


# ---------------------------------------------------------------- 2: the standoff
def standoff_setup(sc):
    base = store_scene(maya=dict(cx=680, cy=TOP_Y - 330, eyes="normal", look=(0, 1), mouth="flat", arms="phone"))
    glow(base, 680, TOP_Y - 120, 150, (150, 200, 255), 0.35)
    return {"base": base, "man": man_back_layer(300, 470, 1420), "focus": (520, 1000),
            "blinks": blink_times(sc.dur, 7),
            "drips": Drips([(80, 1460), (520, 1460), (220, 1780), (380, 1790)], 1880, 2, 1.4)}


def standoff_frame(st, sc, t, f):
    img = st["base"].copy()
    p = 0.35 + 0.65 * min(1, t / sc.dur)
    puddle(img, 300, 1880, 340 * p, 50 * p)
    img.paste(st["man"], (0, 0), st["man"])
    st["drips"].draw(img, t)
    return img


# ---------------------------------------------------------------- 3: wall clock
def wallclock_setup(sc):
    img, d = canvas()
    d.grad((0, 0, W, H), (204, 228, 214), (160, 186, 174))
    d.rect((0, 0, W, 150), (122, 140, 132))
    d.rect((140, 100, 940, 126), FLUORO, r=10)
    img = down(img)
    glow(img, 540, 113, 380, (230, 255, 240), 0.55)

    def fn(d):
        cx, cy, r = 540, 880, 400
        d.circ(cx + 14, cy + 24, r + 30, (0, 0, 0, 60))
        d.circ(cx, cy, r + 30, (40, 44, 50))
        d.circ(cx, cy, r, (248, 248, 242))
        for k in range(60):
            a = math.radians(k * 6)
            r0 = r - (46 if k % 5 == 0 else 22)
            d.line([(cx + math.sin(a) * r0, cy - math.cos(a) * r0), (cx + math.sin(a) * (r - 10), cy - math.cos(a) * (r - 10))],
                   INK, 10 if k % 5 == 0 else 4)
        for n in range(1, 13):
            a = math.radians(n * 30)
            d.text((cx + math.sin(a) * (r - 100), cy - math.cos(a) * (r - 100) + 4), str(n), ("heavy", 64), INK)
        d.text((cx, cy + 170), STORE, ("heavy", 30), POLO)
    lay = layer(fn)
    img.paste(lay, (0, 0), lay)
    v = sc.visual
    return {"base": fluoro_grade(img), "m0": v["m0"], "m1": v["m1"], "focus": (540, 880)}


def hand_line(img, cx, cy, ang, length, width, col, tail=40):
    d = ImageDraw.Draw(img, "RGBA")
    a = math.radians(ang)
    x1, y1 = cx + math.sin(a) * length, cy - math.cos(a) * length
    x0, y0 = cx - math.sin(a) * tail, cy + math.cos(a) * tail
    d.line((x0, y0, x1, y1), fill=col, width=width)
    d.ellipse((x1 - width / 2, y1 - width / 2, x1 + width / 2, y1 + width / 2), fill=col)


def wallclock_frame(st, sc, t, f):
    img = st["base"].copy()
    p = min(1, max(0, (t - 0.3) / max(0.5, sc.voice_end - 0.2)))
    mins = st["m0"] + (st["m1"] - st["m0"]) * p
    hand_line(img, 540, 880, (3 + mins / 60) * 30, 210, 26, INK)
    hand_line(img, 540, 880, mins * 6, 320, 16, INK)
    hand_line(img, 540, 880, (mins * 60) * 6, 340, 6, RED, tail=70)
    d = ImageDraw.Draw(img)
    d.ellipse((524, 864, 556, 896), fill=RED)
    return img


# ---------------------------------------------------------------- 4: he walks out, leaves the key
def leave_setup(sc):
    v = sc.visual
    base = store_scene(maya=dict(cx=680, cy=TOP_Y - 330, eyes="normal", look=(-1, 0.3), mouth="flat", arms="phone"))
    puddle(base, 300, 1880, 340, 50)
    key_on_counter(base, 330, TOP_Y - 90, 0.5)
    return {"base": base, "man": man_back_layer(300, 470, 1420), "t0": sc.cue(v.get("go"), 0.5),
            "t1": sc.cue(v.get("gone"), 2.0) + 0.2, "focus": (420, 1050)}


def leave_frame(st, sc, t, f):
    img = st["base"].copy()
    p = min(1, max(0, (t - st["t0"]) / (st["t1"] - st["t0"])))
    if p < 1:
        e = p * p
        sp = st["man"]
        s = 1 - 0.18 * e
        sm = sp.resize((int(W * s), int(H * s)), Image.BILINEAR)
        x = int(300 - 300 * s + e * 1100)
        y = int(1880 - 1880 * s - 40 * e)
        if p > 0.7:
            sm = with_alpha(sm, 1 - (p - 0.7) / 0.3)
        img.paste(sm, (x, y + int(abs(math.sin(t * 8)) * 10 * min(1, p * 5))), sm)
    return img


# ---------------------------------------------------------------- 5: breathing out
def relief_setup(sc):
    back = interior_back()
    front = counter_front()
    key_on_counter(front, 330, TOP_Y - 90, 0.5)
    kw = dict(cx=560, cy=TOP_Y - 330, mouth="o", arms="counter")
    return {"back": back, "front": front, "closed": layer(lambda d: draw_maya(d, eyes="closed", **kw)),
            "open": layer(lambda d: draw_maya(d, eyes="normal", look=(1, 0.6), **dict(kw, mouth="flat"))),
            "t_open": sc.cue(sc.visual.get("open"), 1.8), "focus": (560, 900)}


def relief_frame(st, sc, t, f):
    img = st["back"].copy()
    drop = 24 * (1 - (1 - min(1, max(0, (t - 0.2) / 1.2))) ** 3)
    m = st["closed"] if t < st["t_open"] else st["open"]
    img.paste(m, (0, int(drop)), m)
    img.paste(st["front"], (0, 0), st["front"])
    return fluoro_grade(img)


# ---------------------------------------------------------------- 6, 8: full-screen security cameras
def cctv(img):
    g = img.convert("L")
    im = Image.merge("RGB", [g.point(lambda v: int(v * 0.72)), g.point(lambda v: int(v * 0.97)),
                             g.point(lambda v: int(v * 0.82))])
    d = ImageDraw.Draw(im)
    for y in range(0, H, 5):
        d.line((0, y, W, y), fill=(0, 0, 0), width=2)
    return Image.blend(im, Image.new("RGB", im.size, (0, 0, 0)), 0.1)


def cctv_overlay(img, st, t, f, label):
    nz = st["noise"][f % 4]
    img = Image.blend(img, Image.merge("RGB", [nz, nz, nz]), 0.07)
    d = ImageDraw.Draw(img)
    for (x, y, sx, sy) in ((60, 260, 1, 1), (W - 60, 260, -1, 1), (60, 1840, 1, -1), (W - 60, 1840, -1, -1)):
        d.line((x, y, x + 80 * sx, y), fill=(230, 255, 236), width=6)
        d.line((x, y, x, y + 80 * sy), fill=(230, 255, 236), width=6)
    d.text((96, 330), label, font=mono(40), fill=(230, 255, 236), anchor="ls")
    if (f // 15) % 2 == 0:
        d.ellipse((W - 230, 296, W - 202, 324), fill=(255, 40, 50))
    d.text((W - 96, 330), "REC", font=mono(40), fill=(255, 80, 90), anchor="rs")
    hh, mm = st["clock"].split()[0].split(":")
    d.text((W - 96, 1800), f"{int(hh):02d}:{mm}:{11 + int(t):02d}", font=mono(40), fill=(230, 255, 236), anchor="rs")
    return img


def cctv_noise():
    rng = np.random.default_rng(2)
    return [Image.fromarray((rng.random((H // 2, W // 2)) * 255).astype(np.uint8)).resize((W, H)) for _ in range(4)]


def shape_layer():
    def fn(d):
        sh = (14, 14, 18)
        d.ell((380, 250, 560, 470), sh)
        d.rect((340, 420, 600, TOP_Y), sh, r=110)
        d.poly([(340, 520), (290, 1000), (330, 1010), (380, 560)], sh)
        d.poly([(600, 520), (650, 1000), (610, 1010), (560, 560)], sh)
    return layer(fn)


def regcam_setup(sc):
    shp = shape_layer()
    a = store_scene(maya=dict(cx=640, cy=TOP_Y - 330, eyes="normal", look=(1, 0.6)), extra_back=shp)
    return {"a": cctv(a), "noise": cctv_noise(), "clock": sc.cfg["clock"], "focus": (520, 700)}


def regcam_frame(st, sc, t, f):
    st["post"] = lambda img, t, f: cctv_overlay(img, st, t, f, "CAM 3  REGISTER")
    return st["a"].copy()


def freezer_door(fog=1.0, hand=0.0):
    img, d = canvas()
    d.grad((0, 0, W, H), (176, 186, 184), (120, 130, 128))
    d.rect((0, 1500, W, H), (110, 118, 118))
    d.rect((150, 260, 930, 1560), (150, 156, 160), r=10)
    d.rect((180, 290, 900, 1560), (196, 202, 206), r=8)
    for y in (1180, 1300):
        d.rect((180, y, 900, y + 14), (160, 166, 170))
    d.rect((800, 760, 850, 1040), (110, 114, 120), r=12)
    d.rect((380, 420, 700, 720), (70, 74, 78), r=16)
    d.rect((398, 438, 682, 702), (30, 34, 36), r=10)
    d.rect((560, 1380, 860, 1440), (240, 236, 220), r=6)
    d.text((710, 1410), "WALK-IN", ("heavy", 34), (40, 40, 44))
    img = down(img)
    if fog > 0:
        fl = Image.new("L", (W, H), 0)
        ImageDraw.Draw(fl).rounded_rectangle((398, 438, 682, 702), 10, fill=int(235 * fog))
        img = Image.composite(Image.new("RGB", (W, H), (226, 238, 234)), img, fl.filter(ImageFilter.GaussianBlur(6)))
        dd = ImageDraw.Draw(img)
        rng = random.Random(4)
        for _ in range(9):
            x = rng.uniform(410, 670)
            dd.line((x, rng.uniform(600, 660), x + rng.uniform(-2, 2), 702), fill=(160, 178, 172), width=4)
    if hand > 0:
        hm = Image.new("L", (W, H), 0)
        hd = ImageDraw.Draw(hm)
        hd.ellipse((490, 550, 600, 680), fill=int(170 * hand))
        for fx, fy in ((488, 470), (518, 455), (548, 458), (576, 474)):
            hd.rounded_rectangle((fx, fy, fx + 24, fy + 110), 12, fill=int(170 * hand))
        hd.rounded_rectangle((590, 590, 660, 616), 12, fill=int(170 * hand))
        img = Image.composite(Image.new("RGB", (W, H), (60, 74, 70)), img, hm.filter(ImageFilter.GaussianBlur(3)))
    return img


def freezercam_setup(sc):
    return {"a": cctv(freezer_door(1.0, 0.25)), "b": cctv(freezer_door(1.0, 1.0)), "noise": cctv_noise(),
            "clock": sc.cfg["clock"], "t_h": sc.cue(sc.visual.get("hand"), 1.5), "focus": (540, 580)}


def freezercam_frame(st, sc, t, f):
    img = Image.blend(st["a"], st["b"], min(1, max(0, (t - st["t_h"] + 0.2) / 0.5)))
    st["post"] = lambda img, t, f: cctv_overlay(img, st, t, f, "CAM 4  FREEZER")
    return img


# ---------------------------------------------------------------- 7: the hallway behind her
def hallway_setup(sc):
    img, d = canvas()
    d.rect((0, 0, W, H), (186, 208, 196))
    d.poly([(0, 0), (W, 0), (700, 600), (380, 600)], (150, 168, 160))              # ceiling
    d.poly([(0, 0), (380, 600), (380, 1180), (0, H)], (176, 200, 188))              # left wall
    d.poly([(W, 0), (700, 600), (700, 1180), (W, H)], (164, 188, 176))              # right wall
    d.poly([(0, H), (380, 1180), (700, 1180), (W, H)], (150, 160, 154))             # floor
    for k in range(1, 9):
        y = 1180 + (H - 1180) * (k / 9) ** 1.8
        x0 = 380 - 380 * (y - 1180) / (H - 1180)
        x1 = 700 + 380 * (y - 1180) / (H - 1180)
        d.line([(x0, y), (x1, y)], (136, 146, 140), 3)
    d.rect((480, 140, 600, 168), FLUORO, r=8)
    d.rect((500, 470, 580, 486), FLUORO, r=6)
    d.rect((60, 760, 220, 1060), (120, 140, 132))                                   # boxes on the side
    d.rect((80, 640, 200, 770), (140, 120, 90))
    # steel freezer door at the end
    d.rect((392, 640, 688, 1180), (150, 156, 160))
    d.rect((404, 652, 676, 1180), (198, 204, 208))
    d.rect((470, 700, 610, 820), (60, 64, 68), r=8)
    d.rect((478, 708, 602, 812), (220, 232, 228), r=6)
    d.rect((630, 880, 652, 1010), (110, 114, 120), r=8)
    for y in (1040, 1100):
        d.rect((404, y, 676, y + 8), (170, 176, 180))
    img = down(img)
    glow(img, 540, 154, 260, (230, 255, 240), 0.5)
    glow(img, 540, 478, 160, (230, 255, 240), 0.4)
    return {"base": fluoro_grade(img), "focus": (540, 900)}


def hallway_frame(st, sc, t, f):
    img = st["base"]
    if t < 0.35:                                                  # whip-pan as she spins around
        k = 1 - t / 0.35
        img = img.filter(ImageFilter.BoxBlur(int(4 + 30 * k)))
        out = Image.new("RGB", (W, H))
        dx = int(-900 * k ** 2)
        out.paste(img, (dx, 0))
        out.paste(img, (dx + W, 0))
        return out
    return img.copy()


# ---------------------------------------------------------------- 9, 11: Rick's texts
PH = (150, 230, 930, 1420)


def phone_base(name="Rick (Manager)", letter="R"):
    back = darken(blur(store_scene(), 24), 0.45)

    def fn(d):
        x0, y0, x1, y1 = PH
        d.rect((x0 + 20, y0 + 30, x1 + 20, y1 + 80), (0, 0, 0, 90), r=90)
        d.rect((x0, y0, x1, y1 + 60), (24, 24, 30), r=90)
        d.rect((x0 + 22, y0 + 22, x1 - 22, y1 + 40), (14, 14, 18), r=72)
        d.rect((x0 + 22, y0 + 22, x1 - 22, y0 + 250), (32, 32, 40), r=72)
        d.rect((x0 + 22, y0 + 160, x1 - 22, y0 + 250), (32, 32, 40))
        d.rect((x0 + 290, y0 + 40, x1 - 290, y0 + 74), (0, 0, 0), r=17)
        d.circ(540, y0 + 140, 44, (100, 110, 130))
        d.text((540, y0 + 142), letter, ("heavy", 46), WHITE)
        d.text((540, y0 + 218), name, ("bold", 36), WHITE)
        d.text((x0 + 70, y0 + 140), "<", ("bold", 54), (80, 150, 255))
        d.rect((x0 + 60, y1 - 50, x1 - 60, y1 + 10), (40, 40, 50), r=30)
        d.text((x0 + 110, y1 - 20), "Text Message", ("semi", 30), (120, 120, 132), "lm")
        # fingers holding it
        for y in (1000, 1110, 1220):
            d.rect((x0 - 40, y, x0 + 30, y + 86), M_SKIN, r=40)
        d.rect((x1 - 30, 1080, x1 + 50, 1180), M_SKIN, r=40)
    lay = layer(fn)
    back.paste(lay, (0, 0), lay)
    return back


def bubble(text, w_max=560):
    f = font("semi", 46)
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and f.getlength(cur + " " + w) > w_max - 70:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    lines.append(cur)
    bw = int(max(f.getlength(l) for l in lines) + 70)
    bh = int(len(lines) * 60 + 44)
    im = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, bw - 1, bh - 1), 34, fill=(58, 58, 66))
    for i, l in enumerate(lines):
        d.text((35, 22 + i * 60), l, font=f, fill=WHITE)
    return im


def typing_bubble(dots):
    im = Image.new("RGBA", (170, 96), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, 169, 95), 40, fill=(58, 58, 66))
    for i in range(3):
        c = 200 if i == dots else 120
        d.ellipse((34 + i * 40 - 12, 36, 34 + i * 40 + 12, 60), fill=(c, c, c + 8))
    return im


def phone_setup(sc):
    v = sc.visual
    msgs = [(None, m) for m in v.get("history", [])] + [(sc.cue(m["at"], 0.5), m.get("text") or m) for m in v.get("msgs", [])]
    mk = (lambda m: emoji_sprite(m["emoji"], 130) if isinstance(m, dict) else bubble(m))
    st = {"base": phone_base(v.get("name", "Rick (Manager)"), v.get("letter", "R")),
          "msgs": [(t0, mk(txt)) for t0, txt in msgs], "focus": (540, 760),
          "typing": [sc.cue(c) for c in v["typing"]] if v.get("typing") else None}
    return st


def phone_frame(st, sc, t, f):
    img = st["base"].copy()
    y = PH[1] + 300
    for t0, b in st["msgs"]:
        if t0 is not None and t < t0:
            break
        k = 99 if t0 is None else f - int(round(t0 * FPS))
        paste_pop(img, b, PH[0] + 60 + b.width / 2, y + b.height / 2, k)
        y += b.height + 26
    tp = st["typing"]
    if tp and tp[0] <= t < tp[1]:
        tb = typing_bubble(int(t * 6) % 3)
        img.paste(tb, (PH[0] + 60, int(y)), tb)
    return img


# ---------------------------------------------------------------- 10: rule 3, glitching
def glitchrule_setup(sc):
    sc.visual.setdefault("write_from", 0)
    st = rule_setup(sc)
    st["t0"], st["t1"] = -3.0, -2.0
    a = st["text"].split()[3]
    red = Image.new("RGBA", st["text"].size, RED + (0,))
    red.putalpha(a)
    st["text_ink"], st["text_red"] = st["text"], red
    return st


def glitchrule_frame(st, sc, t, f):
    rng = random.Random(f // 2)
    st["text"] = st["text_red"] if rng.random() < 0.55 else st["text_ink"]
    img = rule_frame(st, sc, t + 1.0, f)
    if rng.random() < 0.6:                                         # torn horizontal slices
        out = img.copy()
        for _ in range(rng.randint(2, 6)):
            y0 = rng.randint(300, 1400)
            h = rng.randint(14, 90)
            dx = rng.randint(-50, 50)
            out.paste(img.crop((0, y0, W, y0 + h)), (dx, y0))
        img = out
    if rng.random() < 0.25:
        img = Image.blend(img, Image.new("RGB", (W, H), RED), 0.22)
    return img


# ---------------------------------------------------------------- 12: the wet key
def wetkey_setup(sc):
    back = darken(blur(interior_back(), 20), 0.7)

    def fn(d):
        d.grad((0, 560, W, H), (200, 204, 196), (236, 240, 232))
        d.rect((0, 540, W, 576), (176, 180, 172))
    lay = layer(fn)
    back.paste(lay, (0, 0), lay)
    puddle(back, 560, 1080, 430, 120, 120)
    k = key_sprite()
    k = k.resize((int(k.width * 2.0), int(k.height * 2.0)), Image.LANCZOS)
    back.paste(k, (120, 720), k)
    return {"base": fluoro_grade(back), "focus": (600, 1000),
            "drips": Drips([(470, 1250), (640, 1290)], 1330, 6, 1.0)}


def wetkey_frame(st, sc, t, f):
    img = st["base"].copy()
    st["drips"].draw(img, t)
    return img


# =====================================================================
#  PART 3 SCENE KINDS
# =====================================================================
RING_PERIOD, RING_ON = 1.8, 1.15              # Rick's ringtone cadence (shared by picture + sound)
RICK_PALE, RICK_PALE_D = (204, 216, 220), (166, 182, 190)


def ring_on(abs_t):
    return (abs_t % RING_PERIOD) < RING_ON


def draw_maya_back(d, cx, cy, s=1.0, legs=False):
    S = s

    def P(x, y):
        return (cx + x * S, cy + y * S)

    def R(x0, y0, x1, y1):
        return (cx + x0 * S, cy + y0 * S, cx + x1 * S, cy + y1 * S)
    d.part("body")
    if legs:
        d.rect(R(-118, 640, -14, 1010), (40, 40, 52), r=16 * S)
        d.rect(R(14, 640, 118, 1010), (40, 40, 52), r=16 * S)
        d.rect(R(-128, 990, -8, 1036), (30, 28, 34), r=12 * S)
        d.rect(R(8, 990, 128, 1036), (30, 28, 34), r=12 * S)
    d.rect(R(-160, 100, 160, 700), POLO, r=90 * S)
    d.rect(R(-34, 60, 34, 126), M_SKIN_D)
    d.part("head")
    d.circ(*P(0, 0), 100 * S, M_HAIR)
    for x, y, r in ((0, -150, 98), (-74, -118, 62), (74, -118, 62), (-44, -206, 58), (44, -206, 58), (0, -222, 62)):
        d.circ(*P(x, y), r * S, M_HAIR)
    d.rect(R(-62, -116, 62, -96), POLO_D, r=10 * S)
    for sx in (-1, 1):
        d.part("arms")
        d.ell(R(sx * 128 - 58 if sx > 0 else -190, 110, sx * 128 + 58 if sx < 0 else 190, 260), POLO)
        d.line([P(sx * 165, 200), P(sx * 190, 420)], M_SKIN, 50 * S)
        d.part("head")
        d.circ(*P(sx * 92, 14), 21 * S, M_SKIN_D)


def call_screen(status, w=780, h=1250):
    im = grad_img(w, h, (36, 40, 58), (12, 12, 18)).convert("RGBA")
    d = ImageDraw.Draw(im)
    d.ellipse((w / 2 - 120, 150, w / 2 + 120, 390), fill=(100, 110, 130))
    d.text((w / 2, 272), "R", font=heavy(130), fill=WHITE, anchor="mm")
    d.text((w / 2, 470), "Rick (Manager)", font=heavy(62), fill=WHITE, anchor="mm")
    d.text((w / 2, 545), status, font=font("semi", 46), fill=(190, 196, 210), anchor="mm")
    for i, lab in enumerate(("mute", "keypad", "speaker")):
        x = w / 2 + (i - 1) * 220
        d.ellipse((x - 70, 760, x + 70, 900), fill=(60, 64, 78))
        d.text((x, 940), lab, font=font("semi", 30), fill=(190, 196, 210), anchor="mm")
    d.ellipse((w / 2 - 80, 1010, w / 2 + 80, 1170), fill=(230, 50, 60))
    d.rounded_rectangle((w / 2 - 46, 1080, w / 2 + 46, 1104), 12, fill=WHITE)
    return im


def phone_frame_img(screen, scale=1.0):
    """A phone (bezel + screen) as an RGBA sprite."""
    w, h = 780 + 44, 1250 + 44
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w - 1, h - 1), 90, fill=(24, 24, 30))
    m = Image.new("L", screen.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, screen.width - 1, screen.height - 1), 70, fill=255)
    im.paste(screen, (22, 22), m)
    d.rounded_rectangle((w / 2 - 110, 40, w / 2 + 110, 74), 17, fill=(0, 0, 0))
    if scale != 1.0:
        im = im.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    return im


# draw Maya holding the phone to her ear
def maya_ear(d, cx, cy, s=1.0, eyes="normal", look=(0, 0), mouth="flat"):
    draw_maya(d, cx, cy, s, eyes=eyes, look=look, mouth=mouth, arms="counter")
    S = s

    def P(x, y):
        return (cx + x * S, cy + y * S)
    d.part("phonearm")                                   # arm + phone move with her head, shake when scared
    d.ell((cx + 70 * S, cy + 110 * S, cx + 188 * S, cy + 250 * S), POLO)
    d.line([P(150, 200), P(190, 330), P(118, 70)], M_SKIN, 48 * S)
    d.poly([P(70, -60), P(122, -54), P(132, 100), P(80, 106)], (30, 30, 38))
    d.poly([P(78, -50), P(116, -46), P(124, 92), P(86, 96)], (60, 70, 100))
    d.circ(*P(126, 64), 30 * S, M_SKIN)


def calling_setup(sc):
    cy = TOP_Y - 330
    rig = Rig(lambda d, closed=False: maya_ear(d, 680, cy, eyes="closed" if closed else "normal", look=(-0.6, 0.2)),
              neck=(680, cy + 80), base=(680, cy + 560), seed=21, grade=True)
    return {"back": fluoro_grade(interior_back()), "front": grade_rgba(counter_front()), "rig": rig,
            "focus": (420, 760), "screens": [phone_frame_img(call_screen(s), 0.5)
                                             for s in ("calling", "calling.", "calling..", "calling...")]}


def calling_frame(st, sc, t, f):
    img = st["back"].copy()
    st["rig"].paste(img, t)
    img.paste(st["front"], (0, 0), st["front"])
    sp = st["screens"][int(t * 3) % 4]
    k = min(1, t / 0.35)
    e = 1 - (1 - k) ** 3
    img.paste(sp, (int(40 - 420 * (1 - e)), 300), sp)
    return img


def emptystore_setup(sc):
    return {"base": store_scene(), "focus": (130, 800)}


def emptystore_frame(st, sc, t, f):
    return st["base"].copy()


def frost_edges(img, box, seed, amount=1.0):
    x0, y0, x1, y1 = box
    rng = random.Random(seed)
    lay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    for _ in range(int(220 * amount)):
        side = rng.randint(0, 3)
        if side == 0:
            x, y = rng.uniform(x0, x1), y0 + abs(rng.gauss(0, 18))
        elif side == 1:
            x, y = rng.uniform(x0, x1), y1 - abs(rng.gauss(0, 10))
        elif side == 2:
            x, y = x0 + abs(rng.gauss(0, 18)), rng.uniform(y0, y1)
        else:
            x, y = x1 - abs(rng.gauss(0, 18)), rng.uniform(y0, y1)
        r = rng.uniform(3, 12)
        d.ellipse((x - r, y - r, x + r, y + r), fill=(235, 248, 255, rng.randint(90, 200)))
    lay = lay.filter(ImageFilter.GaussianBlur(1.5))
    img.paste(lay, (0, 0), lay)


def frosthall_setup(sc):
    st = hallway_setup(sc)
    base = st["base"]
    frost_edges(base, (392, 640, 688, 1180), 3)
    frost_edges(base, (470, 700, 610, 820), 4, 0.5)
    lit = base.copy()
    glow(lit, 540, 1182, 200, (160, 220, 255), 0.75)
    ImageDraw.Draw(lit).rectangle((404, 1176, 676, 1186), fill=(200, 236, 255))
    return {"base": base, "lit": lit, "focus": (540, 920)}


def frosthall_frame(st, sc, t, f):
    on = ring_on(sc.start + t)
    if on and int((sc.start + t) * 10) % 3 == 0:
        return Image.blend(st["base"], st["lit"], 0.7)
    return (st["lit"] if on else st["base"]).copy()


def callscreen_setup(sc):
    v = sc.visual
    back = darken(blur(store_scene(), 24), 0.45)
    hand = layer(lambda d: [d.rect((80, y, 160, y + 90), M_SKIN, r=40) for y in (1020, 1130, 1240)]
                 + [d.rect((920, 1100, 1000, 1200), M_SKIN, r=40)])
    return {"back": back, "hand": hand, "t_ans": sc.cue(v.get("answer"), -1) if v.get("answer") else -1.0,
            "timer0": v.get("timer0", 0), "cache": {}, "focus": (540, 760), "seed": 30 + sc.idx}


def held(t, seed, amp=2.4):
    """Offset for a phone held in shaking hands: slow breathing bob + tremble."""
    jx, jy = tremble(t, seed, amp)
    return int(round(jx)), int(round(jy + 5 * math.sin(2 * math.pi * t / 3.3 + seed)))


def callscreen_frame(st, sc, t, f):
    img = st["back"].copy()
    if t < st["t_ans"]:
        status = "calling" + "." * (int(t * 3) % 4)
    else:
        secs = st["timer0"] + 1 + int(max(0, t - max(0, st["t_ans"])))
        status = f"{secs // 60:02d}:{secs % 60:02d}"
    if status not in st["cache"]:
        st["cache"][status] = phone_frame_img(call_screen(status), 0.95)
    sp = st["cache"][status]
    ox, oy = held(t, st["seed"])
    img.paste(sp, (int(540 - sp.width / 2) + ox, 170 + oy), sp)
    img.paste(st["hand"], (ox, oy), st["hand"])
    return img


def faceclose_setup(sc):
    back = darken(blur(store_scene(), 16), 0.8)
    rig = Rig(lambda d, closed=False: maya_ear(d, 520, 860, 2.0, eyes="closed" if closed else "wide",
                                               look=(-0.3, 0), mouth="o"),
              neck=(520, 860 + 160), base=(520, 860 + 1120), s=2.0, seed=22, scared=True, grade=True, breath=0.009)
    return {"base": fluoro_grade(back), "rig": rig, "focus": (500, 800)}


def faceclose_frame(st, sc, t, f):
    img = st["base"].copy()
    st["rig"].paste(img, t)
    return img


def cracks(seed, box, n=7):
    x0, y0, x1, y1 = box
    rng = random.Random(seed)
    cx, cy = (x0 + x1) / 2 + rng.uniform(-30, 30), (y0 + y1) / 2 + rng.uniform(-20, 20)
    lines = []
    for k in range(n):
        a = k / n * 2 * math.pi + rng.uniform(-0.3, 0.3)
        pts, x, y = [(cx, cy)], cx, cy
        for _ in range(6):
            a += rng.uniform(-0.5, 0.5)
            x += math.cos(a) * rng.uniform(20, 46)
            y += math.sin(a) * rng.uniform(20, 46)
            x, y = min(max(x, x0), x1), min(max(y, y0), y1)
            pts.append((x, y))
        lines.append(pts)
    return lines


def frostdoor_setup(sc):
    base = freezer_door(fog=1.0)
    frost_edges(base, (180, 290, 900, 1560), 9, 1.6)
    frost_edges(base, (398, 438, 682, 702), 10, 0.8)
    base = fluoro_grade(base)
    cr = base.copy()
    d = ImageDraw.Draw(cr)
    for pts in cracks(2, (404, 444, 676, 696), 9):
        d.line(pts, fill=(255, 255, 255), width=4, joint="curve")
        d.line(pts, fill=(150, 190, 210), width=1)
    maya = Rig(lambda d, closed=False: draw_maya_back(d, 320, 1250, 1.6), neck=(320, 1250 + 128),
               base=(320, 1250 + 1120), s=1.6, seed=23, scared=True, order=("body", "head", "arms"), blink=False)
    return {"base": base, "cracked": cr, "maya": maya, "t_th": sc.cue(sc.visual.get("thud"), 0.2),
            "focus": (540, 600)}


def frostdoor_frame(st, sc, t, f):
    img = (st["cracked"] if t >= st["t_th"] else st["base"]).copy()
    p = min(1, t / sc.dur)
    s = 0.85 + 0.25 * p                                          # backing away toward us
    G = m_move(320 - 320 * s - 40 * p, 1250 - 1250 * s + 120 * p) @ _M(a=s, e=s)
    st["maya"].paste(img, t, G=G)
    return img


def car_scene():
    img, d = canvas()
    d.grad((0, 0, W, 900), (10, 12, 30), (40, 30, 60))
    d.rect((0, 900, W, H), (40, 40, 52))
    for x in range(-200, W, 300):
        d.line([(x + 200, 980), (x, H)], (90, 90, 104), 8)
    d.rect((60, 560, 1020, 640), (90, 90, 100))
    for px in (120, 960):
        d.rect((px - 14, 640, px + 14, 1000), (90, 90, 100))
    # Rick's old boxy sedan
    d.rect((140, 1180, 960, 1440), (110, 84, 60), r=40)
    d.poly([(280, 1180), (380, 1020), (740, 1020), (860, 1180)], (100, 76, 54))
    d.poly([(310, 1180), (400, 1050), (550, 1050), (550, 1180)], (60, 70, 86))
    d.poly([(570, 1180), (570, 1050), (720, 1050), (820, 1180)], (60, 70, 86))
    d.poly([(310, 1180), (400, 1050), (550, 1050), (550, 1180)], (230, 240, 248, 110))   # frost on the glass
    d.poly([(570, 1180), (570, 1050), (720, 1050), (820, 1180)], (230, 240, 248, 110))
    rngf = random.Random(8)
    for _ in range(18):
        x, y = rngf.uniform(330, 800), rngf.uniform(1070, 1170)
        if 550 < x < 570:
            continue
        a = rngf.uniform(0, math.pi)
        d.line([(x, y), (x + math.cos(a) * 26, y + math.sin(a) * 20)], (250, 252, 255, 200), 3)
    for wx in (300, 800):
        d.circ(wx, 1440, 82, (20, 20, 24))
        d.circ(wx, 1440, 36, (120, 120, 130))
    d.rect((150, 1270, 210, 1300), (240, 220, 160), r=6)
    d.rect((900, 1270, 952, 1300), (200, 40, 40), r=6)
    d.rect((470, 1380, 630, 1420), (230, 230, 210), r=4)
    img = down(img)
    return img


def lotcam_setup(sc):
    return {"a": cctv(car_scene()), "noise": cctv_noise(), "clock": sc.cfg["clock"], "focus": (550, 1200)}


def lotcam_frame(st, sc, t, f):
    st["post"] = lambda img, t, f: cctv_overlay(img, st, t, f, "CAM 5  PARKING LOT")
    return st["a"].copy()


def lock_screen():
    w, h = 780, 1250
    im = grad_img(w, h, (40, 30, 70), (10, 12, 30)).convert("RGBA")
    d = ImageDraw.Draw(im)
    d.text((w / 2, 210), "Saturday, December 5", font=font("semi", 36), fill=(220, 220, 236), anchor="mm")
    d.text((w / 2, 330), "3:20", font=heavy(170), fill=WHITE, anchor="mm")
    return im


def banner(name, text):
    im = Image.new("RGBA", (720, 170), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, 719, 169), 40, fill=(62, 62, 74, 245))
    d.ellipse((26, 40, 116, 130), fill=(100, 110, 130))
    d.text((71, 86), "?", font=heavy(54), fill=WHITE, anchor="mm")
    d.text((140, 62), name, font=bold(38), fill=WHITE, anchor="lm")
    d.text((680, 62), "now", font=font("semi", 28), fill=(170, 170, 184), anchor="rm")
    d.text((140, 116), text, font=font("semi", 38), fill=(220, 220, 230), anchor="lm")
    return im


def lockscreen_setup(sc):
    back = darken(blur(store_scene(), 24), 0.45)
    ph = phone_frame_img(lock_screen(), 0.95)
    hand = layer(lambda d: [d.rect((80, y, 160, y + 90), M_SKIN, r=40) for y in (1020, 1130, 1240)]
                 + [d.rect((920, 1100, 1000, 1200), M_SKIN, r=40)])
    return {"base": back, "phone": ph, "hand": hand, "banner": banner("Unknown Number", "that's not rick."),
            "t_b": sc.cue(sc.visual.get("at"), 1.0), "focus": (540, 700), "seed": 30 + sc.idx}


def lockscreen_frame(st, sc, t, f):
    img = st["base"].copy()
    ox, oy = held(t, st["seed"], 1.6 if t < st["t_b"] else 2.6)
    ph = st["phone"]
    img.paste(ph, (int(540 - ph.width / 2) + ox, 170 + oy), ph)
    k = t - st["t_b"]
    if k > 0:
        e = 1 - (1 - min(1, k / 0.35)) ** 3
        b = st["banner"]
        img.paste(b, (int(540 - b.width / 2) + ox, int(700 + 120 * e - 120) + oy), b)
    img.paste(st["hand"], (ox, oy), st["hand"])
    return img


def draw_rick_front(d, cx, cy, s=1.0, mouth=0.0, closed=False):
    S = s

    def P(x, y):
        return (cx + x * S, cy + y * S)

    def R(x0, y0, x1, y1):
        return (cx + x0 * S, cy + y0 * S, cx + x1 * S, cy + y1 * S)
    d.part("body")
    d.rect(R(-180, 120, 180, 600), (84, 62, 44), r=80 * S)                       # jacket, frosted
    d.poly([P(-60, 110), P(0, 170), P(60, 110), P(40, 260), P(-40, 260)], (60, 44, 30))
    d.rect(R(-44, 70, 44, 140), RICK_PALE_D)
    d.part("head")
    for sx in (-1, 1):
        d.circ(*P(sx * 104, 6), 26 * S, RICK_PALE_D)
    d.circ(*P(0, 0), 106 * S, RICK_PALE)
    d.ell(R(-90, -96, 90, -40), (226, 236, 240))                                 # pressed forehead
    d.ell(R(-34, 0, 34, 54), (226, 236, 240))                                    # flattened nose
    for ex in (-42, 42):
        if closed:                                                               # blink
            d.arc(R(ex - 24, -34, ex + 24, 2), 20, 160, INK, 5 * S)
            d.line([P(ex - 26, -50), P(ex + 22, -58 if ex < 0 else -50)], (140, 130, 130), 7 * S)
            continue
        d.ell(R(ex - 24, -34, ex + 24, 6), (245, 248, 250))
        d.circ(*P(ex, -14), 8 * S, INK)
        d.arc(R(ex - 26, 2, ex + 26, 26), 20, 160, RICK_PALE_D, 4 * S)
        d.line([P(ex - 26, -50), P(ex + 22, -58 if ex < 0 else -50)], (140, 130, 130), 7 * S)
    d.ell(R(-70, 50, 70, 86), (150, 138, 130))                                   # mustache (graying)
    mo = 6 + 40 * mouth
    d.ell(R(-26, 84, 26, 84 + mo), (40, 20, 26))
    if s < 3:
        for x, y in ((-60, -80), (50, -70), (-80, 30), (70, 40)):
            d.circ(*P(x, y), 4 * S, (240, 250, 255, 140))                        # frost specks


def glass_parts(face_s, cx, cy, hand=True, seed=40):
    """Background, Rick (rigged: breathing, blinking, trembling), his hand on the glass, glare."""
    img, d = canvas()
    d.grad((0, 0, W, H), (20, 34, 46), (6, 12, 20))
    bg = down(img)
    rig = Rig(lambda d, closed=False, mouth=0.0: draw_rick_front(d, cx, cy, face_s, mouth, closed),
              neck=(cx, cy + 90 * face_s), base=(cx, cy + 600 * face_s), s=min(face_s, 2.5), seed=seed,
              scared=True, order=("body", "head"), breath=0.012 if face_s < 3 else 0.005, tilt=0.8)
    hl = None
    if hand:
        def hf(d):
            ox, oy = 120, 130
            d.ell((690 + ox, 960 + oy, 900 + ox, 1190 + oy), (214, 226, 230))
            for k, (fx, fy, fh) in enumerate(((690, 830, 170), (742, 790, 200), (796, 800, 190), (848, 836, 160))):
                d.rect((fx + ox, fy + oy, fx + ox + 46, fy + oy + fh), (214, 226, 230), r=23)
            d.rect((610 + ox, 1020 + oy, 720 + ox, 1066 + oy), (214, 226, 230), r=23)
            for fx, fy in ((694 + ox, 834 + oy), (746 + ox, 794 + oy), (800 + ox, 804 + oy), (852 + ox, 840 + oy)):
                d.ell((fx + 6, fy + 6, fx + 40, fy + 40), (240, 246, 248))
        hl = layer(hf)
    gl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gl)
    for x in (100, 520):
        gd.polygon([(x, H), (x + 90, H), (x + 420, 0), (x + 330, 0)], fill=(255, 255, 255, 18))
    return {"bg": bg, "rig": rig, "hand": hl, "glare": gl, "seed": seed}


def glass_image(gp, t, mouth=0.0):
    img = gp["bg"].copy()
    gp["rig"].paste(img, t, mouth=mouth)
    if gp["hand"] is not None:
        jx, jy = tremble(t, gp["seed"] + 5, 2.2)                  # his hand shakes against the glass
        img.paste(gp["hand"], (int(round(jx)), int(round(jy))), gp["hand"])
    img.paste(gp["glare"], (0, 0), gp["glare"])
    return img


def frost_sheet(seed=1):
    rng = np.random.default_rng(seed)
    n = Image.fromarray((rng.random((H // 8, W // 8)) * 255).astype(np.uint8)).resize((W, H), Image.BICUBIC)
    n = n.filter(ImageFilter.GaussianBlur(3))
    base = Image.new("RGB", (W, H), (214, 232, 240))
    tex = Image.merge("RGB", [n.point(lambda v: 170 + v // 4)] * 3)
    return Image.blend(base, tex, 0.45)


def window_frame_layer():
    def fn(d):
        d.rect((0, 0, W, H), (150, 156, 160))
        d.rect((90, 300, 990, 1420), (0, 0, 0, 0))
    im = layer(fn)
    d = ImageDraw.Draw(im)
    d.rectangle((110, 320, 970, 1400), fill=(0, 0, 0, 0))
    d.rectangle((90, 300, 990, 1420), outline=(70, 74, 78), width=20)
    return im


def glass_setup(sc):
    clear = glass_parts(2.5, 540, 820)
    frost = frost_sheet(3)
    frame = window_frame_layer()
    frost_edges(frame, (110, 320, 970, 1400), 12, 2.0)
    return {"clear": clear, "frost": frost, "frame": frame, "t_c": sc.cue(sc.visual.get("clear"), 1.5),
            "focus": (560, 860)}


def glass_frame(st, sc, t, f):
    k = t - st["t_c"]
    r = 0 if k < 0 else 430 * (1 - (1 - min(1, k / 1.3)) ** 2)
    m = Image.new("L", (W, H), 255)
    if r > 0:
        ImageDraw.Draw(m).ellipse((640 - r, 940 - r * 1.1, 640 + r, 940 + r * 1.1), fill=0)
        m = m.filter(ImageFilter.GaussianBlur(28))
    img = Image.composite(st["frost"], glass_image(st["clear"], t), m)
    img.paste(st["frame"], (0, 0), st["frame"])
    return img


def mouthing_setup(sc):
    gp = glass_parts(4.4, 540, 640, hand=False, seed=41)
    vig = Image.new("L", (W, H), 0)
    ImageDraw.Draw(vig).ellipse((-120, 80, W + 120, 1700), fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(90))
    frost = frost_sheet(5)
    help_t = sc.cue("help", 2.0)
    return {"gp": gp, "vig": vig, "frost": frost, "help": help_t, "focus": (540, 700)}


def mouthing_frame(st, sc, t, f):
    # mouths "help me" over and over, slow and wide
    k = (t - 0.2) % 1.6
    m = 0 if k > 1.2 else (2 if 0.15 < k < 0.45 or 0.75 < k < 1.0 else 1)
    return Image.composite(glass_image(st["gp"], t, mouth=(0.0, 0.5, 1.0)[m]), st["frost"], st["vig"])


# ---------------------------------------------------------------- recap flash (previous part's cliffhanger)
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


# =====================================================================
#  PART 4 SCENE KINDS
# =====================================================================
OFF_WALL, OFF_FLOOR = (192, 188, 160), (118, 112, 100)
OFF_WIN = (600, 400, 980, 790)
SKY_NIGHT = ((4, 6, 16), (14, 16, 34))
SKY_PURPLE = ((40, 30, 90), (150, 80, 140))
SKY_DAWN = ((120, 170, 230), (255, 170, 110))


def office_back(sky=SKY_NIGHT, stars=True, door=True):
    """The cramped back office: door on the left, window + desk + old computer on the right, mop bucket."""
    img, d = canvas()
    d.rect((0, 0, W, H), OFF_WALL)
    d.rect((0, 0, W, 200), (128, 132, 120))
    d.rect((300, 120, 780, 148), FLUORO, r=8)
    d.rect((0, 1450, W, H), OFF_FLOOR)
    for x in range(-240, W + 260, 130):
        d.line([(x, 1450), (540 + (x - 540) * 1.7, H)], (104, 98, 88), 3)
    for y in (1530, 1650, 1800):
        d.line([(0, y), (W, y)], (104, 98, 88), 3)
    d.rect((0, 1436, W, 1452), (150, 140, 120))
    x0, y0, x1, y1 = OFF_WIN
    d.rect((x0 - 18, y0 - 18, x1 + 18, y1 + 18), (96, 98, 102))
    d.grad((x0, y0, x1, y1), sky[0], sky[1])
    if stars:
        rng = random.Random(14)
        for _ in range(24):
            d.circ(rng.uniform(x0 + 10, x1 - 10), rng.uniform(y0 + 10, y1 - 60), rng.uniform(1.2, 2.6), (220, 220, 250, 190))
    d.rect(((x0 + x1) / 2 - 7, y0, (x0 + x1) / 2 + 7, y1), (96, 98, 102))
    d.rect((x0, (y0 + y1) / 2 - 7, x1, (y0 + y1) / 2 + 7), (96, 98, 102))
    d.rect((x0 - 34, y1 + 16, x1 + 34, y1 + 38), (170, 166, 150))
    d.rect((380, 430, 540, 640), (236, 232, 214))                                  # poster
    d.text((460, 476), "SAFETY", ("heavy", 26), RED)
    d.text((460, 510), "FIRST", ("heavy", 26), RED)
    for k in range(4):
        d.rect((404, 550 + k * 20, 516 - (k % 2) * 30, 558 + k * 20), (170, 166, 150))
    if door:
        d.rect((40, 560, 330, 1452), (104, 96, 84))
        d.rect((58, 578, 312, 1452), (150, 140, 120))
        d.rect((84, 620, 286, 980), (140, 130, 110), r=6)
        d.rect((84, 1020, 286, 1400), (140, 130, 110), r=6)
        d.circ(280, 1050, 18, (200, 176, 96))
        d.circ(280, 965, 15, (190, 170, 100))
        d.rect((274, 952, 286, 978), (150, 132, 70), r=3)
        d.rect((58, 1442, 312, 1452), (230, 240, 224))
    d.rect((560, 1070, W, 1104), (128, 90, 60))                                  # desk
    d.rect((580, 1104, W, 1452), (104, 72, 48))
    d.rect((610, 1140, 860, 1270), (92, 62, 40), r=6)
    d.rect((700, 1196, 770, 1210), (170, 150, 110), r=4)
    d.rect((660, 846, 940, 1072), (214, 208, 190), r=18)                           # old computer
    d.rect((686, 872, 914, 1036), (16, 28, 22), r=10)
    for i in range(2):
        for j in range(2):
            d.rect((696 + i * 110, 882 + j * 78, 796 + i * 110, 952 + j * 78), (60, 96, 76))
    d.rect((744, 1050, 856, 1072), (190, 184, 166))
    d.rect((650, 1078, 910, 1098), (60, 60, 66), r=6)
    d.line([(470, 1352), (568, 880)], (150, 110, 70), 12)                         # mop + bucket
    d.rect((380, 1330, 540, 1452), (250, 200, 40), r=14)
    d.rect((380, 1330, 540, 1362), (220, 170, 30), r=10)
    img = down(img)
    glow(img, 540, 134, 320, (230, 255, 240), 0.5)
    return fluoro_grade(img)


def office_chair(d, x, y):
    """Office chair, x = left edge, y = top of the backrest."""
    c, cd = (52, 54, 62), (36, 38, 44)
    d.rect((x + 20, y, x + 250, y + 300), c, r=40)
    d.rect((x + 40, y + 20, x + 230, y + 280), (64, 66, 76), r=30)
    d.rect((x - 10, y + 300, x + 280, y + 360), cd, r=20)
    d.rect((x + 120, y + 360, x + 150, y + 470), (90, 90, 96))
    for dx in (-100, -30, 40, 110):
        d.line([(x + 135, y + 470), (x + 135 + dx * 1.3, y + 520)], (90, 90, 96), 12)
        d.circ(x + 135 + dx * 1.3, y + 530, 14, (24, 24, 28))


def door_close(lock=0.0, chair=False, feet=0):
    """The office door from the inside, close. lock 0..1 turns the thumb latch. feet: shadow under the door."""
    img, d = canvas()
    d.rect((0, 0, W, H), OFF_WALL)
    d.rect((0, 0, W, 120), (128, 132, 120))
    d.rect((0, 1640, W, H), OFF_FLOOR)
    d.rect((0, 1626, W, 1642), (150, 140, 120))
    d.rect((210, 260, 870, 1642), (104, 96, 84))
    d.rect((240, 290, 840, 1630), (150, 140, 120))
    d.rect((290, 350, 790, 900), (140, 130, 110), r=10)
    d.rect((290, 960, 790, 1560), (140, 130, 110), r=10)
    d.circ(770, 1070, 34, (200, 176, 96))
    d.circ(770, 1070, 20, (226, 204, 130))
    d.circ(770, 930, 40, (190, 170, 100))
    d.rect((240, 1618, 840, 1632), (236, 246, 230))                                # light under the door
    if feet:
        dx = 50 if feet == 2 else 0
        for fx in (420 + dx, 600 + dx):
            d.ell((fx - 70, 1616, fx + 70, 1634), (30, 30, 34))
    if chair:
        office_chair(d, 120, 1180)
    img = down(img)
    lat = Image.new("RGBA", (120, 120), (0, 0, 0, 0))
    ImageDraw.Draw(lat).rounded_rectangle((48, 8, 72, 112), 10, fill=(130, 112, 60))
    lat = lat.rotate(-90 * lock, resample=Image.BICUBIC)
    img.paste(lat, (710, 870), lat)
    glow(img, 540, 1625, 280, (230, 250, 230), 0.25)
    return fluoro_grade(img)


def hall_pic(freezer_open=False, office_door=False):
    """The back hallway (same as Part 2/3), optionally with the freezer door open and the office door on the left."""
    img, d = canvas()
    d.rect((0, 0, W, H), (186, 208, 196))
    d.poly([(0, 0), (W, 0), (700, 600), (380, 600)], (150, 168, 160))
    d.poly([(0, 0), (380, 600), (380, 1180), (0, H)], (176, 200, 188))
    d.poly([(W, 0), (700, 600), (700, 1180), (W, H)], (164, 188, 176))
    d.poly([(0, H), (380, 1180), (700, 1180), (W, H)], (150, 160, 154))
    for k in range(1, 9):
        y = 1180 + (H - 1180) * (k / 9) ** 1.8
        x0 = 380 - 380 * (y - 1180) / (H - 1180)
        x1 = 700 + 380 * (y - 1180) / (H - 1180)
        d.line([(x0, y), (x1, y)], (136, 146, 140), 3)
    d.rect((480, 140, 600, 168), FLUORO, r=8)
    d.rect((500, 470, 580, 486), FLUORO, r=6)
    d.rect((900, 900, 1040, 1300), (120, 140, 132))
    d.rect((920, 790, 1030, 905), (140, 120, 90))
    d.rect((392, 640, 688, 1180), (150, 156, 160))
    if freezer_open:
        d.grad((404, 652, 676, 1180), (30, 44, 60), (70, 96, 116))
        for y in (760, 900, 1040):
            d.rect((410, y, 670, y + 8), (120, 140, 156))
        d.poly([(676, 652), (700, 620), (700, 1200), (676, 1180)], (198, 204, 208))
    else:
        d.rect((404, 652, 676, 1180), (198, 204, 208))
        d.rect((470, 700, 610, 820), (60, 64, 68), r=8)
        d.rect((478, 708, 602, 812), (220, 232, 228), r=6)
        d.rect((630, 880, 652, 1010), (110, 114, 120), r=8)
    if office_door:
        d.poly([(110, 520), (280, 640), (280, 1330), (110, 1640)], (126, 116, 100))
        d.poly([(124, 548), (268, 652), (268, 1322), (124, 1612)], (150, 140, 120))
        d.poly([(150, 700), (250, 760), (250, 820), (150, 770)], (250, 250, 240))
        d.circ(250, 1010, 12, (200, 176, 96))
    img = down(img)
    glow(img, 540, 154, 260, (230, 255, 240), 0.5)
    glow(img, 540, 478, 160, (230, 255, 240), 0.4)
    if freezer_open:
        glow(img, 540, 1000, 260, (170, 220, 255), 0.45)
    return fluoro_grade(img)


def fog_sprite(seed, w=900, h=360):
    rng = random.Random(seed)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for _ in range(26):
        x, y, r = rng.uniform(80, w - 80), rng.uniform(h * 0.35, h * 0.8), rng.uniform(40, 110)
        d.ellipse((x - r * 1.6, y - r * 0.6, x + r * 1.6, y + r * 0.6), fill=(235, 245, 250, rng.randint(60, 120)))
    return im.filter(ImageFilter.GaussianBlur(26))


# ---------------------------------------------------------------- 2: running into the office, lock
def officerun_setup(sc):
    v = sc.visual
    hall = hall_pic(office_door=True)
    maya = Rig(lambda d, closed=False: draw_maya_back(d, 540, 1250, 1.6), neck=(540, 1250 + 128),
               base=(540, 1250 + 1120), s=1.6, seed=51, scared=True, order=("body", "head", "arms"), blink=False)
    doors = [door_close(k / 3) for k in range(4)]
    return {"hall": hall, "maya": maya, "doors": doors, "t_cut": sc.cue(v.get("cut"), 1.5) - 0.05,
            "t_lock": sc.cue(v.get("lock"), 2.4), "focus": (540, 1000)}


def officerun_frame(st, sc, t, f):
    if t < st["t_cut"]:
        img = st["hall"].copy()
        p = min(1, t / st["t_cut"])
        e = p * (2 - p)
        k = 1.0 - 0.55 * e
        x, y = 560 - 330 * e, 1250 - 330 * e - abs(math.sin(t * 9)) * 22 * k
        st["maya"].paste(img, t, G=m_move(x - 540 * k, y - 1250 * k) @ _M(a=k, e=k))
        return img
    q = min(1, max(0, (t - st["t_lock"]) / 0.25))
    img = st["doors"][int(round(q * 3))].copy()
    return img


# ---------------------------------------------------------------- 3: the office, chair against the door
def office_setup(sc):
    back = office_back()
    maya = Rig(lambda d, closed=False: draw_maya(d, 470, 900, 1.1, eyes="closed" if closed else "wide",
                                                 look=(-1, 0.3), mouth="o", legs=True),
               neck=(470, 900 + 88), base=(470, 900 + 990), s=1.1, seed=52, scared=True, grade=True, breath=0.018)
    chair = layer(lambda d: office_chair(d, 0, 1000))
    return {"back": back, "maya": maya, "chair": grade_rgba(chair), "focus": (420, 1000)}


def office_frame(st, sc, t, f):
    img = st["back"].copy()
    p = min(1, t / 1.1)
    e = 1 - (1 - p) ** 3
    push = 160 * (1 - e)
    st["maya"].paste(img, t, G=m_move(push * 0.8, 0))
    img.paste(st["chair"], (int(120 + push), 0), st["chair"])
    return img


# ---------------------------------------------------------------- 4: freezer camera, door open, fog
def fogcam_setup(sc):
    return {"closed": cctv(hall_pic()), "open": cctv(hall_pic(freezer_open=True)),
            "fog": [fog_sprite(s) for s in (1, 2, 3)], "noise": cctv_noise(), "clock": sc.cfg["clock"],
            "t_o": sc.cue(sc.visual.get("open"), 2.0), "focus": (540, 1000)}


def fogcam_frame(st, sc, t, f):
    st["post"] = lambda img, t, f: cctv_overlay(img, st, t, f, "CAM 4  FREEZER")
    k = t - st["t_o"]
    if k < 0:
        img = st["closed"].copy()
        if k > -0.12:
            img = ImageChops.offset(img, random.Random(f).randint(-40, 40), 0)
        return img
    img = st["open"].copy()
    for i, fs in enumerate(st["fog"]):                           # fog rolling out along the floor
        g = min(1, (k + 0.6 * i) / 3.5)
        sw = fs.resize((int(fs.width * (0.4 + 0.9 * g)), int(fs.height * (0.4 + 0.9 * g))), Image.BILINEAR)
        sw = with_alpha(sw, min(1, k / 0.6) * 0.85)
        img.paste(sw, (int(540 - sw.width / 2 + 40 * math.sin(t * 0.7 + i)), int(1060 + 260 * g - sw.height / 2)), sw)
    return img


# ---------------------------------------------------------------- 5, 7: the office door from inside
def officedoor_setup(sc):
    v = sc.visual
    a = door_close(1.0, chair=True, feet=1 if v.get("feet") else 0)
    b = door_close(1.0, chair=True, feet=2) if v.get("shift") else a
    return {"a": a, "b": b, "focus": (540, 1200), "shift": v.get("shift")}


def officedoor_frame(st, sc, t, f):
    if st["shift"]:
        return (st["b"] if int(t * 1.3) % 2 else st["a"]).copy()
    return st["a"].copy()


# ---------------------------------------------------------------- 6: backed into the corner
def corner_setup(sc):
    back = darken(office_back(), 0.78)
    maya = Rig(lambda d, closed=False: draw_maya(d, 600, 820, 1.3, eyes="closed" if closed else "wide",
                                                 look=(-1, 0), mouth="flat", arms="mouth", legs=True),
               neck=(600, 820 + 104), base=(600, 820 + 1170), s=1.3, seed=53, scared=True, grade=True, breath=0.018)
    return {"back": back, "maya": maya, "focus": (600, 820)}


def corner_frame(st, sc, t, f):
    img = st["back"].copy()
    p = min(1, t / sc.dur)
    k = 1 - 0.08 * p
    st["maya"].paste(img, t, G=m_move(60 * p + 600 * (1 - k), 1990 * (1 - k)) @ _M(a=k, e=k))
    return img


# ---------------------------------------------------------------- 8: hallway camera, it's wearing her face
def copycam_setup(sc):
    pic = hall_pic(office_door=True)
    cx, cy, s = 360, 1010, 0.6
    copy_ = Rig(lambda d, closed=False: draw_maya(d, cx, cy, s, eyes="tiny", mouth="grin", legs=True),
                neck=(cx, cy + 50), base=(cx, cy + 540), s=s, seed=54, blink=False, tilt=4.0, breath=0.008)
    return {"pic": pic, "copy": copy_, "noise": cctv_noise(), "clock": sc.cfg["clock"],
            "t_f": sc.cue(sc.visual.get("face"), 2.0), "face": (cx, cy), "focus": (420, 1100)}


def copycam_frame(st, sc, t, f):
    st["post"] = lambda img, t, f: cctv_overlay(img, st, t, f, "CAM 2  HALLWAY")
    img = st["pic"].copy()
    st["copy"].paste(img, t)
    img = cctv(img)
    k = t - st["t_f"]
    if k > 0:                                                    # digital zoom onto the face
        e = 1 - (1 - min(1, k / 0.25)) ** 3
        z = 1 + 1.6 * e
        fx, fy = st["face"]
        cw, ch = W / z, H / z
        cx = min(max(W / 2 + (fx - W / 2) * e, cw / 2), W - cw / 2)
        cy = min(max(H / 2 + (fy + 40 - H / 2) * e, ch / 2), H - ch / 2)
        img = img.resize((W, H), Image.BILINEAR, box=(cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2))
    return img


# ---------------------------------------------------------------- 9: he's in the room
def inroom_setup(sc):
    back = office_back()
    blue = back.copy()
    glow(blue, 300, 950, 560, (110, 170, 255), 0.55)
    man = Rig(lambda d, closed=False: draw_man(d, 300, 520, 1250), neck=(300, 520 + 200), base=(300, 520 + 1250),
              s=1.2, seed=55, order=("body", "arms", "head"), blink=False, tilt=0.8)
    mb = Rig(lambda d, closed=False: draw_maya_back(d, 790, 1180, 1.25), neck=(790, 1180 + 100),
             base=(790, 1180 + 870), s=1.25, seed=56, order=("body", "head", "arms"), blink=False)
    mf = Rig(lambda d, closed=False: draw_maya(d, 790, 1060, 1.25, eyes="closed" if closed else "wide",
                                               look=(-1, 0), mouth="o", legs=True),
             neck=(790, 1060 + 100), base=(790, 1060 + 1125), s=1.25, seed=57, scared=True, grade=True)
    return {"back": back, "blue": blue, "man": man, "mb": mb, "mf": mf, "t_turn": sc.cue(sc.visual.get("turn"), 1.0) + 0.2,
            "drips": Drips([(110, 1640), (300, 1660), (480, 1640)], 1760, 4, 1.4), "focus": (520, 1000)}


def inroom_frame(st, sc, t, f):
    g = min(1, t / 0.8)
    img = Image.blend(st["back"], st["blue"], g)
    puddle(img, 300, 1770, 300, 44)
    st["man"].paste(img, t)
    st["drips"].draw(img, t)
    if t < st["t_turn"]:
        st["mb"].paste(img, t)
    else:
        st["mf"].paste(img, t)
    return img


# ---------------------------------------------------------------- 10: his hood, close (breathing, faint eyes)
def hood2_setup(sc):
    back = darken(blur(office_back(), 26), 0.5)
    glow(back, 540, 800, 600, (110, 170, 255), 0.35)

    def coat(d):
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

    def eyes(d):
        for ex in (468, 612):
            d.glow(ex, 800, 40, (200, 220, 210), 0.28)
            d.circ(ex, 800, 11, (215, 228, 222))
    c = layer(coat)
    e = layer(eyes)
    cb, eb = c.getbbox(), e.getbbox()
    rng = random.Random(58)
    blinks, x = [], rng.uniform(1.0, 2.0)
    while x < sc.dur:
        blinks.append(x)
        x += rng.uniform(2.0, 4.0)
    return {"back": back, "coat": (c.crop(cb).convert("RGBa"), cb[:2]), "eyes": e, "eb": eb, "blinks": blinks,
            "focus": (540, 800), "drips": Drips([(130, 1180), (300, 1330), (780, 1330), (950, 1180)], 1900, 8, 1.3)}


def hood2_frame(st, sc, t, f):
    img = st["back"].copy()
    b = 0.012 * math.sin(2 * math.pi * t / 3.8)
    tl = 0.9 * math.sin(2 * math.pi * t / 5.2)
    M = m_rot(tl, 540, 1500) @ m_scale(1 + 0.4 * b, 1 + b, 540, H)
    spr, off = st["coat"]
    paste_affine(img, spr, off, M)
    a = min(1, max(0, (t - 0.25) / 1.3)) * (1.0 if int(t * 13) % 17 else 0.6)
    if any(b0 <= t < b0 + 0.13 for b0 in st["blinks"]):
        a = 0
    if a > 0:
        e = with_alpha(st["eyes"].crop(st["eb"]), a).convert("RGBa")
        paste_affine(img, e, st["eb"][:2], M)
    st["drips"].draw(img, t)
    return img


# ---------------------------------------------------------------- 11: flashback (sepia, grain)
def flashback_setup(sc):
    back = interior_back()
    thing = layer(lambda d: draw_thing(d, 130, 690, 0.9))
    back.paste(thing, (0, 0), thing)
    young = Rig(lambda d, closed=False: draw_young(d, 640, TOP_Y - 320, 1.0, closed=closed),
                neck=(640, TOP_Y - 320 + 84), base=(640, TOP_Y - 320 + 560), seed=59, scared=True, tilt=1.2)
    rng = np.random.default_rng(6)
    grain = [Image.fromarray((rng.random((H // 2, W // 2)) * 255).astype(np.uint8)).resize((W, H)) for _ in range(4)]
    vig = Image.new("L", (W, H), 0)
    ImageDraw.Draw(vig).ellipse((-200, 80, W + 200, H - 80), fill=255)
    return {"back": back, "front": counter_front(), "young": young, "grain": grain,
            "vig": vig.filter(ImageFilter.GaussianBlur(120)), "focus": (420, 950)}


def sepia(img, bright=1.0):
    g = img.convert("L")
    return Image.merge("RGB", [g.point(lambda v: min(255, int((v * 0.95 + 26) * bright))),
                               g.point(lambda v: min(255, int((v * 0.80 + 14) * bright))),
                               g.point(lambda v: min(255, int((v * 0.58 + 4) * bright)))])


def flashback_frame(st, sc, t, f):
    img = st["back"].copy()
    st["young"].paste(img, t)
    img.paste(st["front"], (0, 0), st["front"])
    rng = random.Random(f * 13 + 1)
    img = sepia(img, 0.96 + 0.06 * rng.random())
    nz = st["grain"][f % 4]
    img = Image.blend(img, Image.merge("RGB", [nz, nz, nz]), 0.13)
    d = ImageDraw.Draw(img)
    for _ in range(rng.randint(0, 2)):                           # film scratches
        x = rng.uniform(40, W - 40)
        d.line((x, 0, x + rng.uniform(-8, 8), H), fill=(236, 220, 190), width=2)
    img = Image.composite(img, Image.new("RGB", (W, H), (30, 20, 10)), st["vig"])
    return img


# ---------------------------------------------------------------- 12: he points at the window
def point_setup(sc):
    back = office_back()
    glow(back, 790, 595, 300, (110, 170, 255), 0.25)
    man = Rig(lambda d, closed=False: draw_man(d, 330, 470, 1300, eyes=0.5, arms="point"), neck=(330, 470 + 208),
              base=(330, 470 + 1300), s=1.3, seed=60, order=("body", "arms", "head"), blink=False, tilt=0.8)
    return {"back": back, "man": man, "focus": (560, 800),
            "drips": Drips([(120, 1660), (330, 1690), (560, 1660)], 1790, 5, 1.3)}


def point_frame(st, sc, t, f):
    img = st["back"].copy()
    puddle(img, 330, 1800, 320, 46)
    st["man"].paste(img, t)
    st["drips"].draw(img, t)
    return img


# ---------------------------------------------------------------- 13: sunrise time-lapse, he turns to rain
def window_close(sky, sun=None):
    img, d = canvas()
    d.rect((0, 0, W, H), OFF_WALL)
    d.rect((80, 300, 1000, 1360), (96, 98, 102))
    d.grad((110, 330, 970, 1330), sky[0], sky[1])
    if sun is not None:
        d.glow(540, 1330 - sun, 260, (255, 210, 140), 0.6)
        d.circ(540, 1330 - sun, 110, (255, 226, 150))
    if sky == SKY_NIGHT:
        rng = random.Random(15)
        for _ in range(40):
            d.circ(rng.uniform(130, 950), rng.uniform(350, 1100), rng.uniform(1.5, 3.2), (220, 220, 250, 190))
    d.rect((80, 300, 1000, 330), (96, 98, 102))
    d.rect((80, 1330, 1000, 1360), (96, 98, 102))
    d.rect((526, 330, 554, 1330), (96, 98, 102))
    d.rect((110, 816, 970, 844), (96, 98, 102))
    d.rect((40, 1350, 1040, 1400), (170, 166, 150))
    d.rect((0, 1400, W, H), (176, 172, 146))
    img = down(img)
    return img


def timelapse_setup(sc):
    v = sc.visual
    skies = [window_close(SKY_NIGHT), window_close(SKY_PURPLE, 0), window_close(SKY_DAWN, 330)]
    man = layer(lambda d: draw_man(d, 300, 430, 1500, eyes=0.4))
    a = np.asarray(man.split()[3])
    pts = np.argwhere(a > 140)
    rng = np.random.default_rng(3)
    pts = pts[rng.choice(len(pts), 220, replace=False)]
    t_up, t_gone = sc.cue(v.get("up"), 2.0), sc.cue(v.get("gone"), 3.0) + 0.3
    return {"skies": skies, "man": man, "pts": pts, "t_up": t_up, "f0": max(1.2, t_up + 0.2), "f1": max(t_gone, sc.dur - 0.5),
            "top": 430, "bot": 1930, "focus": (540, 900)}


def timelapse_frame(st, sc, t, f):
    p = min(1, t / (st["t_up"] + 0.5))
    sk = st["skies"]
    img = Image.blend(sk[0], sk[1], p * 2) if p < 0.5 else Image.blend(sk[1], sk[2], (p - 0.5) * 2)
    img = Image.blend(img, Image.new("RGB", (W, H), (255, 190, 120)), 0.12 * p)    # warm light fills the room
    q = min(1, max(0, (t - st["f0"]) / (st["f1"] - st["f0"])))
    sweep = st["top"] - 80 + (st["bot"] - st["top"] + 160) * q                    # dissolves top to bottom
    if q < 1:
        man = st["man"]
        if q > 0:
            m = np.asarray(man.split()[3]).astype(np.float32)
            yy = np.arange(H, dtype=np.float32)[:, None]
            m = m * np.clip((yy - sweep) / 80, 0, 1)
            man = man.copy()
            man.putalpha(Image.fromarray(m.astype(np.uint8)))
        img.paste(man, (0, 0), man)
    d = ImageDraw.Draw(img, "RGBA")
    for i, (py, px) in enumerate(st["pts"]):                     # ...into raindrops
        ts = st["f0"] + (py - st["top"] + 80) / (st["bot"] - st["top"] + 160) * (st["f1"] - st["f0"])
        k = t - ts
        if 0 <= k < 1.1:
            y = py + 1100 * k * k + 60 * k
            a = int(220 * (1 - k / 1.1))
            d.line((px, y - 14, px, y + 6), fill=(200, 226, 255, a), width=4)
    return img


# ---------------------------------------------------------------- 14: the freezer, Rick inside
def freezeropen_setup(sc):
    img, d = canvas()
    d.rect((0, 0, W, H), (176, 186, 184))
    d.rect((0, 1560, W, H), (110, 118, 118))
    d.rect((200, 300, 880, 1570), (150, 156, 160), r=8)
    d.grad((230, 330, 850, 1570), (40, 60, 82), (20, 30, 46))
    for y in (560, 820):
        d.rect((230, y, 850, y + 14), (120, 140, 156))
        rng = random.Random(y)
        x = 250
        while x < 820:
            w_ = rng.randint(60, 120)
            d.rect((x, y - rng.randint(60, 110), x + w_, y), (150, 170, 186), r=6)
            x += w_ + rng.randint(10, 30)
    rng = random.Random(9)
    for _ in range(90):
        d.circ(rng.uniform(232, 848), rng.uniform(332, 1560), rng.uniform(2, 6), (235, 245, 255, rng.randint(80, 200)))
    img = down(img)
    glow(img, 540, 1000, 380, (150, 210, 255), 0.4)
    rick = Rig(lambda d, closed=False: draw_rick_blanket(d, 540, 1040, 1.3, closed=closed),
               neck=(540, 1040 + 110), base=(540, 1040 + 700), s=1.3, seed=61, scared=True, order=("body", "head"),
               tilt=1.0)
    maya = Rig(lambda d, closed=False: draw_maya_back(d, 150, 1500, 1.45), neck=(150, 1500 + 116),
               base=(150, 1500 + 1000), s=1.45, seed=62, order=("body", "head", "arms"), blink=False)
    return {"base": fluoro_grade(img), "rick": rick, "maya": maya, "fog": [fog_sprite(s, 1100, 420) for s in (4, 5)],
            "focus": (540, 1000)}


def freezeropen_frame(st, sc, t, f):
    img = st["base"].copy()
    st["rick"].paste(img, t)
    p = min(1, max(0, (t - 0.2) / 0.7))
    e = 1 - (1 - p) ** 2
    cl = [(200, 300), (880, 300), (880, 1570), (200, 1570)]        # door swings open to the right
    op = [(880, 300), (1060, 230), (1060, 1650), (880, 1570)]
    pts = [(a[0] + (b[0] - a[0]) * e, a[1] + (b[1] - a[1]) * e) for a, b in zip(cl, op)]
    d = ImageDraw.Draw(img)
    d.polygon(pts, fill=(196, 202, 206), outline=(150, 156, 160), width=8)
    for i, fs in enumerate(st["fog"]):
        sw = with_alpha(fs, min(1, t / 1.0) * 0.8)
        img.paste(sw, (int(-20 + 60 * math.sin(t * 0.5 + i * 2) + i * 40), 1380 + i * 90), sw)
    st["maya"].paste(img, t)
    return img


# ---------------------------------------------------------------- 15: morning, ambulance
def ambulance(d, x, y):
    """x, y = top-left of the box body."""
    d.rect((x, y, x + 400, y + 300), (240, 240, 236), r=16)
    d.rect((x + 400, y + 90, x + 560, y + 300), (240, 240, 236), r=16)
    d.rect((x + 420, y + 110, x + 540, y + 190), (90, 110, 130), r=10)
    d.rect((x, y + 190, x + 560, y + 222), (210, 40, 46))
    d.rect((x + 170, y + 60, x + 230, y + 160), (40, 90, 200), r=6)
    d.rect((x + 150, y + 80, x + 250, y + 140), (40, 90, 200), r=6)
    d.rect((x + 40, y - 34, x + 200, y), (220, 40, 50), r=8)
    d.rect((x + 200, y - 34, x + 360, y), (50, 90, 230), r=8)
    for wx in (x + 110, x + 450):
        d.circ(wx, y + 300, 58, (24, 24, 28))
        d.circ(wx, y + 300, 26, (150, 150, 160))


def morning_setup(sc):
    base = exterior_parts([0, 0, 0, 0], sign_on=False, morning=True)
    amb = layer(lambda d: ambulance(d, 20, 1390))
    base.paste(amb, (0, 0), amb)
    rick = Rig(lambda d, closed=False: draw_rick_stand(d, 590, 1300, 0.6, closed=closed),
               neck=(590, 1300 + 60), base=(590, 1300 + 500), s=0.6, seed=63, order=("body", "arms", "head"))
    maya = Rig(lambda d, closed=False: draw_maya_sit(d, 950, 1470, 0.56), neck=(950, 1470 + 60),
               base=(950, 1470 + 330), s=0.56, seed=64, scared=True, blink=False, breath=0.02)
    return {"base": base, "rick": rick, "maya": maya, "focus": (640, 1400)}


def morning_frame(st, sc, t, f):
    img = st["base"].copy()
    on = int(t * 4) % 2
    glow(img, 140 if on else 300, 1370, 160, (255, 50, 60) if on else (60, 110, 255), 0.55)
    st["rick"].paste(img, t)
    st["maya"].paste(img, t)
    return img


# ---------------------------------------------------------------- 16: the new kid + rule 4
NOTE_RULES = ["1. DON'T SELL ANYTHING AFTER 3 AM.", "2. IGNORE THE CUSTOMER IN THE YELLOW RAINCOAT.",
              "3. NEVER GO INTO THE WALK-IN FREEZER."]
RULE4 = "4. IF THE MANAGER TEXTS YOU... IT'S NOT THE MANAGER."


def wrap(text, f, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and f.getlength(cur + " " + w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    return lines + [cur]


def big_note():
    NW = 920
    note = Image.new("RGBA", (NW + 60, NW + 140), (0, 0, 0, 0))
    nd = ImageDraw.Draw(note)
    nd.rectangle((44, 50, NW + 44, NW + 130), fill=(0, 0, 0, 90))
    note = blur(note, 14)
    nd = ImageDraw.Draw(note)
    nd.rectangle((30, 30, NW + 30, NW + 110), fill=(255, 222, 74))
    nd.rectangle((30, 30, NW + 30, 130), fill=(246, 208, 58))
    nd.polygon([(NW + 30, NW + 40), (NW + 30, NW + 110), (NW - 40, NW + 110)], fill=(232, 192, 50))
    nd.rectangle((NW / 2 - 110, 10, NW / 2 + 170, 74), fill=(255, 255, 255, 120))
    f = hand_font(50)
    y = 170
    for r in NOTE_RULES:
        for ln in wrap(r, f, NW - 110):
            nd.text((85, y), ln, font=f, fill=INK, anchor="lm")
            y += 66
        y += 22
    f2 = hand_font(58)
    lines = wrap(RULE4, f2, NW - 110) + ["- MAYA"]
    red = Image.new("RGBA", note.size, (0, 0, 0, 0))
    rd = ImageDraw.Draw(red)
    spans = []
    y += 20
    for i, ln in enumerate(lines):
        x0 = 85 if i < len(lines) - 1 else NW - 30 - f2.getlength(ln)
        rd.text((x0, y), ln, font=f2, fill=(214, 22, 40), anchor="lm")
        spans.append((x0, x0 + f2.getlength(ln), y - 40, y + 40))
        y += 76
    return note, red.rotate(-1.2, resample=Image.BICUBIC, center=(85, y)), spans


def newkid_setup(sc):
    v = sc.visual
    back = interior_back()
    kid = Rig(lambda d, closed=False: draw_teen(d, 620, TOP_Y - 320, 1.0, closed=closed),
              neck=(620, TOP_Y - 320 + 84), base=(620, TOP_Y - 320 + 560), seed=65, scared=True, grade=True)
    front = counter_front()
    sn = note_sprite(["RULES"], 150, 150, 40).rotate(-8, resample=Image.BICUBIC, expand=True)
    front.paste(sn, (330, TOP_Y - 120), sn)
    note, red, spans = big_note()
    bg = darken(blur(store_scene(), 22), 0.45)
    t_n = sc.cue(v.get("note_at"), 3.0) - 0.25
    return {"back": fluoro_grade(back), "front": grade_rgba(front), "kid": kid, "note": note, "red": red,
            "spans": spans, "bg": bg, "t_n": t_n, "t0": t_n + 0.4, "t1": sc.dur - 0.5, "focus": (480, 900)}


def newkid_frame(st, sc, t, f):
    if t < st["t_n"]:
        img = st["back"].copy()
        st["kid"].paste(img, t)
        img.paste(st["front"], (0, 0), st["front"])
        return img
    img = st["bg"].copy()
    note = st["note"].copy()
    tot = sum(s[1] - s[0] for s in st["spans"])
    ink = min(1, max(0, (t - st["t0"]) / (st["t1"] - st["t0"]))) * tot
    mask = Image.new("L", note.size, 0)
    md = ImageDraw.Draw(mask)
    for x0, x1, y0, y1 in st["spans"]:                           # rule 4 writes itself, in red
        if ink <= 0:
            break
        md.rectangle((0, y0 - 20, x0 + min(x1 - x0, ink) + (40 if ink >= x1 - x0 else 0), y1 + 20), fill=255)
        ink -= x1 - x0
    note.paste(st["red"], (0, 0), Image.composite(st["red"], Image.new("RGBA", note.size, (0, 0, 0, 0)), mask))
    pop = min(1, (t - st["t_n"]) / 0.25)
    s = 0.9 + 0.1 * (1 - (1 - pop) ** 3)
    rot = note.rotate(-2.5, resample=Image.BICUBIC, expand=True)
    rot = rot.resize((int(rot.width * s * 0.98), int(rot.height * s * 0.98)), Image.BICUBIC)
    img.paste(rot, (int(540 - rot.width / 2), int(860 - rot.height / 2)), rot)
    return img


# ---------------------------------------------------------------- 17: he waves from the parking lot
def wave_setup(sc):
    img, d = canvas()
    d.grad((0, 0, W, 1120), (6, 8, 22), (26, 24, 46))
    rng = random.Random(17)
    for _ in range(50):
        d.circ(rng.uniform(0, W), rng.uniform(0, 700), rng.uniform(1, 2.4), (220, 220, 255, rng.randint(60, 180)))
    for x0, x1, top in ((0, 300, 900), (260, 600, 960), (760, W, 880)):
        d.ell((x0, top, x1, top + 280), (16, 16, 34))
    d.grad((0, 1080, W, 1600), (34, 32, 46), (24, 22, 34))
    for x in range(40, W, 240):
        d.rect((x, 1300, x + 130, 1312), (90, 84, 60), r=4)
    d.rect((744, 640, 760, 1240), (60, 60, 70))
    d.rect((690, 630, 790, 652), (60, 60, 70), r=6)
    d.rect((700, 650, 780, 662), (250, 240, 200), r=4)
    img = down(img)
    cone = Image.new("L", (W, H), 0)
    ImageDraw.Draw(cone).polygon([(700, 660), (780, 660), (900, 1250), (580, 1250)], fill=46)
    img = Image.composite(Image.new("RGB", (W, H), (250, 240, 200)), img, cone.filter(ImageFilter.GaussianBlur(26)))
    glow(img, 740, 656, 90, (255, 240, 200), 0.6)
    glow(img, 740, 1230, 170, (250, 240, 200), 0.25)
    frame = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fd = ImageDraw.Draw(frame)
    fd.rectangle((0, 0, 50, H), fill=(40, 44, 50))
    fd.rectangle((W - 50, 0, W, H), fill=(40, 44, 50))
    fd.rectangle((0, 1440, W, 1480), fill=(40, 44, 50))
    fd.rectangle((0, 1600, W, H), fill=(70, 78, 76))
    fd.rectangle((0, 1600, W, 1630), fill=(200, 204, 198))
    for x in (100, 520):
        fd.polygon([(x, 1440), (x + 90, 1440), (x + 420, 0), (x + 330, 0)], fill=(255, 255, 255, 14))
    waves = [layer(lambda d, a=a: draw_man(d, 600, 1000, 290, eyes=0.6, arms="wave", wave=a)) for a in
             [math.sin(k / 8 * 2 * math.pi) for k in range(8)]]
    return {"base": img, "frame": frame, "waves": waves, "t_g": sc.cue(sc.visual.get("gone"), 2.0), "focus": (620, 1100)}


def wave_frame(st, sc, t, f):
    img = st["base"].copy()
    k = t - st["t_g"]
    if k < 0 or (k < 0.12 and f % 2 == 0):
        ph = int(max(0, t - 0.6) * 10) % 8 if 0.6 < t < 2.2 else 0       # waves once
        m = st["waves"][ph]
        img.paste(m, (0, 0), m)
    img.paste(st["frame"], (0, 0), st["frame"])
    return img


# ---------------------------------------------------------------- new characters
def draw_thing(d, cx, cy, s=1.0):
    """The thing at the door in the flashback: a dark shape, smiling far too wide."""
    S = s

    def P(x, y):
        return (cx + x * S, cy + y * S)

    def R(x0, y0, x1, y1):
        return (cx + x0 * S, cy + y0 * S, cx + x1 * S, cy + y1 * S)
    sh = (14, 12, 18)
    d.rect(R(-100, -220, 100, 500), (20, 18, 26))
    d.circ(*P(0, -40), 86 * S, sh)
    d.rect(R(-90, 40, 90, 500), sh, r=60 * S)
    for ex in (-30, 30):
        d.circ(*P(ex, -60), 10 * S, (240, 236, 220))
    d.ell(R(-70, -20, 70, 30), (240, 236, 220))
    d.rect(R(-72, -20, 72, 4), sh)
    for k in range(-60, 70, 15):
        d.line([P(k, 4), P(k, 26)], (120, 110, 100), 2 * S)


def draw_young(d, cx, cy, s=1.0, closed=False):
    """The raincoat man years ago: Gas & Go polo under an open yellow raincoat, hood down."""
    S = s

    def P(x, y):
        return (cx + x * S, cy + y * S)

    def R(x0, y0, x1, y1):
        return (cx + x0 * S, cy + y0 * S, cx + x1 * S, cy + y1 * S)
    skin, skin_d, hair = (214, 168, 132), (180, 136, 104), (70, 46, 30)
    d.part("body")
    d.ell(R(-120, 50, 120, 150), COAT_D)                                        # hood, down
    d.rect(R(-34, 60, 34, 126), skin_d)
    d.rect(R(-160, 100, 160, 560), COAT, r=84 * S)
    d.rect(R(-80, 100, 80, 560), POLO, r=30 * S)
    d.poly([P(-60, 96), P(0, 140), P(-12, 168), P(-80, 128)], POLO_D)
    d.poly([P(60, 96), P(0, 140), P(12, 168), P(80, 128)], POLO_D)
    d.rect(R(14, 172, 74, 200), YELLOW, r=6 * S)
    d.part("arms")
    for sx in (-1, 1):
        d.line([P(sx * 132, 160), P(sx * 160, 330)], COAT, 54 * S)
        d.circ(*P(sx * 160, 336), 28 * S, skin)
    d.part("head")
    for sx in (-1, 1):
        d.circ(*P(sx * 92, 14), 20 * S, skin_d)
    d.circ(*P(0, 0), 96 * S, skin)
    d.ell(R(-98, -100, 98, -20), hair)
    d.rect(R(-98, -60, -70, 10), hair)
    d.rect(R(70, -60, 98, 10), hair)
    for ex in (-36, 36):
        if closed:
            d.arc(R(ex - 18, -4, ex + 18, 22), 20, 160, INK, 5 * S)
            continue
        d.ell(R(ex - 20, -14, ex + 20, 30), (248, 248, 250))
        d.circ(*P(ex - 4, 10), 9 * S, INK)
    d.line([P(-56, -34), P(-18, -40)], hair, 7 * S)
    d.line([P(18, -40), P(56, -34)], hair, 7 * S)
    d.ell(R(-9, 38, 9, 54), skin_d)
    d.ell(R(-12, 66, 12, 88), (80, 30, 36))


def draw_teen(d, cx, cy, s=1.0, closed=False):
    """The new night-shift kid: blue hair, Gas & Go polo, nervous."""
    S = s

    def P(x, y):
        return (cx + x * S, cy + y * S)

    def R(x0, y0, x1, y1):
        return (cx + x0 * S, cy + y0 * S, cx + x1 * S, cy + y1 * S)
    skin, skin_d, hair, hair_l = (236, 196, 166), (206, 162, 132), (50, 110, 230), (110, 170, 255)
    d.part("body")
    d.rect(R(-30, 60, 30, 126), skin_d)
    d.rect(R(-146, 100, 146, 560), POLO, r=80 * S)
    d.poly([P(-60, 96), P(0, 140), P(-12, 168), P(-80, 128)], POLO_D)
    d.poly([P(60, 96), P(0, 140), P(12, 168), P(80, 128)], POLO_D)
    d.rect(R(10, 172, 100, 208), YELLOW, r=9 * S)
    d.text(P(55, 190), STORE, ("heavy", 13 * S), POLO_D)
    d.part("arms")
    for sx in (-1, 1):
        d.line([P(sx * 124, 160), P(sx * 150, 330)], skin, 46 * S)
        d.ell(R(sx * 124 - 54 if sx > 0 else -180, 110, sx * 124 + 54 if sx < 0 else 180, 240), POLO)
        d.circ(*P(sx * 150, 336), 26 * S, skin)
    d.part("head")
    for sx in (-1, 1):
        d.circ(*P(sx * 88, 14), 20 * S, skin_d)
    d.circ(*P(0, 0), 92 * S, skin)
    d.ell(R(-104, -116, 104, -20), hair)
    for x0 in range(-96, 90, 32):                                                # messy blue fringe
        d.poly([P(x0, -50), P(x0 + 30, -50), P(x0 + 22, -6 - (x0 % 3) * 6)], hair)
    d.arc(R(-60, -104, 20, -60), 200, 320, hair_l, 6 * S)
    for ex in (-34, 34):
        if closed:
            d.arc(R(ex - 18, 0, ex + 18, 24), 20, 160, INK, 5 * S)
            continue
        d.ell(R(ex - 22, -8, ex + 22, 38), (248, 248, 250))
        d.circ(*P(ex, 22), 8 * S, INK)                                           # looking down at the note
    d.line([P(-56, -26), P(-16, -34)], (40, 80, 180), 6 * S)
    d.line([P(16, -34), P(56, -26)], (40, 80, 180), 6 * S)
    d.arc(R(-18, 64, 18, 86), 200, 340, (80, 30, 36), 5 * S)
    d.ell(R(78, -40, 98, -6), (170, 220, 255))                                   # sweat drop


def draw_rick_blanket(d, cx, cy, s=1.0, closed=False):
    """Rick sitting in the freezer, wrapped in a frosty blanket, pale but alive."""
    S = s

    def P(x, y):
        return (cx + x * S, cy + y * S)

    def R(x0, y0, x1, y1):
        return (cx + x0 * S, cy + y0 * S, cx + x1 * S, cy + y1 * S)
    bl, bl_d = (186, 212, 228), (150, 180, 200)
    d.part("body")
    d.ell(R(-280, 60, 280, 720), bl)
    d.ell(R(-200, 30, 200, 260), bl)
    for x0, x1 in ((-180, -120), (-40, 10), (120, 170)):
        d.line([P(x0, 200), P(x1, 640)], bl_d, 8 * S)
    rng = random.Random(3)
    for _ in range(30):
        d.circ(*P(rng.uniform(-240, 240), rng.uniform(80, 640)), rng.uniform(3, 7) * S, (240, 250, 255, 200))
    d.part("head")
    for sx in (-1, 1):
        d.circ(*P(sx * 100, 10), 24 * S, RICK_PALE_D)
    d.circ(*P(0, 0), 102 * S, RICK_PALE)
    d.ell(R(-70, -90, 70, -50), (226, 236, 240))
    for ex in (-40, 40):
        if closed:
            d.arc(R(ex - 20, -14, ex + 20, 12), 20, 160, INK, 5 * S)
        else:
            d.ell(R(ex - 18, -20, ex + 18, 14), (245, 248, 250))
            d.circ(*P(ex, -2), 7 * S, INK)
        d.line([P(ex - 24, -36), P(ex + 20, -40)], (236, 240, 244), 8 * S)        # frosted brows
    d.ell(R(-62, 44, 62, 76), (176, 170, 168))
    d.ell(R(-14, 78, 14, 92), (90, 60, 70))
    d.ell(R(-210, 80, 210, 170), bl)                                             # blanket pulled up to his chin
    for k in range(6):
        d.circ(*P(-150 + k * 60, 120 + (k % 2) * 14), 6 * S, (240, 250, 255, 220))


def draw_rick_stand(d, cx, cy, s=1.0, closed=False):
    """Rick outside in the morning: blanket over his shoulders, weak thumbs up."""
    S = s

    def P(x, y):
        return (cx + x * S, cy + y * S)

    def R(x0, y0, x1, y1):
        return (cx + x0 * S, cy + y0 * S, cx + x1 * S, cy + y1 * S)
    bl, bl_d = (170, 140, 190), (140, 112, 160)
    skin, skin_d = (214, 196, 186), (186, 166, 156)
    d.part("body")
    d.rect(R(-80, 560, -12, 860), (60, 56, 70), r=10 * S)
    d.rect(R(12, 560, 80, 860), (60, 56, 70), r=10 * S)
    d.rect(R(-96, 840, -6, 890), (30, 28, 34), r=10 * S)
    d.rect(R(6, 840, 96, 890), (30, 28, 34), r=10 * S)
    d.rect(R(-120, 100, 130, 620), (112, 78, 50), r=70 * S)
    d.poly([P(-190, 120), P(190, 120), P(220, 640), P(-220, 640)], bl)
    d.line([P(-60, 160), P(-90, 620)], bl_d, 8 * S)
    d.line([P(80, 160), P(110, 620)], bl_d, 8 * S)
    d.rect(R(-40, 60, 40, 130), skin_d)
    d.part("arms")
    d.line([P(150, 230), P(250, 300), P(290, 170)], (112, 78, 50), 56 * S)
    d.ell(R(256, 120, 330, 196), skin)
    d.rect(R(282, 60, 310, 136), skin, r=12 * S)                                # thumbs up
    d.part("head")
    for sx in (-1, 1):
        d.circ(*P(sx * 100, 10), 24 * S, skin_d)
    d.circ(*P(0, 0), 102 * S, skin)
    d.ell(R(-70, -96, 70, -54), (236, 226, 220))
    d.ell(R(-90, -40, -60, 40), (150, 130, 120))
    d.ell(R(60, -40, 90, 40), (150, 130, 120))
    for ex in (-40, 40):
        if closed:
            d.arc(R(ex - 18, -10, ex + 18, 14), 20, 160, INK, 5 * S)
        else:
            d.ell(R(ex - 16, -14, ex + 16, 14), (245, 244, 240))
            d.circ(*P(ex, 0), 7 * S, INK)
            d.rect(R(ex - 20, -20, ex + 20, -4), skin)                           # tired, half-closed
    d.ell(R(-62, 40, 62, 72), (150, 138, 130))
    d.arc(R(-24, 66, 24, 92), 20, 160, (90, 50, 50), 5 * S)                      # weak smile


def draw_maya_sit(d, cx, cy, s=1.0):
    """Maya sitting on the curb, head in her hands."""
    S = s

    def P(x, y):
        return (cx + x * S, cy + y * S)

    def R(x0, y0, x1, y1):
        return (cx + x0 * S, cy + y0 * S, cx + x1 * S, cy + y1 * S)
    d.part("hairback")
    for x, y, r in ((0, -130, 98), (-74, -98, 62), (74, -98, 62), (-44, -186, 58), (44, -186, 58), (0, -200, 62)):
        d.circ(*P(x, y + 30), r * S, M_HAIR)
    d.part("body")
    d.rect(R(-160, 380, 160, 500), (40, 40, 52), r=40 * S)
    d.rect(R(-150, 480, -40, 640), (40, 40, 52), r=20 * S)
    d.rect(R(40, 480, 150, 640), (40, 40, 52), r=20 * S)
    d.rect(R(-170, 620, -30, 670), (30, 28, 34), r=12 * S)
    d.rect(R(30, 620, 170, 670), (30, 28, 34), r=12 * S)
    d.rect(R(-140, 110, 140, 440), POLO, r=70 * S)
    d.rect(R(10, 170, 90, 200), YELLOW, r=8 * S)
    d.part("arms")
    for sx in (-1, 1):
        d.line([P(sx * 130, 170), P(sx * 150, 360), P(sx * 60, 120)], M_SKIN, 46 * S)
    d.part("head")
    d.circ(*P(0, 30), 96 * S, M_SKIN)
    d.ell(R(-104, -82, 104, 10), M_HAIR)
    d.part("phonearm")
    for sx in (-1, 1):
        d.ell(R(sx * 50 - 44, 30, sx * 50 + 44, 130), M_SKIN)
        for k in range(3):
            d.rect(R(sx * 50 - 34 + k * 24, -6, sx * 50 - 18 + k * 24, 60), M_SKIN, r=8 * S)


# =====================================================================
#  PIPELINE
# =====================================================================
KINDS = {  # setup, frame, zoom_end
    "recap": (recap_setup, recap_frame, 1.06),
    # Part 4
    "officerun": (officerun_setup, officerun_frame, 1.04),
    "office": (office_setup, office_frame, 1.06),
    "fogcam": (fogcam_setup, fogcam_frame, 1.12),
    "officedoor": (officedoor_setup, officedoor_frame, 1.10),
    "corner": (corner_setup, corner_frame, 1.08),
    "copycam": (copycam_setup, copycam_frame, 1.04),
    "inroom": (inroom_setup, inroom_frame, 1.06),
    "hood2": (hood2_setup, hood2_frame, 1.08),
    "flashback": (flashback_setup, flashback_frame, 1.06),
    "point": (point_setup, point_frame, 1.06),
    "timelapse": (timelapse_setup, timelapse_frame, 1.05),
    "freezeropen": (freezeropen_setup, freezeropen_frame, 1.08),
    "morning": (morning_setup, morning_frame, 1.10),
    "newkid": (newkid_setup, newkid_frame, 1.05),
    "wave": (wave_setup, wave_frame, 1.10),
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
    # Part 2
    "bigtext": (bigtext_setup, bigtext_frame, 1.04),
    "standoff": (standoff_setup, standoff_frame, 1.07),
    "wallclock": (wallclock_setup, wallclock_frame, 1.10),
    "leave": (leave_setup, leave_frame, 1.06),
    "relief": (relief_setup, relief_frame, 1.07),
    "regcam": (regcam_setup, regcam_frame, 1.12),
    "freezercam": (freezercam_setup, freezercam_frame, 1.3),
    "hallway": (hallway_setup, hallway_frame, 1.12),
    "phone": (phone_setup, phone_frame, 1.05),
    "glitchrule": (glitchrule_setup, glitchrule_frame, 1.04),
    "wetkey": (wetkey_setup, wetkey_frame, 1.16),
    # Part 3
    "calling": (calling_setup, calling_frame, 1.07),
    "emptystore": (emptystore_setup, emptystore_frame, 1.10),
    "frosthall": (frosthall_setup, frosthall_frame, 1.35),
    "callscreen": (callscreen_setup, callscreen_frame, 1.05),
    "faceclose": (faceclose_setup, faceclose_frame, 1.08),
    "frostdoor": (frostdoor_setup, frostdoor_frame, 1.08),
    "lotcam": (lotcam_setup, lotcam_frame, 1.12),
    "lockscreen": (lockscreen_setup, lockscreen_frame, 1.05),
    "glass": (glass_setup, glass_frame, 1.10),
    "mouthing": (mouthing_setup, mouthing_frame, 1.10),
}
INSIDE = {"officerun", "office", "fogcam", "officedoor", "corner", "copycam", "inroom", "hood2", "flashback", "point",
          "timelapse", "freezeropen", "newkid", "wave", "calling", "emptystore", "frosthall", "callscreen", "faceclose", "frostdoor", "lotcam", "lockscreen",
          "glass", "mouthing", "standoff", "wallclock", "leave", "relief", "regcam", "freezercam", "hallway", "phone", "glitchrule",
          "wetkey", "rick", "note", "rule", "bored", "frozen", "register", "door", "key", "hood", "nametag", "monitor"}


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
                    if txt.startswith("\x02"):                # the man in the yellow raincoat: yellow
                        cap_sprites[cur] = render_markup(txt[1:], 104, 980, stroke=13, base=YELLOW)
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
                    amp = 1.0 if typ == "hit" else 0.6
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
