#!/usr/bin/env python3
"""
make_pfp_knock.py - "Knock Twice Tales" profile pictures. Pillow + numpy only,
same palette / glow / flat style as the 7C videos.

    python3 make_pfp_knock.py  ->  pfp_1.png  pfp_2.png  pfp_3.png  (+ *_preview.png)
"""
import math
import random

from PIL import Image, ImageDraw

from make_pfp import SD, SIZE, RED, YELLOW, preview, vignette
from make_pfp_channel import glow   # soft glow without square edges (also patches SD.glow)

S = 2


def _line(self, pts, fill, w):
    self.d.line([(x * self.s, y * self.s) for x, y in pts], fill=fill, width=max(1, int(w * self.s)))


def _arc(self, b, a0, a1, fill, w):
    self.d.arc([v * self.s for v in b], a0, a1, fill=fill, width=max(1, int(w * self.s)))


SD.line, SD.arc = _line, _arc            # make_pfp's SD has no line/arc helpers
GOLD_D = (196, 150, 40)
HOT_RED = (255, 110, 125)


def new(top=(12, 12, 36), bottom=(26, 18, 52)):
    img = Image.new("RGB", (SIZE * S, SIZE * S))
    d = SD(img, S)
    d.grad((0, 0, SIZE, SIZE), top, bottom)
    return img, d


def finish(img):
    return vignette(img.resize((SIZE, SIZE), Image.LANCZOS), 0.9)


def door_planks(d, rng):
    for x in range(0, SIZE, 120):
        d.rect((x, 0, x + 6, SIZE), (8, 8, 24, 160))
        for _ in range(3):
            y = rng.uniform(0, SIZE)
            d.rect((x + 30, y, x + 34, y + rng.uniform(60, 160)), (255, 255, 255, 8))


def burst(d, cx, cy, r0, r1, color, w, n=8, rot=0.0):
    for i in range(n):
        a = rot + i * 2 * math.pi / n
        d.line([(cx + r0 * math.cos(a), cy + r0 * math.sin(a)), (cx + r1 * math.cos(a), cy + r1 * math.sin(a))],
               color, w)


# ---------------------------------------------------------------- 1) the door: red light under it, two knocks
def design_door():
    img, d = new()
    d.grad((0, 860, SIZE, SIZE), (20, 16, 40), (8, 6, 18))                  # floor
    d.rect((0, 852, SIZE, 866), (34, 28, 60))
    d.glow(540, 560, 360, (60, 40, 110), 0.25)
    d.rect((350, 220, 730, 866), (44, 36, 76), r=8)                        # frame
    d.grad((376, 246, 704, 852), (40, 32, 68), (28, 22, 50))               # door
    d.rect((412, 290, 668, 520), (48, 40, 80), r=10)
    d.rect((412, 570, 668, 810), (48, 40, 80), r=10)
    d.circ(650, 560, 16, YELLOW)
    # red light under the door, two dark feet in it
    d.poly([(376, 864), (704, 864), (860, 1080), (220, 1080)], RED + (90,))
    d.glow(540, 880, 220, RED, 0.6)
    d.rect((376, 842, 704, 856), (255, 80, 100))
    d.rect((470, 842, 520, 856), (16, 4, 10))
    d.rect((560, 842, 610, 856), (16, 4, 10))
    # knock twice: two yellow impact bursts on the door
    for cx, cy in ((486, 392), (596, 452)):
        d.glow(cx, cy, 60, YELLOW, 0.4)
        burst(d, cx, cy, 20, 56, YELLOW, 11, rot=0.2)
    return finish(img)


# ---------------------------------------------------------------- 2) the knocker: a ring mid-knock, two echoes
def design_knocker():
    rng = random.Random(4)
    img, d = new((20, 16, 46), (32, 22, 60))
    door_planks(d, rng)
    cx, ring_cy, R, t = 540, 560, 165, 40
    d.glow(cx, ring_cy + 60, 260, RED, 0.55)
    for k, rad in enumerate((235, 300)):                                    # two red echoes = knock twice
        for a0, a1 in ((140, 220), (-40, 40)):
            d.arc((cx - rad, ring_cy + R - rad, cx + rad, ring_cy + R + rad), a0, a1,
                  RED + (230 - k * 70,), 12 - k * 2)
    d.circ(cx, ring_cy + R + 6, 30, (60, 44, 70))                           # strike plate
    d.circ(cx, ring_cy + R + 6, 18, GOLD_D)
    d.circ(cx, ring_cy - R - 26, 62, GOLD_D)                                # mounting boss
    d.circ(cx, ring_cy - R - 26, 48, YELLOW)
    d.circ(cx - 14, ring_cy - R - 40, 12, (255, 240, 170))
    d.rect((cx - 18, ring_cy - R - 20, cx + 18, ring_cy - R + 30), GOLD_D, r=8)
    d.arc((cx - R - t / 2, ring_cy - R - t / 2, cx + R + t / 2, ring_cy + R + t / 2), 0, 360, YELLOW, t)  # ring
    d.arc((cx - R - t / 2, ring_cy - R - t / 2, cx + R + t / 2, ring_cy + R + t / 2), 20, 160, GOLD_D, t * 0.45)
    d.arc((cx - R + 4, ring_cy - R + 4, cx + R - 4, ring_cy + R - 4), 200, 290, (255, 240, 170), 8)
    # the ring's inside shows the dark door with a red glint
    d.glow(cx, ring_cy, 80, RED, 0.25)
    return finish(img)


# ---------------------------------------------------------------- 3) the peephole: knock twice, something looks back
def design_peephole():
    rng = random.Random(9)
    img, d = new((18, 14, 42), (30, 20, 56))
    door_planks(d, rng)
    cx, cy = 540, 540
    d.glow(cx, cy, 300, RED, 0.45)
    d.circ(cx, cy, 250, GOLD_D)                                             # brass ring
    d.circ(cx, cy, 236, YELLOW)
    d.arc((cx - 236, cy - 236, cx + 236, cy + 236), 20, 160, GOLD_D, 26)
    d.circ(cx, cy, 196, (14, 4, 10))                                        # dark lens
    d.glow(cx, cy, 130, RED, 0.6)
    # a red eye looking back through the lens
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    L = SD(layer, S)
    w, h = 150, 74
    L.ell((cx - w, cy - h, cx + w, cy + h), RED)
    L.ell((cx - w * 0.6, cy - h * 0.62, cx + w * 0.6, cy + h * 0.7), (255, 70, 90))
    L.ell((cx - w * 0.28, cy - h * 0.4, cx + w * 0.28, cy + h * 0.45), HOT_RED)
    L.ell((cx - 15, cy - h * 0.95, cx + 15, cy + h * 0.95), (24, 4, 10))
    mask = Image.new("L", img.size, 0)
    md = ImageDraw.Draw(mask)
    md.ellipse([v * S for v in (cx - w, cy - h, cx + w, cy + h)], fill=255)
    md.ellipse([v * S for v in (cx - w * 1.2, cy - h * 2.6, cx + w * 1.2, cy - h * 0.5)], fill=0)   # heavy upper lid
    eye_mask = Image.new("L", img.size, 0)
    eye_mask.paste(layer.split()[3], (0, 0), mask)
    img.paste(layer, (0, 0), eye_mask)
    glow(img, cx * S, cy * S, 70 * S, (255, 90, 110), 0.3)
    d.arc((cx - 170, cy - 170, cx + 170, cy + 170), 200, 245, (255, 255, 255, 70), 12)   # glass glare
    return finish(img)


def main():
    for name, fn in (("pfp_1", design_door), ("pfp_2", design_knocker), ("pfp_3", design_peephole)):
        im = fn()
        im.save(f"{name}.png")
        preview(im, f"{name}_preview.png")
        print("saved", f"{name}.png", "+", f"{name}_preview.png")


if __name__ == "__main__":
    main()
