#!/usr/bin/env python3
"""
make_pfp_channel.py - channel-wide "After Dark Tales" profile pictures (no 7C story elements).
Pillow + numpy only, same palette/glow as the videos.

    python3 make_pfp_channel.py  ->  pfp_eyes.png  pfp_door.png  pfp_choice.png  (+ *_preview.png)
"""
from PIL import Image, ImageDraw

import numpy as np
from PIL import ImageFilter

import make_pfp
from make_pfp import SD, SIZE, RED, YELLOW, preview, vignette


def glow(img, cx, cy, r, color, strength=0.6):
    """Like the video's glow, but with a wider region so the falloff never shows a square edge."""
    R = int(r * 3.2)
    x0, y0, x1, y1 = int(cx - R), int(cy - R), int(cx + R), int(cy + R)
    X0, Y0, X1, Y1 = max(0, x0), max(0, y0), min(img.width, x1), min(img.height, y1)
    sm = max(32, (x1 - x0) // 8)
    m = Image.new("L", (sm, sm), 0)
    rs = sm * r / (2 * R)
    ImageDraw.Draw(m).ellipse((sm / 2 - rs, sm / 2 - rs, sm / 2 + rs, sm / 2 + rs), fill=255)
    m = m.filter(ImageFilter.GaussianBlur(rs * 0.8)).resize((x1 - x0, y1 - y0), Image.BILINEAR)
    m = m.crop((X0 - x0, Y0 - y0, X1 - x0, Y1 - y0))
    mk = np.asarray(m, np.float32)[..., None] / 255 * strength
    reg = np.asarray(img.crop((X0, Y0, X1, Y1)).convert("RGB"), np.float32) / 255
    out = 1 - (1 - reg) * (1 - mk * np.array(color, np.float32) / 255)
    img.paste(Image.fromarray((out * 255).clip(0, 255).astype(np.uint8)), (X0, Y0))


make_pfp.glow = glow                    # SD.glow uses this softer version too

S = 2                                   # supersampling
NAVY = (6, 8, 26)
HOT_RED = (255, 110, 125)
HOT_YELLOW = (255, 236, 150)


def new():
    img = Image.new("RGB", (SIZE * S, SIZE * S), NAVY)
    return img, SD(img, S)


def finish(img):
    return vignette(img.resize((SIZE, SIZE), Image.LANCZOS), 0.9)


def crescent(img, cx, cy, r, bg=None):
    """Yellow crescent: a disc minus an offset disc (works on any background)."""
    m = Image.new("L", img.size, 0)
    d = ImageDraw.Draw(m)
    d.ellipse([v * S for v in (cx - r, cy - r, cx + r, cy + r)], fill=255)
    o = r * 0.5
    d.ellipse([v * S for v in (cx - r + o, cy - r - o * 0.55, cx + r + o, cy + r - o * 0.55)], fill=0)
    glow(img, cx * S, cy * S, r * 1.3 * S, (150, 125, 40), 0.35)
    img.paste(Image.new("RGB", img.size, YELLOW), (0, 0), m)


# ---------------------------------------------------------------- 1) EYES
def eyes():
    img, d = new()
    d.grad((0, 0, SIZE, SIZE), (6, 8, 26), (12, 10, 34))
    for cx, cy, r, a in ((300, 820, 330, 0.30), (780, 860, 320, 0.28), (540, 980, 360, 0.30),
                         (160, 520, 240, 0.16), (920, 560, 240, 0.16), (540, 700, 260, 0.12)):
        d.glow(cx, cy, r, (78, 44, 130), a)                                    # purple fog
    d.glow(540, 560, 260, RED, 0.38)                                           # red light around the eyes
    for side in (-1, 1):
        cx, cy = 540 + side * 150, 560
        w, h = 116, 58
        layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
        L = SD(layer, S)
        L.ell((cx - w, cy - h, cx + w, cy + h), RED)
        L.ell((cx - w * 0.62, cy - h * 0.62, cx + w * 0.62, cy + h * 0.7), (255, 70, 90))
        L.ell((cx - w * 0.3, cy - h * 0.35, cx + w * 0.3, cy + h * 0.45), HOT_RED)
        L.ell((cx - 12, cy - h * 0.95, cx + 12, cy + h * 0.95), (24, 4, 10))     # slit pupil
        mask = Image.new("L", img.size, 0)
        M = ImageDraw.Draw(mask)
        M.ellipse([v * S for v in (cx - w, cy - h, cx + w, cy + h)], fill=255)
        # angry slant: cut the top, deeper toward the nose
        inner, outer = cx - side * w * 1.2, cx + side * w * 1.2
        M.polygon([(x * S, y * S) for x, y in ((outer, cy - h * 1.6), (inner, cy - h * 1.6),
                                                (inner, cy + h * 0.15), (outer, cy - h * 0.75))], fill=0)
        img.paste(layer, (0, 0), Image.composite(layer.split()[3], Image.new("L", img.size, 0), mask))
        glow(img, cx * S, (cy - 4) * S, 70 * S, (255, 80, 100), 0.3)
    crescent(img, 800, 250, 48)
    return finish(img)


# ---------------------------------------------------------------- 2) DOOR
def door():
    img, d = new()
    bw = (330, 160, 750, 880)                                                  # back wall (vanishing area)
    d.poly([(0, 0), (SIZE, 0), (bw[2], bw[1]), (bw[0], bw[1])], (16, 14, 38))  # ceiling
    d.poly([(0, 0), (bw[0], bw[1]), (bw[0], bw[3]), (0, SIZE + 200)], (24, 18, 50))   # left wall
    d.poly([(SIZE, 0), (bw[2], bw[1]), (bw[2], bw[3]), (SIZE, SIZE + 200)], (20, 15, 44))  # right wall
    d.poly([(0, SIZE + 200), (bw[0], bw[3]), (bw[2], bw[3]), (SIZE, SIZE + 200)], (14, 10, 30))  # floor
    d.grad(bw, (26, 22, 56), (20, 16, 44))
    # round window above the door with the moon in it
    d.circ(540, 245, 64, (34, 28, 66))
    d.circ(540, 245, 54, (10, 12, 36))
    crescent(img, 552, 245, 30)
    # door frame + slightly open door
    fx0, fy0, fx1, fy1 = 410, 340, 670, 880
    d.rect((fx0 - 22, fy0 - 22, fx1 + 22, fy1), (40, 30, 70), r=6)
    d.grad((fx0, fy0, fx1, fy1), (255, 70, 90), RED)                         # red room behind
    sx = fx1 - 62                                                              # faint shadow standing inside
    d.circ(sx, fy0 + 110, 30, (120, 14, 32))
    d.rect((sx - 54, fy0 + 150, sx + 54, fy1), (120, 14, 32), r=40)
    d.poly([(fx0, fy0), (fx1 - 70, fy0 + 8), (fx1 - 70, fy1 - 4), (fx0, fy1)], (30, 20, 46))  # door leaf
    d.poly([(fx0 + 26, fy0 + 30), (fx1 - 98, fy0 + 38), (fx1 - 98, fy0 + 240), (fx0 + 26, fy0 + 236)], (36, 26, 56))
    d.poly([(fx0 + 26, fy0 + 280), (fx1 - 98, fy0 + 284), (fx1 - 98, fy1 - 40), (fx0 + 26, fy1 - 44)], (36, 26, 56))
    d.circ(fx1 - 90, 620, 9, YELLOW)                                          # knob
    # red light spilling through the gap onto the floor, with the shadow inside it
    gx0, gx1 = fx1 - 70, fx1
    d.poly([(gx0, fy1), (gx1, fy1), (900, SIZE + 60), (560, SIZE + 60)], (224, 36, 58, 120))
    d.poly([(gx0 + 8, fy1), (gx1 - 10, fy1), (790, SIZE + 60), (640, SIZE + 60)], (255, 90, 110, 70))
    d.poly([(gx1 - 26, fy1), (gx1 - 8, fy1), (770, SIZE + 60), (700, SIZE + 60)], (20, 4, 10, 170))
    d.glow((gx0 + gx1) / 2, 620, 210, RED, 0.55)
    d.glow((gx0 + gx1) / 2, fy1 + 20, 150, RED, 0.45)
    return finish(img)


# ---------------------------------------------------------------- 3) CHOICE
def choice():
    img, d = new()
    d.grad((0, 0, SIZE, 800), (10, 10, 32), (18, 14, 42))                     # dark wall
    d.grad((0, 800, SIZE, SIZE), (22, 16, 44), (8, 6, 18))                    # floor
    doors = [((230, 300, 480, 800), RED, (255, 72, 92), HOT_RED),
             ((600, 300, 850, 800), YELLOW, (255, 222, 110), HOT_YELLOW)]
    for (x0, y0, x1, y1), col, mid, hot in doors:
        d.glow((x0 + x1) / 2, (y0 + y1) / 2, 210, col, 0.45)
    for (x0, y0, x1, y1), col, mid, hot in doors:
        cx = (x0 + x1) / 2
        d.poly([(x0, y1), (x1, y1), (cx + (x1 - x0) * 0.95 + (cx - 540) * 0.6, SIZE + 40),
                (cx - (x1 - x0) * 0.95 + (cx - 540) * 0.6, SIZE + 40)], col + (60,))   # light spill
        d.rect((x0 - 22, y0 - 22, x1 + 22, y1), (34, 26, 60), r=8)                     # frame
        d.grad((x0, y0, x1, y1), mid, col)
        d.rect((x0 + 40, y0 + 40, x1 - 40, y1 - 60), hot + (90,), r=10)               # bright core
        d.glow(cx, (y0 + y1) / 2, 110, hot, 0.3)
    # long dark shadow stretching toward the viewer between the doors
    d.poly([(526, 790), (554, 790), (640, SIZE + 40), (440, SIZE + 40)], (4, 2, 10, 235))
    d.ell((518, 770, 562, 812), (4, 2, 10, 235))
    return finish(img)


def main():
    for name, fn in (("pfp_eyes", eyes), ("pfp_door", door), ("pfp_choice", choice)):
        im = fn()
        im.save(f"{name}.png")
        preview(im, f"{name}_preview.png")
        print("saved", f"{name}.png", "+", f"{name}_preview.png")


if __name__ == "__main__":
    main()
