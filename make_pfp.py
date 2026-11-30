#!/usr/bin/env python3
"""
make_pfp.py - "After Dark Tales" profile pictures, drawn with Pillow (+ numpy).
Same palette, glow and flat cartoon style as the 7C video.

    python3 make_pfp.py   ->  pfp_1.png  pfp_2.png  pfp_3.png  (+ *_preview.png circle crops)
"""
import random
import subprocess
import sys

try:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
except ImportError:
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "pillow", "numpy"])
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter

SIZE = 1080
RED = (224, 36, 58)          # #e0243a
YELLOW = (255, 210, 63)      # #ffd23f
SKY_TOP, SKY_BOT = (8, 10, 32), (44, 24, 72)
SILHOUETTE = (18, 6, 12)


# ---------------------------------------------------------------- helpers (same as the video)
def grad_img(w, h, top, bottom):
    t = np.linspace(0, 1, max(h, 1))[:, None, None]
    a = np.array(top, float) * (1 - t) + np.array(bottom, float) * t
    return Image.fromarray(np.ascontiguousarray(np.broadcast_to(a, (h, w, 3))).astype(np.uint8))


def glow(img, cx, cy, r, color, strength=0.6):
    """Soft screen-blend light blob, radius ~r (falls off to ~2r)."""
    R = int(r * 2)
    x0, y0, x1, y1 = int(cx - R), int(cy - R), int(cx + R), int(cy + R)
    X0, Y0, X1, Y1 = max(0, x0), max(0, y0), min(img.width, x1), min(img.height, y1)
    sm = max(16, (x1 - x0) // 8)
    m = Image.new("L", (sm, sm), 0)
    rs = sm / 4
    ImageDraw.Draw(m).ellipse((sm / 2 - rs, sm / 2 - rs, sm / 2 + rs, sm / 2 + rs), fill=255)
    m = m.filter(ImageFilter.GaussianBlur(rs * 0.8)).resize((x1 - x0, y1 - y0), Image.BILINEAR)
    m = m.crop((X0 - x0, Y0 - y0, X1 - x0, Y1 - y0))
    mk = np.asarray(m, np.float32)[..., None] / 255 * strength
    reg = np.asarray(img.crop((X0, Y0, X1, Y1)).convert("RGB"), np.float32) / 255
    out = 1 - (1 - reg) * (1 - mk * np.array(color, np.float32) / 255)
    img.paste(Image.fromarray((out * 255).clip(0, 255).astype(np.uint8)), (X0, Y0))


class SD:
    """Draw in 1080-unit coordinates onto a supersampled canvas."""

    def __init__(self, img, s):
        self.img, self.s = img, s
        self.d = ImageDraw.Draw(img, "RGBA")

    def B(self, b): return [v * self.s for v in b]
    def rect(self, b, fill, r=0):
        if r:
            self.d.rounded_rectangle(self.B(b), radius=r * self.s, fill=fill)
        else:
            self.d.rectangle(self.B(b), fill=fill)
    def ell(self, b, fill): self.d.ellipse(self.B(b), fill=fill)
    def circ(self, cx, cy, r, fill): self.ell((cx - r, cy - r, cx + r, cy + r), fill)
    def poly(self, pts, fill): self.d.polygon([(x * self.s, y * self.s) for x, y in pts], fill=fill)
    def glow(self, cx, cy, r, color, strength=0.6): glow(self.img, cx * self.s, cy * self.s, r * self.s, color, strength)

    def grad(self, b, top, bottom):
        x0, y0, x1, y1 = [int(round(v * self.s)) for v in b]
        self.img.paste(grad_img(x1 - x0, y1 - y0, top, bottom), (x0, y0))


def vignette(img, strength=0.85):
    n = img.width
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    d = np.sqrt(((xx - n / 2) / (n / 2)) ** 2 + ((yy - n / 2) / (n / 2)) ** 2)
    a = np.clip((d - 0.45) / 0.65, 0, 1) ** 1.4 * strength
    arr = np.asarray(img, np.float32) * (1 - a[..., None])
    return Image.fromarray(arr.astype(np.uint8))


def person(d, cx, top, bottom, w):
    """Flat dark standing silhouette seen from the waist up, cut off at the window bottom."""
    hr = w * 0.22
    sh = top + hr * 2.2
    d.circ(cx, top + hr, hr, SILHOUETTE)                                       # head
    d.rect((cx - w * 0.07, top + hr * 1.8, cx + w * 0.07, sh + 4), SILHOUETTE)  # neck
    d.rect((cx - w * 0.5, sh, cx + w * 0.5, bottom), SILHOUETTE, r=w * 0.26)  # shoulders + arms
    d.rect((cx - w * 0.5, sh + w * 0.3, cx + w * 0.5, bottom), SILHOUETTE)    # square off the bottom


# ---------------------------------------------------------------- full scene (versions 1 + 2)
WIN = (509, 535, 571, 591)          # the red window (floor 4, unit B) in 1080-unit coords


def draw_scene(s):
    rng = random.Random(5)
    img = Image.new("RGB", (SIZE * s, SIZE * s))
    d = SD(img, s)
    d.grad((0, 0, SIZE, SIZE), SKY_TOP, SKY_BOT)
    for _ in range(40):                                                         # tiny stars
        x, y = rng.uniform(170, 910), rng.uniform(140, 520)
        d.circ(x, y, rng.uniform(1.2, 2.6), (225, 225, 255, rng.randint(90, 220)))
    # crescent moon (top-right, inside the circle)
    mx, my, mr = 770, 250, 54
    d.glow(mx, my, mr * 1.4, (120, 110, 60), 0.35)
    moon = Image.new("L", (img.width, img.height), 0)
    md = ImageDraw.Draw(moon)
    md.ellipse([v * s for v in (mx - mr, my - mr, mx + mr, my + mr)], fill=255)
    md.ellipse([v * s for v in (mx - mr + 26, my - mr - 14, mx + mr + 26, my + mr - 14)], fill=0)
    img.paste(Image.new("RGB", img.size, YELLOW), (0, 0), moon)
    # background buildings
    for bx0, by, bx1, col in ((60, 600, 300, (18, 16, 40)), (780, 560, 1040, (20, 17, 44))):
        d.rect((bx0, by, bx1, SIZE), col)
        for wy in range(by + 30, 1000, 70):
            for wx in range(bx0 + 22, bx1 - 30, 52):
                d.rect((wx, wy, wx + 24, wy + 30), (28, 26, 58))
    # main building (dark brick, flat)
    x0, x1, base, fh = 330, 750, 900, 95
    top = base - 6 * fh
    d.rect((372, top - 78, 438, top - 10), (30, 20, 34), r=6)                   # water tank
    d.rect((380, top - 12, 386, top), (30, 20, 34))
    d.rect((424, top - 12, 430, top), (30, 20, 34))
    d.rect((660, top - 60, 665, top), (30, 20, 34))                             # antenna
    d.grad((x0, top, x1, base), (82, 36, 44), (52, 22, 34))
    for _ in range(70):
        bx, by = rng.uniform(x0, x1 - 26), rng.uniform(top, base - 10)
        d.rect((bx, by, bx + 24, by + 9), (110, 52, 56, 34) if rng.random() < 0.5 else (30, 10, 20, 40), r=2)
    d.rect((x0 - 12, top - 16, x1 + 12, top + 10), (50, 28, 38), r=5)          # roof ledge
    for floor in range(1, 7):
        ft = base - floor * fh
        d.rect((x0, ft + fh - 7, x1, ft + fh - 1), (96, 46, 50))
        for col, cx in zip("ABC", (420, 540, 660)):
            if floor == 1 and col == "B":
                continue
            wb = (cx - 31, ft + 15, cx + 31, ft + 71)
            d.rect((wb[0] - 6, wb[1] - 6, wb[2] + 6, wb[3] + 9), (40, 18, 28), r=4)
            if (floor, col) == (4, "B"):
                d.grad(wb, (255, 72, 92), RED)
            else:
                d.grad(wb, (20, 22, 52), (30, 26, 62))
                d.poly([(wb[0] + 10, wb[3]), (wb[0] + 34, wb[1]), (wb[0] + 44, wb[1]), (wb[0] + 20, wb[3])],
                       (255, 255, 255, 12))
            d.rect((wb[0] - 8, wb[3] + 4, wb[2] + 8, wb[3] + 11), (70, 46, 56), r=3)
    # entrance
    d.rect((510, base - 72, 570, base), (24, 14, 22), r=4)
    d.rect((496, base - 86, 584, base - 70), (70, 14, 26), r=6)
    # ground
    d.rect((0, base, SIZE, base + 34), (30, 26, 48))
    d.rect((0, base + 34, SIZE, SIZE), (12, 10, 22))
    # red window: silhouette + glow
    wx0, wy0, wx1, wy1 = WIN
    person(d, (wx0 + wx1) / 2, wy0 + 9, wy1, 34)
    d.rect((wx0 - 6, wy1 + 4, wx1 + 6, wy1 + 11), (120, 40, 56), r=3)          # sill catches the light
    d.glow((wx0 + wx1) / 2, (wy0 + wy1) / 2, 70, RED, 0.75)
    d.glow((wx0 + wx1) / 2, (wy0 + wy1) / 2, 34, (255, 90, 110), 0.35)
    return img


# ---------------------------------------------------------------- close-up window (version 3)
def draw_window(s):
    rng = random.Random(8)
    img = Image.new("RGB", (SIZE * s, SIZE * s))
    d = SD(img, s)
    d.grad((0, 0, SIZE, SIZE), (70, 30, 40), (40, 16, 30))                     # dark brick wall
    for row in range(0, SIZE, 44):
        off = 0 if (row // 44) % 2 else 60
        for x in range(-120 + off, SIZE, 120):
            if rng.random() < 0.55:
                c = (92, 42, 50, 70) if rng.random() < 0.5 else (24, 8, 18, 60)
                d.rect((x + 4, row + 4, x + 112, row + 38), c, r=5)
    pane = (300, 250, 780, 830)
    d.rect((pane[0] - 34, pane[1] - 34, pane[2] + 34, pane[3] + 34), (36, 16, 26), r=18)   # frame
    d.grad(pane, (255, 80, 98), RED)
    d.glow(540, 520, 230, (255, 120, 135), 0.35)                               # hot center behind the figure
    person(d, 540, 380, pane[3], 250)
    d.rect((pane[0], pane[1], pane[0] + 46, pane[3]), (120, 14, 30))           # curtains
    d.rect((pane[2] - 46, pane[1], pane[2], pane[3]), (120, 14, 30))
    d.rect((pane[0] - 60, pane[3] + 28, pane[2] + 60, pane[3] + 70), (120, 44, 58), r=10)  # sill
    d.glow(540, 540, 330, RED, 0.6)
    return img


# ---------------------------------------------------------------- output
def finish(big, crop=None):
    if crop:
        big = big.crop(crop)
    img = big.resize((SIZE, SIZE), Image.LANCZOS)
    return vignette(img)


def preview(img, path):
    n = img.width
    mask = Image.new("L", (n * 4, n * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, n * 4 - 1, n * 4 - 1), fill=255)
    out = img.convert("RGBA")
    out.putalpha(mask.resize((n, n), Image.LANCZOS))
    out.save(path)


def main():
    S = 4                                              # render at 4x so the zoomed version stays sharp
    scene = draw_scene(S)
    cx, cy = (WIN[0] + WIN[2]) / 2 * S, (WIN[1] + WIN[3]) / 2 * S + 30 * S
    half = SIZE * S / 2.3 / 2                          # version 2: ~2.3x closer, centered on the red window
    versions = {
        "pfp_1.png": finish(scene),
        "pfp_2.png": finish(scene, (int(cx - half), int(cy - half), int(cx + half), int(cy + half))),
        "pfp_3.png": finish(draw_window(2)),
    }
    for name, img in versions.items():
        img.save(name)
        preview(img, name.replace(".png", "_preview.png"))
        print("saved", name, "+", name.replace(".png", "_preview.png"))


if __name__ == "__main__":
    main()
