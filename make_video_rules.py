#!/usr/bin/env python3
"""
make_video.py - 15 s vertical "rules" horror short, drawn entirely with code.

    python3 make_video.py            # renders rules_short.mp4 + previews/scene_N.png
    python3 make_video.py --previews # only renders the 6 preview PNGs (fast)

Everything is drawn with Pillow (+ numpy for gradients / glows / fisheye),
encoded with ffmpeg. Audio is synthesized here too (sines + noise).
"""
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
import wave

# =====================================================================
#  STORY - EDIT ME
#  Caption markup:  {WORD} -> yellow   [WORD] -> red   (can span words)
# =====================================================================
CLOCK_TEXT = "3:12 AM"
APT_TEXT = "APT 6B"
COUNTDOWN_START = 59 * 60 + 59          # 59:59

SCENES = [
    {"kind": "bedroom",  "seconds": 2.5, "caption": "EVERY PHONE {BUZZED}."},
    {"kind": "closeup",  "seconds": 2.5, "caption": "SAME {MESSAGE}."},
    {"kind": "alert",    "seconds": 2.5, "caption": ""},
    {"kind": "peephole", "seconds": 2.5, "caption": "THEN SOMEONE [KNOCKED]."},
    {"kind": "building", "seconds": 2.5, "caption": "IT WASN'T JUST [ME]."},
    {"kind": "ending",   "seconds": 2.5, "caption": ""},
]

ALERT_TITLE = "EMERGENCY ALERT"
ALERT_SUB = "DO NOT IGNORE"
ALERT_BIG = "DON'T OPEN YOUR [DOOR]"
ALERT_SMALL = "Issued 3:12 AM \u00b7 All residents"
ALERT_BUTTON = "DISMISS"

YOU_LABEL = "YOU - 6B"
YOU_FLOOR, YOU_COL = 6, "B"             # highlighted room in the building
ENDING_TEXT = "[RULE #2 TOMORROW.]"

OUTPUT = "rules_short.mp4"
PREVIEW_DIR = "previews"
AUDIO = True
# =====================================================================

W, H, FPS = 1080, 1920, 30
SS = 2                                   # supersampling for drawn shapes
CAPTION_Y = 1530                         # caption block center


# ---------------------------------------------------------------- deps
def ensure_deps():
    try:
        import PIL  # noqa: F401
        import numpy  # noqa: F401
    except ImportError:
        print("Installing Pillow + numpy ...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "pillow", "numpy"])
    ff = shutil.which("ffmpeg")
    if ff:
        return ff
    print("ffmpeg not found - trying to install ...")
    if sys.platform == "darwin" and shutil.which("brew"):
        subprocess.call(["brew", "install", "ffmpeg"])
    elif shutil.which("apt-get"):
        pre = [] if os.geteuid() == 0 else ["sudo"]
        subprocess.call(pre + ["apt-get", "update", "-qq"])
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
BLUE = (64, 150, 255)
LAMP = (255, 186, 104)
BLACK = (0, 0, 0)


# ---------------------------------------------------------------- fonts
def _font(cands, size):
    for c in cands:
        try:
            return ImageFont.truetype(c, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


HEAVY = ["/usr/share/fonts/opentype/inter/Inter-Black.otf",
         "/usr/share/fonts/opentype/inter/Inter-ExtraBold.otf",
         "/System/Library/Fonts/Supplemental/Arial Black.ttf",
         "/Library/Fonts/Arial Black.ttf", "C:/Windows/Fonts/ariblk.ttf",
         "Inter-Black.otf", "DejaVuSans-Bold.ttf", "Arial Bold.ttf"]
BOLD = ["/usr/share/fonts/opentype/inter/Inter-Bold.otf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf", "DejaVuSans-Bold.ttf"]
MONO = ["/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-ExtraBold.ttf",
        "/System/Library/Fonts/Menlo.ttc", "C:/Windows/Fonts/consolab.ttf",
        "DejaVuSansMono-Bold.ttf"]


def heavy(s): return _font(HEAVY, s)
def bold(s): return _font(BOLD, s)
def mono(s): return _font(MONO, s)


# ---------------------------------------------------------------- helpers
def grad_img(w, h, top, bottom):
    t = np.linspace(0, 1, max(h, 1))[:, None, None]
    a = np.array(top, float) * (1 - t) + np.array(bottom, float) * t
    return Image.fromarray(np.ascontiguousarray(np.broadcast_to(a, (h, w, 3))).astype(np.uint8))


def glow(img, cx, cy, r, color, strength=0.6):
    """Soft additive (screen-blend) light blob, radius ~r, falloff to ~2r."""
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

    def B(self, b):
        return [v * self.s for v in b]

    def P(self, pts):
        return [(x * self.s, y * self.s) for x, y in pts]

    def rect(self, b, fill, r=0):
        if r:
            self.d.rounded_rectangle(self.B(b), radius=r * self.s, fill=fill)
        else:
            self.d.rectangle(self.B(b), fill=fill)

    def ell(self, b, fill):
        self.d.ellipse(self.B(b), fill=fill)

    def circ(self, cx, cy, r, fill):
        self.ell((cx - r, cy - r, cx + r, cy + r), fill)

    def poly(self, pts, fill):
        self.d.polygon(self.P(pts), fill=fill)

    def line(self, pts, fill, w):
        self.d.line(self.P(pts), fill=fill, width=max(1, int(w * self.s)), joint="curve")

    def arc(self, b, a0, a1, fill, w):
        self.d.arc(self.B(b), a0, a1, fill=fill, width=max(1, int(w * self.s)))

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


def canvas(color=(0, 0, 0)):
    img = Image.new("RGB", (W * SS, H * SS), color)
    return img, SD(img)


def down(img):
    return img.resize((W, H), Image.LANCZOS)


# ---------------------------------------------------------------- text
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


def render_markup(text, size, max_w, stroke=12, base=WHITE, shadow=True, line_h=1.04, font_fn=heavy):
    """Multi-line, centered, per-word colored text sprite (RGBA)."""
    words = parse_markup(text, base)
    font = font_fn(size)
    while size > 30 and max(sum(font.getlength(t) for t, _ in w) for w in words) > max_w:
        size -= 4
        font = font_fn(size)
    sp = font.getlength(" ")
    lines, cur, cw = [], [], 0
    for w in words:
        wl = sum(font.getlength(t) for t, _ in w)
        if cur and cw + sp + wl > max_w:
            lines.append((cur, cw))
            cur, cw = [w], wl
        else:
            cw = wl if not cur else cw + sp + wl
            cur.append(w)
    if cur:
        lines.append((cur, cw))
    cap = -font.getbbox("H", anchor="ls")[1]
    lh = int(size * line_h)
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
                        d.text((x, y), t, font=font, fill=BLACK, stroke_width=stroke,
                               stroke_fill=BLACK, anchor="ls")
                    else:
                        d.text((x, y), t, font=font, fill=c, anchor="ls")
                    x += font.getlength(t)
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


def tracked(d, cx, y, text, font, fill, track):
    widths = [font.getlength(c) for c in text]
    total = sum(widths) + track * (len(text) - 1)
    x = cx - total / 2
    for c, wc in zip(text, widths):
        d.text((x, y), c, font=font, fill=fill, anchor="ls")
        x += wc + track


def red_glow_sprite(sprite, radius=26, strength=1.3):
    a = sprite.split()[3].filter(ImageFilter.GaussianBlur(radius)).point(lambda v: min(255, int(v * strength)))
    g = Image.new("RGBA", sprite.size, RED + (0,))
    g.putalpha(a)
    g.alpha_composite(sprite)
    return g


POP_SCALE = [0.90, 0.95, 1.00, 1.05, 1.025, 1.00]   # 90% -> 105% -> 100% over 6 frames
POP_ALPHA = [0.35, 0.75, 1, 1, 1, 1]


def paste_pop(img, sprite, cx, cy, k):
    """Paste sprite centered at cx,cy with the pop-in animation (k = frames since appear)."""
    if k < 0:
        return
    if k < len(POP_SCALE):
        s = POP_SCALE[k]
        sp = sprite.resize((max(1, int(sprite.width * s)), max(1, int(sprite.height * s))), Image.BILINEAR)
        if POP_ALPHA[k] < 1:
            sp.putalpha(sp.split()[3].point(lambda v, a=POP_ALPHA[k]: int(v * a)))
    else:
        sp = sprite
    img.paste(sp, (int(cx - sp.width / 2), int(cy - sp.height / 2)), sp)


# =====================================================================
#  SCENES - each has setup(n) -> state and frame(state, f, n) -> RGB
# =====================================================================

# ---------------------------------------------------------------- 1 bedroom
def bedroom_setup(n):
    img, d = canvas()
    rng = random.Random(7)
    d.grad((0, 0, W, 1180), (16, 16, 46), (38, 26, 72))           # wall
    d.grad((0, 1180, W, H), (28, 20, 52), (8, 7, 20))             # floor
    d.rect((0, 1168, W, 1186), (30, 22, 58))                      # baseboard
    # moonlight patch on floor
    d.poly([(330, 1186), (790, 1186), (930, 1700), (250, 1700)], (120, 120, 210, 26))
    # window
    d.rect((260, 280, 820, 880), (54, 46, 100), r=10)
    d.grad((285, 305, 795, 855), (12, 16, 56), (70, 34, 100))
    for _ in range(30):
        x, y = rng.uniform(290, 790), rng.uniform(310, 560)
        d.circ(x, y, rng.uniform(1, 2.6), (220, 220, 255, rng.randint(90, 220)))
    d.glow(690, 400, 70, (170, 170, 240), 0.45)
    d.circ(690, 400, 42, (238, 232, 208))
    d.circ(706, 390, 34, (24, 22, 66))                            # crescent bite
    bld = [(285, 590, 380), (380, 500, 470), (470, 620, 560), (560, 450, 660), (660, 540, 745), (745, 600, 795)]
    dyn = []
    for i, (x0, top, x1) in enumerate(bld):
        d.rect((x0, top, x1, 855), (18, 16, 44) if i % 2 else (26, 22, 58))
        for wy in range(int(top) + 16, 840, 38):
            for wx in range(int(x0) + 12, int(x1) - 18, 30):
                if 520 < wx + 14 and wx < 560:          # behind vertical bar
                    continue
                if 560 < wy + 18 and wy < 600:          # behind horizontal bar
                    continue
                box = (wx, wy, wx + 14, wy + 18)
                r = rng.random()
                if r < 0.18:
                    d.rect(box, (255, 196, 110))
                else:
                    d.rect(box, (34, 30, 70))
                    if r < 0.62:                       # these light up with phone glow
                        col = (175, 200, 255) if rng.random() < 0.7 else (255, 205, 125)
                        dyn.append((box, col, rng.randint(4, 62)))
    d.rect((533, 305, 547, 855), (54, 46, 100))                   # window bars
    d.rect((285, 573, 795, 587), (54, 46, 100))
    d.rect((240, 868, 840, 900), (66, 56, 114), r=6)              # sill
    # curtains
    d.rect((180, 248, 900, 264), (28, 22, 48), r=6)
    d.poly([(196, 262), (330, 262), (300, 560), (318, 970), (186, 970)], (80, 34, 90))
    d.poly([(884, 262), (750, 262), (780, 560), (762, 970), (894, 970)], (80, 34, 90))
    d.poly([(196, 262), (240, 262), (226, 970), (186, 970)], (96, 44, 106))
    d.poly([(884, 262), (840, 262), (854, 970), (894, 970)], (96, 44, 106))
    # lamp glow on wall (before furniture)
    d.glow(1010, 1000, 260, LAMP, 0.55)
    # bed (side view)
    d.rect((118, 1320, 150, 1390), (30, 20, 40))
    d.rect((818, 1320, 850, 1390), (30, 20, 40))
    d.rect((80, 930, 152, 1360), (74, 42, 84), r=22)              # headboard
    d.rect((836, 1060, 890, 1360), (74, 42, 84), r=16)            # footboard
    d.rect((140, 1250, 860, 1336), (60, 34, 72), r=8)             # frame
    d.rect((140, 1150, 860, 1262), (118, 112, 160), r=14)         # mattress
    d.ell((158, 1060, 390, 1168), (150, 150, 196))                # pillow
    d.circ(272, 1052, 74, (44, 28, 54))                           # hair
    d.circ(298, 1074, 62, (176, 140, 168))                        # face
    d.circ(250, 1040, 52, (44, 28, 54))
    d.arc((304, 1054, 344, 1084), 10, 170, (64, 40, 66), 5)       # closed eye
    d.arc((260, 1060, 290, 1084), 10, 170, (64, 40, 66), 4)
    d.arc((300, 1100, 326, 1116), 200, 340, (110, 70, 100), 3)    # mouth
    d.rect((330, 1076, 862, 1262), (58, 46, 126), r=64)           # blanket
    d.ell((470, 1030, 780, 1190), (58, 46, 126))                  # body bulge
    d.ell((740, 1070, 862, 1180), (58, 46, 126))                  # feet
    d.rect((330, 1086, 430, 1262), (88, 74, 164), r=44)           # fold
    d.ell((500, 1046, 720, 1100), (72, 60, 146, 180))             # soft highlight
    # nightstand + lamp
    d.rect((900, 1100, 1062, 1372), (62, 42, 66), r=8)
    d.rect((890, 1088, 1072, 1110), (84, 58, 88), r=6)
    d.rect((914, 1170, 1048, 1176), (48, 32, 52))
    d.circ(981, 1220, 7, (120, 90, 110))
    d.rect((1000, 1040, 1028, 1090), (44, 32, 44))
    d.rect((982, 1080, 1046, 1092), (44, 32, 44), r=4)
    d.poly([(962, 958), (1066, 958), (1088, 1042), (940, 1042)], (255, 192, 116))
    d.poly([(962, 958), (1066, 958), (1070, 972), (958, 972)], (255, 222, 160))
    base = down(img)
    glow(base, 1014, 1060, 120, LAMP, 0.35)
    return {"base": base, "dyn": dyn}


def bedroom_frame(st, f, n):
    img = st["base"].copy()
    d = ImageDraw.Draw(img)
    for box, col, at in st["dyn"]:
        if f >= at:
            d.rectangle(box, fill=col)
    buzzing = (f // 7) % 3 != 2
    jx = (3 if f % 2 else -3) if buzzing else 0
    glow(img, 935, 1080, 120, (120, 160, 255), 0.55 + 0.35 * abs(math.sin(f * 0.4)))
    d.rounded_rectangle((903 + jx, 1072, 967 + jx, 1090), radius=5, fill=(22, 22, 34))
    d.rounded_rectangle((907 + jx, 1074, 963 + jx, 1087), radius=3, fill=(200, 218, 255))
    if buzzing:
        for k in (0, 1):
            o = 12 + k * 12
            d.arc((903 + jx - o, 1062 - k * 6, 903 + jx - o + 22, 1100 + k * 6), 120, 240, fill=(200, 215, 255), width=3)
            d.arc((967 + jx + o - 22, 1062 - k * 6, 967 + jx + o, 1100 + k * 6), -60, 60, fill=(200, 215, 255), width=3)
    return img


# ---------------------------------------------------------------- 2 close-up
def closeup_setup(n):
    img, d = canvas()
    d.grad((0, 0, W, H), (10, 10, 30), (24, 14, 44))
    d.rect((740, 220, 1120, 860), (34, 34, 82), r=10)            # window behind
    d.rect((770, 250, 1120, 830), (22, 24, 62), r=6)
    d.rect((918, 250, 930, 830), (34, 34, 82))
    d.ell((80, 1380, 1000, 2320), (46, 40, 92))                   # shoulders
    d.ell((400, 1360, 680, 1480), (36, 30, 74))                   # collar shadow
    d.rect((466, 1090, 614, 1440), (120, 128, 176), r=44)         # neck
    d.ell((284, 820, 340, 950), (110, 116, 168))                  # ears
    d.ell((740, 820, 796, 950), (110, 116, 168))
    d.grad((308, 540, 772, 1176), (72, 74, 120), (206, 220, 250), shape="ellipse")  # head, lit from below
    hair = (28, 20, 40)
    d.ell((284, 466, 796, 806), hair)
    d.poly([(290, 640), (336, 640), (326, 910), (292, 870)], hair)
    d.poly([(790, 640), (744, 640), (754, 910), (788, 870)], hair)
    fringe = [(330, 700)]
    for i, x in enumerate(range(330, 760, 43)):
        fringe.append((x + 21, 790 + (i % 2) * 22))
        fringe.append((x + 43, 730))
    fringe += [(760, 700)]
    d.poly(fringe, hair)
    d.poly([(300, 560), (250, 470), (360, 520)], hair)            # messy spikes
    d.poly([(720, 520), (800, 440), (780, 580)], hair)
    d.poly([(500, 480), (540, 400), (580, 485)], hair)
    for ex in (446, 634):                                         # eyes wide open
        d.arc((ex - 62, 760, ex + 62, 826), 200, 340, (26, 20, 38), 11)       # raised brows
        d.ell((ex - 56, 832, ex + 56, 952), (242, 246, 255))
        d.circ(ex, 902, 18, (14, 12, 22))
        d.circ(ex - 7, 894, 5, (255, 255, 255))
        d.arc((ex - 48, 922, ex + 48, 980), 25, 155, (112, 112, 166), 5)      # tired bags
    d.arc((516, 960, 566, 1010), 200, 340, (120, 126, 176), 5)    # nose
    d.ell((514, 1044, 568, 1100), (36, 20, 42))                   # mouth, open
    d.ell((526, 1074, 556, 1096), (120, 50, 80))
    base = down(img)
    glow(base, 540, 1360, 520, (110, 150, 255), 0.5)
    pimg = base.resize((W * SS, H * SS))
    p = SD(pimg)
    p.ell((318, 1350, 436, 1580), (150, 158, 204))                # hands
    p.ell((644, 1350, 762, 1580), (150, 158, 204))
    p.rect((392, 1288, 688, 1524), (20, 20, 30), r=32)            # phone back
    p.rect((404, 1282, 676, 1294), (190, 210, 255), r=4)          # rim light
    p.rect((420, 1312, 470, 1380), (36, 36, 50), r=14)            # camera bump
    p.circ(445, 1332, 10, (12, 12, 18))
    p.circ(445, 1362, 10, (12, 12, 18))
    p.ell((340, 1380, 420, 1430), (170, 178, 222))                # fingers over edge
    p.ell((660, 1380, 740, 1430), (170, 178, 222))
    base = down(pimg)
    bright = base.copy()
    glow(bright, 540, 1150, 480, (140, 175, 255), 0.35)
    return {"base": base, "bright": bright}


def closeup_frame(st, f, n):
    a = 0.55 + 0.45 * math.sin(f * 0.9) * math.sin(f * 0.37 + 1)
    return Image.blend(st["base"], st["bright"], max(0, min(1, a)))


# ---------------------------------------------------------------- 3 alert
ALERT_T = {"title": 7, "sub": 13, "big": 24}


def alert_setup(n):
    img, d = canvas()
    d.grad((0, 0, W, H), (24, 4, 12), (6, 2, 8))
    d.rect((112, 252, 968, 1872), (14, 14, 20), r=96)             # phone body
    d.rect((120, 260, 960, 1864), (30, 30, 40), r=90)
    d.grad((148, 288, 932, 1836), (30, 6, 16), (10, 3, 8), r=70)  # screen
    d.rect((440, 306, 640, 346), (6, 6, 8), r=20)                 # notch
    d.rect((186, 556, 894, 1584), RED, r=40)                      # card border
    d.rect((192, 562, 888, 1578), (48, 12, 24), r=36)
    d.rect((300, 1456, 780, 1540), (74, 30, 42), r=42)            # dismiss button
    d.rect((248, 990, 832, 994), (224, 36, 58, 120))              # divider
    shell = down(img)
    # status bar text
    sd = ImageDraw.Draw(shell)
    sd.text((200, 336), CLOCK_TEXT.split()[0], font=bold(34), fill=WHITE, anchor="ls")
    sd.rounded_rectangle((820, 312, 872, 336), radius=6, outline=WHITE, width=3)
    sd.rectangle((826, 318, 838, 330), fill=RED)
    sd.rectangle((874, 319, 879, 329), fill=WHITE)

    tri = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    t = SD(tri)
    t.poly([(540, 604), (424, 796), (656, 796)], RED)
    t.rect((529, 664, 551, 744), WHITE, r=8)
    t.circ(540, 770, 13, WHITE)
    tri = tri.resize((W, H), Image.LANCZOS)

    stages = []
    s0 = shell.copy()
    glow(s0, 540, 720, 130, RED, 0.6)
    s0.paste(tri, (0, 0), tri)
    stages.append(s0)
    s1 = s0.copy()
    title = render_markup(ALERT_TITLE, 64, 800, stroke=0, shadow=False)
    s1.paste(title, (540 - title.width // 2, 880 - title.height // 2), title)
    stages.append(s1)
    s2 = s1.copy()
    tracked(ImageDraw.Draw(s2), 540, 958, ALERT_SUB, bold(38), RED, 6)
    stages.append(s2)
    s3 = s2.copy()
    big = render_markup(ALERT_BIG, 100, 690, stroke=0, shadow=False, line_h=1.02)
    s3.paste(big, (540 - big.width // 2, 1012), big)
    d3 = ImageDraw.Draw(s3)
    d3.text((540, 1400), ALERT_SMALL, font=bold(30), fill=(190, 140, 150), anchor="ms")
    d3.text((540, 1512), ALERT_BUTTON, font=heavy(36), fill=(150, 100, 112), anchor="ms")
    stages.append(s3)
    return {"stages": stages}


def alert_frame(st, f, n):
    if f >= ALERT_T["big"]:
        img = st["stages"][3].copy()
    elif f >= ALERT_T["sub"]:
        img = st["stages"][2].copy()
    elif f >= ALERT_T["title"]:
        img = st["stages"][1].copy()
    else:
        img = st["stages"][0].copy()
    pulse = 0.5 + 0.5 * math.sin(f * 0.5)
    glow(img, 540, 1070, 420, RED, 0.10 + 0.14 * pulse)
    if f < 3:                                   # screen wakes up
        img = Image.blend(Image.new("RGB", img.size, BLACK), img, (f + 1) / 4)
    k = f - ALERT_T["big"]
    if 0 <= k < 4:                              # red flash on the big reveal
        img = Image.blend(img, Image.new("RGB", img.size, RED), [0.45, 0.3, 0.15, 0.06][k])
    return img


# ---------------------------------------------------------------- 4 peephole
PEEP_C, PEEP_R = (540, 860), 470
# light state per frame: 1 on, 0 off, 0.5 dim
PEEP_FLICKER = ([1] * 12 + [0, 0] + [1] * 4 + [0] + [1] * 15 + [0.5, 0.5] + [0] * 5 +
                [1] * 4 + [0, 1, 0, 0])
KNOCK_FRAMES = [22, 32, 42]                # local frames of the 3 knocks (audio + shake)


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
    d.circ(526, 552, 4, c((200, 170, 90), (30, 26, 20)))
    # side doors (perspective trapezoids)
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
            # number plate
            mx = (xa + xb) / 2
            yy = top(mx) + 0.4 * (bot(mx) - top(mx))
            mx = mx if side == 0 else 1000 - mx
            d.rect((mx - 8, yy - 6, mx + 8, yy + 6), c((200, 170, 90), (30, 26, 20)))
    d.ell((440, 150, 560, 192), c((255, 250, 214), (40, 40, 40)))   # ceiling light
    if light > 0:
        d.glow(500, 190, 300, (255, 238, 190), 0.55 * light)
        d.glow(500, 820, 260, (255, 230, 180), 0.18 * light)
    d.rect((468, 428, 532, 456), RED, r=4)                          # EXIT sign
    d.glow(500, 442, 70, RED, 0.7)
    return img


def fisheye(src, D):
    N = D * 2
    yy, xx = np.mgrid[0:N, 0:N].astype(np.float32)
    u = (xx + 0.5) / N * 2 - 1
    v = (yy + 0.5) / N * 2 - 1
    r = np.sqrt(u * u + v * v)
    k = 0.55
    sc = k + (1 - k) * r * r
    S = src.width
    sx = ((u * sc + 1) / 2 * S).clip(0, S - 1).astype(np.int32)
    sy = ((v * sc + 1) / 2 * S).clip(0, S - 1).astype(np.int32)
    out = np.asarray(src)[sy, sx].astype(np.float32)
    rim = 1 - 0.8 * np.clip((r - 0.7) / 0.3, 0, 1) ** 1.5
    out *= rim[..., None]
    out[r > 1] = 0
    return Image.fromarray(out.astype(np.uint8)).resize((D, D), Image.LANCZOS)


def peephole_setup(n):
    img, d = canvas((10, 8, 12))
    cx, cy = PEEP_C
    for i in range(14):                                         # dark door wood grain
        y = 120 + i * 130
        d.rect((0, y, W, y + 6), (16, 11, 14))
    d.circ(cx, cy, PEEP_R + 40, (54, 46, 58))                   # brass ring
    d.circ(cx, cy, PEEP_R + 22, (30, 26, 34))
    frame = down(img)
    D = PEEP_R * 2
    mask = Image.new("L", (D * 2, D * 2), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, D * 2 - 1, D * 2 - 1), fill=255)
    mask = mask.resize((D, D), Image.LANCZOS)
    hl = Image.new("RGBA", (D, D), (0, 0, 0, 0))
    ImageDraw.Draw(hl).arc((40, 40, D - 40, D - 40), 200, 250, fill=(255, 255, 255, 50), width=14)
    states = {}
    for lv in (1, 0.5, 0):
        im = frame.copy()
        im.paste(fisheye(hallway(lv), D), (cx - PEEP_R, cy - PEEP_R), mask)
        im.paste(hl, (cx - PEEP_R, cy - PEEP_R), hl)
        states[lv] = im
    return {"states": states}


def peephole_frame(st, f, n):
    lv = PEEP_FLICKER[f] if f < len(PEEP_FLICKER) else 0
    return st["states"][lv].copy()


# ---------------------------------------------------------------- 5 building
COLS = ["A", "B", "C", "D"]
FLOORS = 6


def room_boxes():
    x0, x1, y0, y1, g = 150, 930, 380, 1340, 14
    rw = (x1 - x0 - g * (len(COLS) - 1)) / len(COLS)
    rh = (y1 - y0 - g * (FLOORS - 1)) / FLOORS
    boxes = {}
    for r in range(FLOORS):
        floor = FLOORS - r
        for c, col in enumerate(COLS):
            bx = x0 + c * (rw + g)
            by = y0 + r * (rh + g)
            boxes[(floor, col)] = (bx, by, bx + rw, by + rh)
    return boxes


def stick(d, cx, floor_y, h, color, phone=True, wave_=False):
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


def building_setup(n):
    rng = random.Random(11)
    img, d = canvas()
    d.grad((0, 0, W, H), (12, 12, 40), (36, 20, 60))
    for _ in range(60):
        d.circ(rng.uniform(0, W), rng.uniform(0, 380), rng.uniform(1, 2.5), (220, 220, 255, rng.randint(60, 200)))
    d.rect((0, 1380, W, H), (14, 10, 26))                       # ground
    d.rect((0, 1380, W, 1392), (40, 30, 64))
    d.rect((110, 330, 970, 1384), (46, 38, 78), r=6)            # building shell
    d.rect((96, 316, 984, 344), (64, 54, 104), r=6)             # roof ledge
    d.rect((180, 270, 300, 316), (40, 34, 70))                  # roof boxes
    d.rect((760, 286, 840, 316), (40, 34, 70))
    boxes = room_boxes()
    for (floor, col), (bx, by, ex, ey) in boxes.items():
        lit = rng.random() < 0.45
        if lit:
            d.grad((bx, by, ex, ey), (120, 74, 66), (176, 112, 76))
            fig = (38, 24, 42)
        else:
            d.grad((bx, by, ex, ey), (22, 22, 54), (34, 30, 72))
            fig = (196, 202, 236)
        d.rect((bx, ey - 18, ex, ey), (30, 22, 40))             # floor strip
        rw = ex - bx
        if rng.random() < 0.5:                                  # tiny bed
            d.rect((bx + 10, ey - 46, bx + 10 + rw * 0.36, ey - 18), (70, 50, 100) if not lit else (110, 60, 70), r=4)
        else:                                                   # tiny lamp
            lx = ex - 22
            d.rect((lx - 2, ey - 50, lx + 2, ey - 18), (40, 30, 40))
            d.poly([(lx - 12, ey - 50), (lx + 12, ey - 50), (lx + 8, ey - 64), (lx - 8, ey - 64)], (255, 200, 120) if lit else (90, 80, 110))
        d.rect((ex - 46, ey - 92, ex - 22, ey - 18), (60, 40, 46) if lit else (40, 34, 66))  # door
        fx = bx + rw * rng.uniform(0.45, 0.62)
        if (floor, col) == (YOU_FLOOR, YOU_COL):
            fx = bx + rw * 0.5
        stick(d, fx, ey - 18, (ey - by) * 0.62, fig)
    # floor numbers + column letters
    lab = down(img)
    ld = ImageDraw.Draw(lab)
    for floor in range(1, FLOORS + 1):
        bx, by, ex, ey = boxes[(floor, "A")]
        ld.text((70, (by + ey) / 2), str(floor), font=heavy(40), fill=(140, 130, 190), anchor="mm")
    for col in COLS:
        bx, by, ex, ey = boxes[(1, col)]
        ld.text(((bx + ex) / 2, 1436), col, font=heavy(40), fill=(140, 130, 190), anchor="mm")
    # highlight YOU room
    bx, by, ex, ey = boxes[(YOU_FLOOR, YOU_COL)]
    glow(lab, (bx + ex) / 2, (by + ey) / 2, 150, BLUE, 0.45)
    ld = ImageDraw.Draw(lab)
    ld.rounded_rectangle((bx - 6, by - 6, ex + 6, ey + 6), radius=10, outline=BLUE, width=7)
    pf = heavy(38)
    tw = pf.getlength(YOU_LABEL)
    cx = (bx + ex) / 2
    pill = (cx - tw / 2 - 26, by - 92, cx + tw / 2 + 26, by - 30)
    ld.rounded_rectangle(pill, radius=31, fill=BLUE)
    ld.polygon([(cx - 14, by - 31), (cx + 14, by - 31), (cx, by - 12)], fill=BLUE)
    ld.text((cx, by - 61), YOU_LABEL, font=pf, fill=WHITE, anchor="mm")
    q = render_markup("[?]", 76, 200, stroke=6, shadow=False)
    others = [k for k in boxes if k != (YOU_FLOOR, YOU_COL)]
    rng.shuffle(others)
    qs = []
    for i, key in enumerate(others):
        bx, by, ex, ey = boxes[key]
        qs.append((bx + (ex - bx) * 0.32, by + (ey - by) * 0.36, 8 + i * 2))
    return {"base": lab, "q": q, "qs": qs, "focus": (W / 2, (by + ey) / 2),
            "you": boxes[(YOU_FLOOR, YOU_COL)]}


Q_POP = [0.3, 0.8, 1.25, 1.05, 1.0]


def building_frame(st, f, n):
    img = st["base"].copy()
    for x, y, at in st["qs"]:
        k = f - at
        if k < 0:
            continue
        s = Q_POP[k] if k < len(Q_POP) else 1.0 + 0.04 * math.sin((f + at) * 0.5)
        q = st["q"]
        sp = q.resize((int(q.width * s), int(q.height * s)), Image.BILINEAR)
        img.paste(sp, (int(x - sp.width / 2), int(y - sp.height / 2)), sp)
    return img


# ---------------------------------------------------------------- 6 ending
def ending_setup(n):
    txt = red_glow_sprite(render_markup(ENDING_TEXT, 150, 900, stroke=0, shadow=False, line_h=1.02))
    return {"txt": txt}


def ending_frame(st, f, n):
    img = Image.new("RGB", (W, H), (4, 2, 6))
    paste_pop(img, st["txt"], W / 2, 900, f - 4)
    return img


# =====================================================================
#  PIPELINE
# =====================================================================
KINDS = {
    "bedroom":  (bedroom_setup, bedroom_frame, (540, 1000), 1.00, 1.08),
    "closeup":  (closeup_setup, closeup_frame, (540, 900), 1.00, 1.10),
    "alert":    (alert_setup, alert_frame, (540, 1060), 1.00, 1.06),
    "peephole": (peephole_setup, peephole_frame, PEEP_C, 1.00, 1.08),
    "building": (building_setup, building_frame, None, 1.00, 1.07),
    "ending":   (ending_setup, ending_frame, (540, 900), 1.00, 1.04),
}
PREVIEW_AT = {"bedroom": 0.85, "closeup": 0.6, "alert": 0.8, "peephole": 0.4, "building": 0.85, "ending": 0.4}


def ease(t):
    return t * t * (3 - 2 * t)


def kenburns(img, prog, z0, z1, focus):
    z = z0 + (z1 - z0) * ease(prog)
    cw, ch = W / z, H / z
    fx, fy = focus
    cx = W / 2 + (fx - W / 2) * prog
    cy = H / 2 + (fy - H / 2) * prog
    cx = min(max(cx, cw / 2), W - cw / 2)
    cy = min(max(cy, ch / 2), H - ch / 2)
    return img.resize((W, H), Image.BILINEAR, box=(cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2))


def make_vignette():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    u = (xx - W / 2) / (W / 2)
    v = (yy - H / 2) / (H / 2)
    d = np.sqrt(u * u * 1.0 + v * v * 0.9)
    a = np.clip((d - 0.55) / 0.75, 0, 1) ** 1.5 * 0.9
    return Image.fromarray((a * 255).astype(np.uint8), "L")


VIGNETTE = None
BLACK_IMG = None
_HUD_CACHE = {}


def hud_static():
    if "static" not in _HUD_CACHE:
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        d.text((56, 128), CLOCK_TEXT, font=heavy(76), fill=WHITE, anchor="ls",
               stroke_width=4, stroke_fill=(0, 0, 0))
        tracked(d, 56 + bold(30).getlength(APT_TEXT) / 2 + 10, 176, APT_TEXT, bold(30), (200, 200, 225), 4)
        _HUD_CACHE["static"] = layer
    return _HUD_CACHE["static"]


def draw_hud(img, secs_left, frac, blink):
    img.paste(hud_static(), (0, 0), hud_static())
    d = ImageDraw.Draw(img)
    mm, ss = divmod(max(0, secs_left), 60)
    txt = f"{mm:02d}:{ss:02d}"
    f = mono(74)
    d.text((1028, 128), txt, font=f, fill=RED, anchor="rs", stroke_width=4, stroke_fill=(30, 0, 6))
    tw = f.getlength(txt)
    if blink:
        d.ellipse((1028 - tw - 34, 92, 1028 - tw - 14, 112), fill=RED)
    bx0, bx1, by = 1028 - 232, 1028, 152
    d.rectangle((bx0, by, bx1, by + 6), fill=(90, 16, 28))
    d.rectangle((bx0, by, bx0 + (bx1 - bx0) * frac, by + 6), fill=RED)


SHAKE = [(22, -16), (-18, 12), (9, -7)]


def shake(img, k):
    dx, dy = SHAKE[k]
    out = Image.new("RGB", (W, H), BLACK)
    out.paste(img, (dx, dy))
    return out


def build_timeline():
    tl, starts, gf = [], [], 0
    for i, sc in enumerate(SCENES):
        n = int(round(sc["seconds"] * FPS))
        starts.append(gf)
        for f in range(n):
            tl.append((i, f, n))
        gf += n
    return tl, starts


def shake_starts(starts):
    s = set()
    for i, sc in enumerate(SCENES):
        if sc["kind"] == "alert":
            s.add(starts[i] + ALERT_T["big"])
        if sc["kind"] == "peephole":
            s.update(starts[i] + k for k in KNOCK_FRAMES)
        if sc["kind"] == "ending":
            s.add(starts[i] + 7)
    return s


def render(write_frame, preview_only=False):
    global VIGNETTE, BLACK_IMG
    VIGNETTE = make_vignette()
    BLACK_IMG = Image.new("RGB", (W, H), BLACK)
    tl, starts = build_timeline()
    shakes = shake_starts(starts)
    total = len(tl)
    ending_idx = next((i for i, s in enumerate(SCENES) if s["kind"] == "ending"), None)
    frozen = None
    states, caps = {}, {}
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    preview_frames = {starts[i] + int(int(round(s["seconds"] * FPS)) * PREVIEW_AT.get(s["kind"], 0.7)): i
                      for i, s in enumerate(SCENES)}
    wanted = range(total) if not preview_only else sorted(preview_frames)
    for gf in wanted:
        i, f, n = tl[gf]
        sc = SCENES[i]
        setup, framefn, focus, z0, z1 = KINDS[sc["kind"]]
        if i not in states:
            print(f"  scene {i + 1}: {sc['kind']}", flush=True)
            states[i] = setup(n)
            if sc["caption"]:
                caps[i] = render_markup(sc["caption"], 106, 990, stroke=13)
        st = states[i]
        img = framefn(st, f, n)
        img = kenburns(img, f / max(1, n - 1), z0, z1, focus or st.get("focus", (W / 2, H / 2)))
        img = Image.composite(BLACK_IMG, img, VIGNETTE)
        if i in caps:
            paste_pop(img, caps[i], W / 2, CAPTION_Y, f - 3)
        # HUD
        if ending_idx is not None and gf >= starts[ending_idx]:
            if frozen is None:
                frozen = (COUNTDOWN_START - starts[ending_idx] // FPS, 1 - (starts[ending_idx] % FPS) / FPS)
            draw_hud(img, frozen[0], frozen[1], True)
        else:
            draw_hud(img, COUNTDOWN_START - gf // FPS, 1 - (gf % FPS) / FPS, (gf // 15) % 2 == 0)
        for s0 in shakes:
            if 0 <= gf - s0 < 3:
                img = shake(img, gf - s0)
        # fade out at the very end
        fade_n = 30
        if gf >= total - fade_n:
            img = Image.blend(img, BLACK_IMG, (gf - (total - fade_n) + 1) / fade_n)
        if gf in preview_frames:
            p = os.path.join(PREVIEW_DIR, f"scene_{preview_frames[gf] + 1}_{sc['kind']}.png")
            img.save(p)
        if write_frame:
            write_frame(img)
        if gf % 30 == 0:
            print(f"  frame {gf}/{total}", flush=True)
    return starts, total


# ---------------------------------------------------------------- audio
def synth_audio(path, starts, total):
    sr = 44100
    dur = total / FPS
    N = int(sr * dur)
    t = np.arange(N) / sr
    rng = np.random.default_rng(3)
    out = np.zeros(N)

    def lowpass(x, k):
        c = np.cumsum(np.insert(x, 0, 0))
        y = (c[k:] - c[:-k]) / k
        return np.concatenate([y, np.zeros(len(x) - len(y))])

    # ambient drone
    lfo = 0.6 + 0.4 * np.sin(2 * np.pi * 0.17 * t)
    drone = (np.sin(2 * np.pi * 49 * t) + 0.6 * np.sin(2 * np.pi * 73.5 * t + 1)
             + 0.3 * np.sin(2 * np.pi * 98.4 * t) + 0.15 * np.sin(2 * np.pi * 146.8 * t * (1 + 0.002 * np.sin(t))))
    noise = lowpass(rng.standard_normal(N), 60) * 3
    out += 0.16 * drone * lfo + 0.10 * noise
    env = np.minimum(1, t / 1.0) * np.minimum(1, (dur - t) / 1.2)
    out *= env

    def add(sig, at):
        i = int(at * sr)
        j = min(N, i + len(sig))
        if i < N:
            out[i:j] += sig[: j - i]

    def tt(d):
        return np.arange(int(d * sr)) / sr

    k = {s["kind"]: starts[i] / FPS for i, s in enumerate(SCENES)}
    if "bedroom" in k:                                   # phone vibration buzz
        for b in range(3):
            x = tt(0.32)
            sig = np.sign(np.sin(2 * np.pi * 165 * x)) * 0.5 + np.sin(2 * np.pi * 330 * x) * 0.3
            sig *= np.minimum(1, x / 0.02) * np.minimum(1, (0.32 - x) / 0.03)
            add(0.07 * sig, k["bedroom"] + 0.15 + b * 0.7)
    if "alert" in k:                                     # emergency alert beep (two-tone)
        for b in range(3):
            x = tt(0.34)
            sig = np.sin(2 * np.pi * 853 * x) + np.sin(2 * np.pi * 960 * x)
            sig *= np.minimum(1, x / 0.01) * np.minimum(1, (0.34 - x) / 0.02)
            add(0.09 * sig, k["alert"] + 0.05 + b * 0.45)
        x = tt(1.4)                                      # low boom on the big text
        boom = np.sin(2 * np.pi * (55 - 20 * x) * x) * np.exp(-x * 3)
        add(0.55 * boom, k["alert"] + ALERT_T["big"] / FPS)
    if "peephole" in k:                                  # three soft knocks
        for kf in KNOCK_FRAMES:
            x = tt(0.35)
            thump = (np.sin(2 * np.pi * 85 * x) + 0.5 * np.sin(2 * np.pi * 170 * x)) * np.exp(-x * 22)
            click = lowpass(rng.standard_normal(len(x)), 8) * np.exp(-x * 90)
            add(0.5 * thump + 0.35 * click, k["peephole"] + kf / FPS)
    if "ending" in k:
        x = tt(2.0)
        boom = np.sin(2 * np.pi * (48 - 14 * x) * x) * np.exp(-x * 1.8)
        add(0.5 * boom, k["ending"] + 7 / FPS)
    out = out / max(1e-6, np.abs(out).max()) * 0.85
    pcm = (out * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


# ---------------------------------------------------------------- main
def main():
    if "--previews" in sys.argv:
        render(None, preview_only=True)
        print(f"Previews saved in {PREVIEW_DIR}/")
        return
    tl, starts = build_timeline()
    tmp = tempfile.mkdtemp()
    wav = os.path.join(tmp, "audio.wav")
    cmd = [FFMPEG, "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-"]
    if AUDIO:
        synth_audio(wav, starts, len(tl))
        cmd += ["-i", wav, "-c:a", "aac", "-b:a", "160k"]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", "-shortest", OUTPUT]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    render(lambda im: p.stdin.write(im.tobytes()))
    p.stdin.close()
    if p.wait() != 0:
        sys.exit("ffmpeg failed")
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"Done -> {OUTPUT}  (previews in {PREVIEW_DIR}/)")


if __name__ == "__main__":
    main()
