from __future__ import annotations
import math
import random
import subprocess
from functools import lru_cache
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter
BW, BH = (540, 960)
FW, FH = (1080, 1920)

@lru_cache(maxsize=64)
def vgrad(c1, c2, h=BH, w=BW):
    t = np.linspace(0, 1, h)[:, None, None]
    a, b = (np.array(c1, float)[None, None, :], np.array(c2, float)[None, None, :])
    arr = np.repeat(a + (b - a) * t, w, axis=1)
    return Image.fromarray(arr.astype('uint8')).convert('RGBA')

@lru_cache(maxsize=64)
def radial(r, color, power=2.0):
    n = r * 2
    yy, xx = np.mgrid[0:n, 0:n]
    d = np.sqrt((xx - r) ** 2 + (yy - r) ** 2) / r
    a = (np.clip(1 - d, 0, 1) ** power * 255).astype('uint8')
    arr = np.zeros((n, n, 4), 'uint8')
    arr[..., 0], arr[..., 1], arr[..., 2], arr[..., 3] = (color[0], color[1], color[2], a)
    return Image.fromarray(arr)

def glow(im, x, y, r, color, alpha=1.0, power=2.0):
    g = radial(int(max(2, r)), tuple(color), power)
    if alpha < 0.99:
        g = g.copy()
        g.putalpha(g.getchannel('A').point(lambda v: int(v * alpha)))
    im.alpha_composite(g, (int(x - g.width / 2), int(y - g.height / 2)))

class Beat:

    def __init__(self, beats, interval):
        self.beats, self.interval = (beats, interval)

    def pulse(self, t):
        best = 0.0
        for b in self.beats:
            if b > t:
                break
            best = max(best, math.exp(-(t - b) / 0.17))
        return best

    def idx(self, t):
        return sum((1 for b in self.beats if b <= t))

    def phase(self, t):
        return t / self.interval * 2 * math.pi

def analyze(path, start=0.0, dur=14.0) -> Beat:
    try:
        pcm = subprocess.run(['ffmpeg', '-loglevel', 'error', '-ss', str(start), '-t', str(dur), '-i', str(path), '-ac', '1', '-ar', '11025', '-f', 's16le', '-'], capture_output=True).stdout
        x = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
        hop = 11025 // 30
        n = len(x) // hop
        rms = np.sqrt((x[:n * hop].reshape(n, hop) ** 2).mean(1))
        flux = np.maximum(np.diff(rms, prepend=rms[0]), 0)
        thr = flux.mean() + 0.9 * flux.std()
        beats, last = ([], -10)
        for i, f in enumerate(flux):
            if f > thr and i - last > 8:
                beats.append(i / 30)
                last = i
        if len(beats) >= 5:
            iv = float(np.median(np.diff(beats)))
            iv = min(max(iv, 0.35), 0.9)
            return Beat(beats, iv)
    except Exception:
        pass
    return Beat([i * 0.5 for i in range(40)], 0.5)

class FX:

    def __init__(self, names, grade=(1, 1, 1), seed=1):
        self.names, self.grade = (set(names), np.array(grade, np.float32))
        yy, xx = np.mgrid[0:FH, 0:FW].astype(np.float32)
        r = np.sqrt(((xx - FW / 2) / (FW * 0.75)) ** 2 + ((yy - FH / 2) / (FH * 0.7)) ** 2)
        self.vig = (1 - np.clip(r - 0.35, 0, 1) ** 1.6 * 0.75).astype(np.float32)[:, :, None]
        self.scan = np.ones((FH, 1, 1), np.float32)
        self.scan[::4] = 0.86
        self.rng = np.random.default_rng(seed)

    def apply(self, img: Image.Image, t, pulse) -> bytes:
        if 'bloom' in self.names:
            small = img.resize((270, 480), Image.BILINEAR).point(lambda v: v if v > 170 else 0).filter(ImageFilter.GaussianBlur(7))
            small = small.resize((FW, FH), Image.BILINEAR).point(lambda v: int(v * (0.55 + 0.25 * pulse)))
            img = ImageChops.screen(img, small)
        a = np.asarray(img, dtype=np.float32)
        if 'vhs' in self.names:
            for _ in range(2):
                y0 = int((t * 350 + self.rng.integers(0, 600)) % (FH - 120))
                h = int(self.rng.integers(10, 60))
                a[y0:y0 + h] = np.roll(a[y0:y0 + h], int(self.rng.integers(-40, 40)) * (1 if pulse > 0.3 else 0), axis=1)
            if int(t * 8) % 5 == 0:
                y0 = int(self.rng.integers(0, FH - 40))
                a[y0:y0 + 6] = a[y0:y0 + 6] * 0.4 + 120
        if 'chroma' in self.names or 'vhs' in self.names:
            k = 2 + int(pulse * 5) + (4 if 'vhs' in self.names else 0)
            a[:, :, 0] = np.roll(a[:, :, 0], k, axis=1)
            a[:, :, 2] = np.roll(a[:, :, 2], -k, axis=1)
        a *= self.grade
        if 'vignette' in self.names:
            a *= self.vig
        if 'scan' in self.names or 'vhs' in self.names:
            a *= self.scan
        if 'grain' in self.names or 'vhs' in self.names:
            amp = 14 if 'vhs' in self.names else 9
            n = self.rng.normal(0, amp, (FH // 2, FW // 2, 1)).astype(np.float32)
            a += np.repeat(np.repeat(n, 2, axis=0), 2, axis=1)
        if 'flicker' in self.names:
            a *= 0.94 + 0.06 * math.sin(t * 40) * (1 if pulse < 0.5 else 0.5)
        return np.clip(a, 0, 255).astype(np.uint8).tobytes()

def _style(pal):
    return dict(name=pal.get('tname', ''), accent=pal['accent'], text=pal.get('text', (255, 255, 255)), sub=pal.get('sub', (200, 205, 215)), anim=pal.get('anim', 'slide'), plate=pal.get('plate', (255, 255, 255, 255)))

def build_highway(pal, rng, ctx):
    horizon = 500
    stars = [(rng.randrange(BW), rng.randrange(0, 380), rng.random() * 6.28, rng.choice([1, 1, 2])) for _ in range(110)]
    sk = Image.new('RGBA', (BW, BH), (0, 0, 0, 0))
    d = ImageDraw.Draw(sk)
    x = 0
    while x < BW:
        w, h = (rng.randint(18, 46), rng.randint(30, 150))
        d.rectangle((x, horizon - h, x + w, horizon), fill=pal['bldg'] + (255,))
        for wy in range(horizon - h + 6, horizon - 4, 9):
            for wx in range(x + 4, x + w - 4, 8):
                if rng.random() < 0.3:
                    d.rectangle((wx, wy, wx + 3, wy + 4), fill=(255, 215, 130, 210))
        x += w + rng.randint(0, 6)
    base = vgrad(pal['sky1'], pal['sky2'])

    def bg(t, pulse):
        im = base.copy()
        dd = ImageDraw.Draw(im, 'RGBA')
        for sx, sy, ph, s in stars:
            dd.rectangle((sx, sy, sx + s, sy + s), fill=(255, 255, 255, int(110 + 100 * math.sin(t * 3 + ph))))
        glow(im, 410, 120, 70, pal['moon'], 0.5)
        dd.ellipse((385, 95, 435, 145), fill=pal['moon'] + (255,))
        im.alpha_composite(sk)
        dd.rectangle((0, horizon, BW, BH), fill=pal['ground'] + (255,))
        dd.polygon([(BW / 2 - 12, horizon), (BW / 2 + 12, horizon), (BW + 300, BH), (-300, BH)], fill=pal['road'] + (255,))
        for k in range(16):
            z = (k / 16 + t * 0.32) % 1.0
            zz = z ** 2.3
            y = horizon + (BH - horizon) * zz
            w, l = (1 + 9 * zz, 3 + 46 * zz)
            dd.rectangle((BW / 2 - w / 2, y, BW / 2 + w / 2, y + l), fill=(245, 240, 215, int(255 * min(1, zz * 4 + 0.15))))
        for k in range(7):
            z = (k / 7 + t * 0.32) % 1.0
            zz = z ** 2.3
            y = horizon + (BH - horizon) * zz
            for side in (-1, 1):
                x = BW / 2 + side * (24 + (BW / 2 + 300 - 24) * zz * 1.05)
                hgt = 6 + 150 * zz
                dd.line((x, y, x, y - hgt), fill=(40, 40, 48, 255), width=max(1, int(1 + 3 * zz)))
                glow(im, x - side * 6 * (1 + zz * 2), y - hgt, 4 + 40 * zz, pal['lamp'], 0.8)
        z = (t * 0.16 % 1.0) ** 2.6
        y = horizon + (BH - horizon) * z
        for off in (-1, 1):
            glow(im, BW / 2 - 30 * z * 4 + off * (6 + 40 * z), y, 10 + 150 * z, (255, 245, 220), 0.9)
        glow(im, 100, 90, 120 + 20 * pulse, pal['accent'], 0.18 + 0.1 * pulse)
        return im
    return (bg, ['grain', 'vignette', 'bloom'], (1.0, 1.0, 1.06), {})

def build_season(pal, rng, ctx):
    kind = pal['kind']
    parts = [dict(x=rng.random() * BW, y=rng.random() * BH, z=rng.choice([0.5, 1.0, 1.6]), ph=rng.random() * 6.28) for _ in range(170 if kind == 'snow' else 70)]
    base = vgrad(pal['sky1'], pal['sky2'])
    hills = []
    for i, col in enumerate(pal['hills']):
        hills.append((col, 600 + i * 80, 30 + i * 10, 0.012 + i * 0.004, rng.random() * 6, 6 + i * 4))

    def bg(t, pulse):
        im = base.copy()
        dd = ImageDraw.Draw(im, 'RGBA')
        if kind == 'snow':
            for i in range(4):
                pts = [(x, 250 + 60 * math.sin(x * 0.012 + t * 0.5 + i) + i * 40) for x in range(0, BW + 20, 20)]
                dd.polygon(pts + [(BW, 560), (0, 560)], fill=pal['aurora'][i % len(pal['aurora'])] + (34,))
        for col, y0, amp, fr, ph, sp in hills:
            pts = [(x, y0 + amp * math.sin(x * fr * 3 + ph) - t * sp % 1 * 0) for x in range(0, BW + 10, 10)]
            dd.polygon(pts + [(BW, BH), (0, BH)], fill=col + (255,))
        if kind in ('snow', 'pine'):
            for i in range(9):
                x = (i * 70 + 20 - t * 12) % (BW + 80) - 40
                y = 700 + i % 3 * 30
                for j in range(4):
                    dd.polygon([(x - 26 + j * 4, y - j * 26), (x + 26 - j * 4, y - j * 26), (x, y - j * 26 - 40)], fill=(14, 44, 40, 255))
        for p in parts:
            fall = {'snow': 40, 'leaf': 55, 'petal': 35, 'sand': 15}[kind] * p['z']
            x = (p['x'] + math.sin(t * 1.3 + p['ph']) * 18 * p['z'] + t * (22 if kind == 'leaf' else 0)) % BW
            y = (p['y'] + t * fall) % BH
            r = 1.5 * p['z'] + 0.6
            if kind == 'snow':
                dd.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, int(120 + 120 * p['z'] / 1.6)))
            else:
                col = pal['particle'][int(p['ph'] * 10) % len(pal['particle'])]
                a = t * 3 + p['ph']
                dd.polygon([(x + math.cos(a + q * 2.1) * r * 3.2, y + math.sin(a + q * 2.1) * r * 2.0) for q in range(3)], fill=col + (230,))
        glow(im, 270, 130, 160 + 20 * pulse, pal['accent'], 0.15 + 0.1 * pulse)
        return im
    return (bg, ['grain', 'vignette', 'bloom'], tuple(pal.get('grade', (1, 1, 1))), {})

def build_yalda(pal, rng, ctx):
    base = vgrad((70, 4, 22), (150, 16, 40))
    tile = Image.new('RGBA', (60, 60), (0, 0, 0, 0))
    td = ImageDraw.Draw(tile)
    td.ellipse((14, 18, 46, 50), fill=(190, 20, 50, 255), outline=(255, 90, 110, 255), width=2)
    td.polygon([(24, 18), (30, 8), (36, 18)], fill=(190, 20, 50, 255))
    td.ellipse((26, 28, 34, 36), fill=(255, 150, 160, 200))
    lanterns = [(rng.randint(40, BW - 40), rng.randint(70, 220), rng.random() * 6.28) for _ in range(6)]

    def bg(t, pulse):
        im = base.copy()
        for gy in range(-60, BH + 60, 90):
            for gx in range(-60, BW + 60, 90):
                off = 45 if gy // 90 % 2 else 0
                im.alpha_composite(tile, (int(gx + off), int(gy + t * 10 % 90)))
        dd = ImageDraw.Draw(im, 'RGBA')
        for lx, ly, ph in lanterns:
            sx = lx + math.sin(t * 1.4 + ph) * 12
            dd.line((sx, 0, sx, ly), fill=(255, 200, 100, 160), width=1)
            glow(im, sx, ly + 18, 60 + 12 * pulse, (255, 190, 80), 0.75)
            dd.rounded_rectangle((sx - 14, ly, sx + 14, ly + 40), radius=8, fill=(255, 170, 40, 255))
        for i in range(40):
            x = (i * 53 + math.sin(t + i) * 15) % BW
            y = (t * 60 + i * 97) % BH
            dd.ellipse((x - 1.5, y - 1.5, x + 1.5, y + 1.5), fill=(255, 210, 110, 220))
        glow(im, 270, 700, 280, (255, 90, 60), 0.16 + 0.1 * pulse)
        return im
    return (bg, ['grain', 'vignette', 'bloom'], (1.06, 0.98, 0.96), {})

def build_newyear(pal, rng, ctx):
    base = vgrad((4, 6, 30), (22, 14, 70))
    bursts = [(rng.random() * 9.0, rng.randint(80, BW - 80), rng.randint(120, 520), rng.choice(pal['fw'])) for _ in range(16)]
    conf = [(rng.random() * BW, rng.random() * BH, rng.choice(pal['fw']), rng.random() * 6) for _ in range(70)]

    def bg(t, pulse):
        im = base.copy()
        dd = ImageDraw.Draw(im, 'RGBA')
        for t0, bx, by, col in bursts:
            for tt0 in (t0, t0 + 4.5, t0 + 9.0):
                age = (t - tt0) % 9.0
                if age > 2.0:
                    continue
                for k in range(26):
                    a = k / 26 * 6.2832
                    r = 150 * (1 - math.exp(-age * 2.4))
                    px, py = (bx + math.cos(a) * r, by + math.sin(a) * r + 40 * age * age)
                    al = int(255 * max(0, 1 - age / 2.0))
                    dd.ellipse((px - 2, py - 2, px + 2, py + 2), fill=col + (al,))
                if age < 0.25:
                    glow(im, bx, by, 90, col, 0.8 * (1 - age / 0.25))
        for cx, cy, col, ph in conf:
            y = (cy + t * 55) % BH
            x = cx + math.sin(t * 2 + ph) * 14
            dd.rectangle((x, y, x + 5, y + 3), fill=col + (200,))
        return im
    return (bg, ['grain', 'bloom', 'vignette'], (1, 1, 1.04), {})

def build_cyber(pal, rng, ctx):
    base = vgrad(pal['sky1'], pal['sky2'])
    layers = []
    for depth in range(3):
        sk = Image.new('RGBA', (BW, 520), (0, 0, 0, 0))
        d = ImageDraw.Draw(sk)
        x = 0
        while x < BW:
            w, h = (rng.randint(24, 70), rng.randint(90 + depth * 40, 330 - depth * 20))
            c = 10 + depth * 16
            d.rectangle((x, 520 - h, x + w, 520), fill=(c, c + 2, c + 20, 255))
            for wy in range(520 - h + 8, 512, 12):
                for wx in range(x + 5, x + w - 5, 10):
                    if rng.random() < 0.28:
                        d.rectangle((wx, wy, wx + 4, wy + 6), fill=rng.choice(pal['neon']) + (190,))
            x += w + rng.randint(0, 8)
        layers.append(sk)
    signs = [(rng.randint(30, BW - 120), rng.randint(300, 560), rng.choice(pal['neon']), rng.random() * 6) for _ in range(5)]
    drops = [(rng.random() * BW, rng.random() * BH, rng.uniform(260, 460)) for _ in range(140)]

    def bg(t, pulse):
        im = base.copy()
        for i, sk in enumerate(layers):
            im.alpha_composite(sk, (int(-i * 4 + math.sin(t * 0.3 + i) * (3 + i)), 470 - i * 22))
        dd = ImageDraw.Draw(im, 'RGBA')
        for sx, sy, col, ph in signs:
            on = 0.45 + 0.55 * (1 if math.sin(t * 5 + ph) > -0.6 else 0.15)
            glow(im, sx + 45, sy + 10, 60, col, 0.6 * on)
            dd.rectangle((sx, sy, sx + 90, sy + 18), outline=col + (int(255 * on),), width=2)
        refl = im.crop((0, 400, BW, 700)).transpose(Image.FLIP_TOP_BOTTOM).filter(ImageFilter.GaussianBlur(2))
        refl.putalpha(70)
        im.alpha_composite(refl, (0, 760))
        for rx, ry, sp in drops:
            y = (ry + t * sp) % BH
            x = rx - (y - ry) * 0.12
            dd.line((x, y, x - 3, y + 16), fill=(190, 210, 255, 90), width=1)
        glow(im, 270, 480, 260, pal['neon'][0], 0.12 + 0.12 * pulse)
        return im
    return (bg, ['grain', 'bloom', 'chroma', 'vignette'], (0.96, 1.0, 1.08), {})

def build_space(pal, rng, ctx):
    base = vgrad((2, 2, 14), (10, 6, 34))
    stars = [(rng.uniform(-1, 1), rng.uniform(-1, 1), rng.random()) for _ in range(230)]
    blobs = [(rng.randint(0, BW), rng.randint(0, BH), rng.randint(140, 260), rng.choice(pal['neb'])) for _ in range(5)]

    def bg(t, pulse):
        im = base.copy()
        for bx, by, br, col in blobs:
            glow(im, bx + math.sin(t * 0.4 + br) * 20, by, br, col, 0.32, 1.6)
        dd = ImageDraw.Draw(im, 'RGBA')
        for sx, sy, z0 in stars:
            z = (z0 + t * (0.35 + 0.45 * pulse * 0.3)) % 1.0
            f = z ** 2.2 * 520 + 6
            x, y = (BW / 2 + sx * f, BH / 2 + sy * f * 1.4)
            x2, y2 = (BW / 2 + sx * (f * 0.86), BH / 2 + sy * (f * 0.86) * 1.4)
            dd.line((x2, y2, x, y), fill=(255, 255, 255, int(70 + 185 * z)), width=1 if z < 0.7 else 2)
        glow(im, 100, 830, 130, pal['planet'], 0.9, 1.2)
        dd.ellipse((50, 780, 150, 880), fill=pal['planet'] + (255,))
        dd.arc((10, 810, 190, 850), 10, 170, fill=(255, 230, 180, 200), width=3)
        return im
    return (bg, ['bloom', 'grain', 'chroma', 'vignette'], (1, 1, 1.05), {})

def build_desert(pal, rng, ctx):
    base = vgrad(pal['sky1'], pal['sky2'])
    dunes = [(pal['dunes'][i], 560 + i * 90, 40 + i * 14, 0.01 + i * 0.003, rng.random() * 6, 6 + i * 14) for i in range(len(pal['dunes']))]
    dust = [(rng.random() * BW, rng.random() * BH, rng.uniform(20, 60)) for _ in range(60)]

    def truck(dd, x, y, s, col):
        dd.rectangle((x, y - 28 * s, x + 90 * s, y), fill=col)
        dd.rectangle((x + 90 * s, y - 20 * s, x + 118 * s, y), fill=col)
        dd.polygon([(x + 90 * s, y - 20 * s), (x + 108 * s, y - 20 * s), (x + 118 * s, y - 8 * s), (x + 90 * s, y - 8 * s)], fill=(255, 200, 120, 255))
        for wx in (14, 34, 70, 100):
            dd.ellipse((x + (wx - 7) * s, y - 6 * s, x + (wx + 7) * s, y + 8 * s), fill=(10, 8, 12, 255))

    def bg(t, pulse):
        im = base.copy()
        glow(im, 270, 470, 300, pal['sun'], 0.55 + 0.1 * pulse, 1.4)
        dd = ImageDraw.Draw(im, 'RGBA')
        dd.ellipse((215, 415, 325, 525), fill=pal['sun'] + (255,))
        for i, (col, y0, amp, fr, ph, sp) in enumerate(dunes):
            pts = [(x, y0 + amp * math.sin(x * fr * 2 + ph + t * 0.02 * sp)) for x in range(0, BW + 10, 10)]
            dd.polygon(pts + [(BW, BH), (0, BH)], fill=col + (255,))
            if i == 1:
                for k in range(3):
                    truck(dd, (t * 18 + k * 140) % (BW + 200) - 120, y0 + 20, 0.8, (22, 12, 18, 255))
        for x, y, sp in dust:
            xx = (x + t * sp) % BW
            dd.ellipse((xx - 1, y - 1, xx + 2, y + 1), fill=(255, 210, 160, 90))
        return im
    return (bg, ['grain', 'bloom', 'vignette'], (1.08, 1.0, 0.9), {})

def build_trailer(pal, rng, ctx):
    base = Image.new('RGBA', (BW, BH), (4, 4, 7, 255))
    specks = [(rng.random() * BW, rng.random() * BH, rng.uniform(6, 22), rng.random() * 6) for _ in range(70)]

    def bg(t, pulse):
        im = base.copy()
        dd = ImageDraw.Draw(im, 'RGBA')
        for i, col in enumerate(pal['leaks']):
            glow(im, 270 + math.sin(t * 0.5 + i * 2) * 240, 300 + i * 260 + math.cos(t * 0.4 + i) * 80, 260, col, 0.38 + 0.2 * pulse, 1.5)
        for x, y, sp, ph in specks:
            yy = (y - t * sp) % BH
            dd.ellipse((x - 1, yy - 1, x + 1.2, yy + 1.2), fill=(255, 240, 220, int(70 + 60 * math.sin(t * 3 + ph))))
        if int(t * 24) % 3 == 0:
            for _ in range(3):
                x = random.Random(int(t * 24)).randint(0, BW)
                dd.line((x, 0, x + 1, BH), fill=(255, 255, 255, 38), width=1)
        fl = 80 + 120 * pulse
        flare = radial(int(fl), tuple(pal['flare']), 1.2).resize((int(fl * 6), int(fl * 0.5)), Image.BILINEAR)
        im.alpha_composite(flare, (int(270 - flare.width / 2), int(560 - flare.height / 2)))
        return im
    return (bg, ['grain', 'bloom', 'vignette', 'flicker'], (1.04, 1.0, 0.96), {})

def build_disco(pal, rng, ctx):
    base = vgrad((14, 4, 34), (40, 8, 70))

    def bg(t, pulse):
        im = base.copy()
        dd = ImageDraw.Draw(im, 'RGBA')
        for k in range(5):
            a = math.sin(t * 1.2 + k * 1.3) * 0.55
            col = pal['beams'][k % len(pal['beams'])]
            x2 = BW / 2 + math.tan(a) * 900
            dd.polygon([(BW / 2 - 6 + (k - 2) * 24, 40), (BW / 2 + 6 + (k - 2) * 24, 40), (x2 + 120, 900), (x2 - 120, 900)], fill=col + (46 + int(30 * pulse),))
        horizon = 600
        for r in range(9):
            y0 = horizon + r ** 1.8 * 6.5
            y1 = horizon + (r + 1) ** 1.8 * 6.5
            if y0 > BH:
                break
            for c in range(-8, 9):
                x0 = BW / 2 + c * (14 + (y0 - horizon) * 0.55)
                x1 = BW / 2 + (c + 1) * (14 + (y0 - horizon) * 0.55)
                x0b = BW / 2 + c * (14 + (y1 - horizon) * 0.55)
                x1b = BW / 2 + (c + 1) * (14 + (y1 - horizon) * 0.55)
                col = pal['tiles'][(r + c + int(t * 2)) % len(pal['tiles'])]
                dd.polygon([(x0, y0), (x1, y0), (x1b, y1), (x0b, y1)], fill=col + (int(110 + 120 * pulse * ((r + c) % 2)),), outline=(0, 0, 0, 200))
        glow(im, 270, 80, 60, (255, 255, 255), 0.5)
        dd.ellipse((240, 50, 300, 110), fill=(190, 195, 215, 255))
        for k in range(14):
            a = t * 2 + k
            x, y = (270 + math.cos(a) * 24, 80 + math.sin(a * 1.3) * 24)
            dd.ellipse((x - 2, y - 2, x + 2, y + 2), fill=(255, 255, 255, 255))
        return im
    return (bg, ['bloom', 'grain', 'vignette'], (1, 1, 1.05), {})
PAL = {'highway': [dict(sky1=(4, 8, 28), sky2=(40, 24, 66), bldg=(10, 12, 26), moon=(235, 235, 210), ground=(8, 8, 12), road=(22, 22, 30), lamp=(255, 190, 90), accent=(255, 190, 70)), dict(sky1=(8, 4, 20), sky2=(110, 30, 60), bldg=(18, 8, 24), moon=(255, 200, 160), ground=(10, 6, 12), road=(26, 18, 28), lamp=(255, 120, 80), accent=(255, 110, 90)), dict(sky1=(2, 14, 30), sky2=(10, 64, 90), bldg=(6, 20, 32), moon=(200, 240, 255), ground=(4, 10, 14), road=(16, 26, 34), lamp=(120, 230, 255), accent=(90, 220, 255))], 'season': None, 'yalda': [dict(accent=(255, 205, 100)), dict(accent=(255, 160, 90))], 'newyear': [dict(fw=[(255, 80, 120), (255, 210, 80), (90, 220, 255), (170, 120, 255)], accent=(255, 214, 90)), dict(fw=[(255, 255, 255), (255, 215, 120), (255, 150, 60)], accent=(255, 230, 140))], 'cyber': [dict(sky1=(8, 0, 30), sky2=(0, 40, 70), neon=[(255, 40, 160), (0, 230, 255), (255, 220, 0)], accent=(0, 230, 255)), dict(sky1=(20, 0, 20), sky2=(60, 0, 50), neon=[(255, 60, 60), (255, 160, 0), (255, 0, 200)], accent=(255, 90, 160))], 'space': [dict(neb=[(90, 40, 200), (200, 40, 150), (30, 90, 220)], planet=(220, 110, 60), accent=(120, 200, 255)), dict(neb=[(20, 140, 160), (60, 60, 200), (160, 40, 100)], planet=(90, 150, 230), accent=(255, 190, 100))], 'desert': [dict(sky1=(255, 168, 70), sky2=(80, 24, 90), sun=(255, 232, 150), dunes=[(150, 70, 60), (110, 48, 56), (62, 26, 44)], accent=(255, 200, 100)), dict(sky1=(255, 120, 90), sky2=(40, 20, 80), sun=(255, 200, 190), dunes=[(130, 60, 80), (88, 36, 74), (40, 18, 56)], accent=(255, 170, 150))], 'trailer': [dict(leaks=[(255, 120, 40), (40, 120, 255), (255, 60, 120)], flare=(120, 190, 255), accent=(255, 200, 120)), dict(leaks=[(255, 80, 20), (255, 190, 60), (60, 60, 200)], flare=(255, 170, 90), accent=(255, 170, 90))], 'disco': [dict(beams=[(255, 60, 200), (60, 220, 255), (255, 230, 60)], tiles=[(255, 40, 180), (40, 210, 255), (255, 220, 40), (120, 60, 255)], accent=(255, 220, 60)), dict(beams=[(120, 255, 120), (255, 100, 200), (100, 160, 255)], tiles=[(60, 255, 140), (255, 70, 190), (80, 140, 255), (255, 150, 40)], accent=(120, 255, 160))]}
BUILDERS = dict(highway=build_highway, season=build_season, yalda=build_yalda, newyear=build_newyear, cyber=build_cyber, space=build_space, desert=build_desert, trailer=build_trailer, disco=build_disco)
LABEL = dict(highway='Cinematic Night Highway', season='Seasonal Mood', yalda='Yalda Night', newyear='New Year Countdown', cyber='Cyberpunk Rain City', space='Space Warp', desert='Desert Sunset Convoy', trailer='Movie Trailer', disco='Disco Dance Floor')
EVENTS = dict(yalda=((12, 15), (12, 22)), newyear=((12, 26), (1, 3)))
FORCED_DAYS = {(12, 21): 'yalda', (12, 31): 'newyear'}

def season_palette(month):
    if month in (12, 1, 2):
        return dict(kind='snow', sky1=(6, 22, 52), sky2=(60, 100, 150), hills=[(210, 225, 240), (170, 195, 220), (120, 150, 190)], aurora=[(60, 255, 180), (120, 120, 255), (60, 220, 255)], particle=[(255, 255, 255)], accent=(150, 225, 255), grade=(0.97, 1.0, 1.06))
    if month in (3, 4, 5):
        return dict(kind='petal', sky1=(140, 205, 255), sky2=(255, 225, 235), hills=[(160, 215, 150), (110, 180, 120), (70, 140, 100)], particle=[(255, 170, 200), (255, 210, 225), (255, 255, 255)], accent=(255, 120, 170), text=(30, 40, 70), sub=(70, 80, 110), anim='rise')
    if month in (6, 7, 8):
        return dict(kind='sand', sky1=(60, 170, 255), sky2=(255, 230, 160), hills=[(255, 215, 130), (240, 180, 100), (200, 140, 80)], particle=[(255, 235, 170)], accent=(255, 150, 40), text=(20, 40, 70), sub=(60, 80, 110), anim='rise')
    return dict(kind='leaf', sky1=(255, 170, 80), sky2=(120, 50, 40), hills=[(180, 90, 40), (130, 60, 36), (80, 36, 30)], particle=[(240, 110, 30), (210, 60, 30), (250, 180, 40)], accent=(255, 190, 80), grade=(1.06, 1.0, 0.92))

class Theme:

    def __init__(self, name, pal_idx, seed, ctx, month):
        self.name, self.pal_idx = (name, pal_idx)
        rng = random.Random(seed)
        pal = season_palette(month) if name == 'season' else dict(PAL[name][pal_idx % len(PAL[name])])
        pal.setdefault('accent', (255, 200, 80))
        pal['tname'] = name
        self.pal = pal
        self.bg_fn, fx, grade, _ = BUILDERS[name](pal, rng, ctx)
        self.fx = FX(fx, grade, seed)
        self.style = _style(pal)
        self.label = LABEL[name] + (' (' + pal['kind'] + ')' if name == 'season' else '')

    def bg(self, t, pulse):
        return self.bg_fn(t, pulse).resize((FW, FH), Image.BILINEAR)

def n_palettes(name):
    return 4 if name == 'season' else len(PAL[name])

def _arm(d, S, sx, sy, ang, l1, l2, bend, col, w, side):
    a = math.radians(ang)
    ex, ey = (sx + side * math.cos(a) * l1, sy + math.sin(a) * l1)
    b = math.radians(ang + bend)
    hx, hy = (ex + side * math.cos(b) * l2, ey + math.sin(b) * l2)
    d.line((sx * S, sy * S, ex * S, ey * S), fill=col, width=int(w * S), joint='curve')
    d.line((ex * S, ey * S, hx * S, hy * S), fill=col, width=int(w * S), joint='curve')
    for px, py in ((sx, sy), (ex, ey)):
        d.ellipse(((px - w / 2) * S, (py - w / 2) * S, (px + w / 2) * S, (py + w / 2) * S), fill=col)
    return (hx, hy)

def _moves(move, ph):
    s = math.sin(ph)
    if move == 0:
        return ((-95 + 25 * s, 30 * s), (-85 - 25 * s, -30 * s))
    if move == 1:
        return ((50, 20), (-100 + 22 * math.sin(ph * 2), 50 * math.sin(ph * 2)))
    if move == 2:
        return ((-60 if s > 0 else 70, 10), (70 if s > 0 else -60, 10))
    return ((25 + 35 * s, 25), (25 - 35 * s, 25))

def draw_mascot(kind, t, beat: Beat, pal, size=700, move_override=None):
    pulse = beat.pulse(t)
    ph = beat.phase(t)
    idx = beat.idx(t)
    move = move_override if move_override is not None else idx // 4 % 4
    S = size * 2
    im = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    bob = -abs(math.sin(ph / 2)) * 0.035 - pulse * 0.012 + (0.06 if kind in ('robot', 'mechanic') else 0)
    sq = 1 + 0.05 * pulse
    L, R = _moves(move, ph)
    acc = tuple(pal['accent'])
    outline = (20, 20, 30, 255)
    foot_l, foot_r = (max(0, math.sin(ph)) * 0.04, max(0, -math.sin(ph)) * 0.04)
    if kind == 'robot':
        metal, dark = ((205, 210, 222, 255), (70, 76, 96, 255))
        for side, ang, foot in ((-1, L, foot_l), (1, R, foot_r)):
            x = 0.5 + side * 0.07
            d.rounded_rectangle(((x - 0.035) * S, (0.6 + bob) * S, (x + 0.035) * S, (0.8 - foot + bob) * S), radius=int(0.02 * S), fill=dark)
            d.rounded_rectangle(((x - 0.06) * S, (0.8 - foot + bob) * S, (x + 0.06) * S, (0.86 - foot + bob) * S), radius=int(0.025 * S), fill=acc + (255,))
        d.rounded_rectangle((0.36 * S, (0.3 + bob) * S, 0.64 * S, (0.62 + bob) * S), radius=int(0.05 * S), fill=metal, outline=outline, width=int(0.008 * S))
        d.rounded_rectangle((0.42 * S, (0.4 + bob) * S, 0.58 * S, (0.52 + bob) * S), radius=int(0.02 * S), fill=(18, 24, 40, 255))
        cx, cy = (0.5, 0.46 + bob)
        d.ellipse(((cx - 0.03) * S, (cy - 0.03) * S, (cx + 0.03) * S, (cy + 0.03) * S), outline=acc + (255,), width=int(0.01 * S))
        for side, ang in ((-1, L[0]), (1, R[0])):
            _arm(d, S, 0.5 + side * 0.14, 0.35 + bob, (L if side < 0 else R)[0], 0.15, 0.13, (L if side < 0 else R)[1], dark, 0.032, side)
        hy = 0.22 + bob - pulse * 0.01
        d.line((0.5 * S, (hy - 0.1) * S, 0.5 * S, (hy - 0.15) * S), fill=dark, width=int(0.012 * S))
        d.ellipse((0.475 * S, (hy - 0.18) * S, 0.525 * S, (hy - 0.13) * S), fill=acc + (255,) if int(t * 4) % 2 == 0 else (255, 255, 255, 255))
        d.rounded_rectangle((0.37 * S, (hy - 0.1) * S, 0.63 * S, (hy + 0.1) * S), radius=int(0.05 * S), fill=metal, outline=outline, width=int(0.008 * S))
        d.rounded_rectangle((0.4 * S, (hy - 0.05) * S, 0.6 * S, (hy + 0.04) * S), radius=int(0.03 * S), fill=(18, 24, 40, 255))
        for ex in (0.455, 0.545):
            d.ellipse(((ex - 0.022) * S, (hy - 0.02) * S, (ex + 0.022) * S, (hy + 0.024) * S), fill=acc + (255,))
        d.line((0.46 * S, (hy + 0.07) * S, 0.54 * S, (hy + 0.07) * S), fill=dark, width=int(0.01 * S))
    elif kind == 'mechanic':
        skin, blue, yellow = ((255, 208, 165, 255), (40, 90, 190, 255), (255, 205, 40, 255))
        for side, foot in ((-1, foot_l), (1, foot_r)):
            x = 0.5 + side * 0.07
            d.rounded_rectangle(((x - 0.04) * S, (0.6 + bob) * S, (x + 0.04) * S, (0.8 - foot + bob) * S), radius=int(0.02 * S), fill=blue)
            d.rounded_rectangle(((x - 0.065) * S, (0.78 - foot + bob) * S, (x + 0.065) * S, (0.86 - foot + bob) * S), radius=int(0.03 * S), fill=(60, 40, 30, 255))
        d.rounded_rectangle((0.36 * S, (0.32 + bob) * S, 0.64 * S, (0.64 + bob) * S), radius=int(0.05 * S), fill=blue, outline=outline, width=int(0.008 * S))
        d.rounded_rectangle((0.44 * S, (0.43 + bob) * S, 0.56 * S, (0.52 + bob) * S), radius=int(0.015 * S), fill=(30, 70, 150, 255), outline=outline, width=int(0.006 * S))
        for side in (-1, 1):
            hx, hy2 = _arm(d, S, 0.5 + side * 0.14, 0.37 + bob, (L if side < 0 else R)[0], 0.15, 0.13, (L if side < 0 else R)[1], skin, 0.036, side)
            d.ellipse(((hx - 0.03) * S, (hy2 - 0.03) * S, (hx + 0.03) * S, (hy2 + 0.03) * S), fill=(245, 245, 245, 255))
            if side == 1:
                d.line((hx * S, hy2 * S, (hx + 0.05) * S, (hy2 - 0.12) * S), fill=(170, 175, 185, 255), width=int(0.018 * S))
                d.ellipse(((hx + 0.03) * S, (hy2 - 0.16) * S, (hx + 0.08) * S, (hy2 - 0.11) * S), outline=(170, 175, 185, 255), width=int(0.012 * S))
        hy = 0.22 + bob
        d.ellipse((0.39 * S, (hy - 0.12) * S, 0.61 * S, (hy + 0.11) * S), fill=skin, outline=outline, width=int(0.008 * S))
        d.pieslice((0.37 * S, (hy - 0.17) * S, 0.63 * S, (hy + 0.05) * S), 180, 360, fill=yellow, outline=outline, width=int(0.008 * S))
        d.rounded_rectangle((0.36 * S, (hy - 0.05) * S, 0.64 * S, (hy - 0.025) * S), radius=int(0.01 * S), fill=yellow, outline=outline, width=int(0.006 * S))
        for ex in (0.46, 0.54):
            d.ellipse(((ex - 0.014) * S, (hy - 0.005) * S, (ex + 0.014) * S, (hy + 0.03) * S), fill=(30, 30, 40, 255))
        d.arc((0.44 * S, (hy + 0.01) * S, 0.56 * S, (hy + 0.085) * S), 15, 165, fill=(140, 40, 40, 255), width=int(0.01 * S))
    elif kind == 'truck':
        body = acc + (255,)
        tilt = 5 * math.sin(ph / 2)
        hop = -abs(math.sin(ph / 2)) * 0.05 - pulse * 0.02
        y0 = 0.5 + hop
        d.rounded_rectangle((0.08 * S, (y0 - 0.2) * S, 0.64 * S, (y0 + 0.1) * S), radius=int(0.02 * S), fill=(235, 238, 245, 255), outline=outline, width=int(0.008 * S))
        d.rectangle((0.08 * S, (y0 + 0.02) * S, 0.64 * S, (y0 + 0.05) * S), fill=body)
        d.rounded_rectangle((0.66 * S, (y0 - 0.12) * S, 0.92 * S, (y0 + 0.1) * S), radius=int(0.03 * S), fill=body, outline=outline, width=int(0.008 * S))
        d.polygon([(0.7 * S, (y0 - 0.1) * S), (0.82 * S, (y0 - 0.1) * S), (0.89 * S, (y0 - 0.01) * S), (0.7 * S, (y0 - 0.01) * S)], fill=(180, 225, 255, 255), outline=outline)
        for ex in (0.745, 0.815):
            d.ellipse(((ex - 0.022) * S, (y0 - 0.075) * S, (ex + 0.022) * S, (y0 - 0.03) * S), fill=(255, 255, 255, 255), outline=outline)
            d.ellipse(((ex - 0.008 + 0.006 * math.sin(ph)) * S, (y0 - 0.06) * S, (ex + 0.008 + 0.006 * math.sin(ph)) * S, (y0 - 0.04) * S), fill=(10, 10, 20, 255))
        d.arc((0.74 * S, (y0 - 0.03) * S, 0.88 * S, (y0 + 0.07) * S), 20, 160, fill=(40, 20, 20, 255), width=int(0.01 * S))
        lit = (255, 250, 190, 255) if pulse > 0.4 else (255, 215, 120, 255)
        d.ellipse((0.895 * S, (y0 + 0.0) * S, 0.935 * S, (y0 + 0.04) * S), fill=lit)
        for wx in (0.2, 0.32, 0.74, 0.86):
            wy = y0 + 0.12
            d.ellipse(((wx - 0.06) * S, (wy - 0.06) * S, (wx + 0.06) * S, (wy + 0.06) * S), fill=(25, 25, 32, 255))
            d.ellipse(((wx - 0.028) * S, (wy - 0.028) * S, (wx + 0.028) * S, (wy + 0.028) * S), fill=(200, 205, 215, 255))
            a = t * 9
            d.line((wx * S, wy * S, (wx + 0.028 * math.cos(a)) * S, (wy + 0.028 * math.sin(a)) * S), fill=(60, 60, 70, 255), width=int(0.008 * S))
        for k in range(3):
            px = 0.05 - k * 0.03 - (t * 0.2 + k * 0.3) % 1 * 0.05
            d.ellipse((px * S, (y0 - 0.14 - k * 0.03) * S, (px + 0.03 + k * 0.01) * S, (y0 - 0.11 - k * 0.02) * S), fill=(230, 230, 235, 150))
        im = im.rotate(tilt, resample=Image.BICUBIC, center=(S / 2, S * 0.7))
    else:
        jump = -abs(math.sin(ph / 2)) * 0.07 - pulse * 0.03
        gx, gy = (0.5, 0.45 + jump)
        rot = t * 45
        pts = []
        for k in range(24):
            a = math.radians(rot + k * 15)
            r = 0.26 if k // 2 % 2 == 0 else 0.21
            pts.append(((gx + math.cos(a) * r) * S, (gy + math.sin(a) * r) * S))
        for side, foot in ((-1, foot_l), (1, foot_r)):
            x = 0.5 + side * 0.08
            d.line((x * S, (gy + 0.2) * S, x * S, (0.82 - foot + jump * 0.3) * S), fill=(60, 64, 80, 255), width=int(0.03 * S))
            d.rounded_rectangle(((x - 0.06) * S, (0.8 - foot + jump * 0.3) * S, (x + 0.06) * S, (0.86 - foot + jump * 0.3) * S), radius=int(0.03 * S), fill=acc + (255,))
        d.polygon(pts, fill=(185, 192, 208, 255), outline=outline)
        d.ellipse(((gx - 0.19) * S, (gy - 0.19) * S, (gx + 0.19) * S, (gy + 0.19) * S), fill=acc + (255,), outline=outline, width=int(0.008 * S))
        for ex in (-0.07, 0.07):
            d.ellipse(((gx + ex - 0.04) * S, (gy - 0.07) * S, (gx + ex + 0.04) * S, (gy + 0.02) * S), fill=(255, 255, 255, 255), outline=outline, width=int(0.006 * S))
            d.ellipse(((gx + ex - 0.015 + 0.012 * math.sin(ph)) * S, (gy - 0.045) * S, (gx + ex + 0.015 + 0.012 * math.sin(ph)) * S, (gy - 0.01) * S), fill=(10, 10, 20, 255))
        d.arc(((gx - 0.09) * S, (gy - 0.01) * S, (gx + 0.09) * S, (gy + 0.11) * S), 20, 160, fill=(30, 20, 30, 255), width=int(0.012 * S))
        for side in (-1, 1):
            _arm(d, S, gx + side * 0.25, gy, (L if side < 0 else R)[0], 0.12, 0.1, (L if side < 0 else R)[1], (60, 64, 80, 255), 0.028, side)
    im = im.resize((size, size), Image.LANCZOS)
    sway = math.sin(ph / 2) * 4
    if kind != 'truck':
        im = im.rotate(sway, resample=Image.BICUBIC)
    if sq != 1:
        im = im.resize((int(size / sq), int(size * sq)), Image.BILINEAR)
    return im
