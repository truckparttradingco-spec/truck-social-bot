from __future__ import annotations
import argparse
import json
import math
import random
import subprocess
import wave
from datetime import date, timedelta
from pathlib import Path
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter
import reel as R
import themes as T
from reel import W, H, FPS, clamp, ease_back, ease_out, fit, put, rounded, shadowed, text_layer
from tsb.config import ROOT, load_config
LOCS = ['highway', 'desert', 'cyber', 'space', 'trailer', 'season', 'disco']
MASCOTS = ['robot', 'mechanic', 'truck', 'gear']
STATE_DEFAULT = ROOT / 'blockbuster_state.json'
TAG_A = [('THE ROAD IS BRUTAL', 'جاده بی\u200cرحم است'), ('EVERY MILE COUNTS', 'هر کیلومتر مهم است'), ('THEY SAID IMPOSSIBLE', 'می\u200cگفتند غیرممکن است'), ('NO SECOND CHANCES', 'فرصت دوم وجود ندارد'), ('THE ENGINE ROARS', 'موتور می\u200cغرد'), ('THE MISSION', 'مأموریت'), ('ONE LAST SHIPMENT', 'آخرین بار'), ('DEADLINE: TONIGHT', 'مهلت: امشب'), ('THE CONVOY WAITS', 'کاروان منتظر است'), ('IN A WORLD OF WEAR', 'در دنیایی از فرسایش')]
TAG_B = [('ONE PART', 'فقط یک قطعه'), ('ONE HERO', 'یک قهرمان'), ('ONE CODE', 'یک کد'), ('ONE PRECISION', 'یک دقت بی\u200cنقص'), ('PURE PRECISION', 'دقت خالص'), ('GENUINE POWER', 'قدرت اصل'), ('BUILT TO LAST', 'ساخته برای ماندن'), ('ZERO COMPROMISE', 'بدون مصالحه'), ('TOTAL CONTROL', 'کنترل کامل'), ('MAXIMUM GRIP', 'حداکثر اطمینان')]
TAG_C = [('CHANGES EVERYTHING', 'همه\u200cچیز را تغییر می\u200cدهد'), ('NEVER FAILS', 'هرگز شکست نمی\u200cخورد'), ('SAVES THE DAY', 'روز را نجات می\u200cدهد'), ('KEEPS YOU MOVING', 'شما را در حرکت نگه می\u200cدارد'), ('WINS THE ROAD', 'جاده را می\u200cبرد'), ('DEFIES THE ODDS', 'شرایط را شکست می\u200cدهد'), ('FEARS NOTHING', 'از هیچ\u200cچیز نمی\u200cترسد'), ('RULES THE ROAD', 'بر جاده حکم می\u200cراند'), ('STARTS NOW', 'از همین حالا شروع می\u200cشود'), ('IS HERE', 'آمده است')]
VARIANTS = [((255, 176, 60), (0, 70, 90), (120, 50, 0)), ((255, 70, 60), (60, 0, 10), (110, 40, 0)), ((90, 200, 255), (0, 30, 90), (90, 60, 0)), ((120, 255, 150), (0, 60, 40), (80, 30, 90)), ((255, 90, 200), (50, 0, 80), (0, 70, 90)), ((255, 220, 80), (40, 30, 0), (100, 20, 20)), ((255, 255, 255), (10, 20, 50), (70, 70, 70)), ((170, 130, 255), (30, 0, 90), (0, 80, 80))]
BRICK_COLS = [(230, 50, 50), (250, 200, 30), (40, 110, 220), (40, 170, 90), (240, 120, 30)]
SR = 44100

def _env(n, tau):
    return np.exp(-np.arange(n) / (tau * SR))

def sfx_track(total, impacts, risers, whooshes, path):
    out = np.zeros(int(total * SR) + SR, np.float32)
    rng = np.random.default_rng(3)

    def add(t0, sig):
        i = int(t0 * SR)
        j = min(len(out), i + len(sig))
        if i < len(out) and j > i:
            out[i:j] += sig[:j - i]
    for t0, k, kind in impacts:
        n = int((1.1 if kind == 'boom' else 0.45) * SR)
        tt = np.arange(n) / SR
        f = 28 + 60 * np.exp(-tt * 6) if kind == 'boom' else 55 + 130 * np.exp(-tt * 14)
        ph = 2 * np.pi * np.cumsum(f) / SR
        sig = np.sin(ph) * _env(n, 0.32 if kind == 'boom' else 0.1)
        nz = rng.normal(0, 1, n).astype(np.float32)
        nz = np.convolve(nz, np.ones(24) / 24, mode='same') * _env(n, 0.06) * 0.9
        click = rng.normal(0, 1, n).astype(np.float32) * _env(n, 0.006) * 0.8
        add(t0, (sig * 1.0 + nz + click) * 0.85 * k)
    for t0, d in risers:
        n = int(d * SR)
        tt = np.arange(n) / SR
        f = 180 + 1700 * (tt / d) ** 2
        sig = np.sin(2 * np.pi * np.cumsum(f) / SR) * 0.25
        nz = np.convolve(rng.normal(0, 1, n), np.ones(6) / 6, mode='same') * 0.3
        add(t0, (sig + nz) * (tt / d) ** 2 * 0.55)
    for t0, d in whooshes:
        n = int(d * SR)
        nz = rng.normal(0, 1, n)
        ker = max(3, int(40 - 30 * 0.5))
        nz = np.convolve(nz, np.ones(ker) / ker, mode='same')
        e = np.sin(np.linspace(0, np.pi, n)) ** 2
        add(t0, (nz * e * 0.55).astype(np.float32))
    out = np.clip(out, -1, 1)
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        stereo = np.repeat((out * 32000).astype(np.int16)[:, None], 2, axis=1)
        w.writeframes(stereo.tobytes())

def metal_text(text, size, accent, max_w=980):
    base = text_layer(text, 'bold', size, (255, 255, 255, 255), max_w=max_w)
    a = base.getchannel('A')
    w, h = base.size
    t = np.linspace(0, 1, h)[:, None]
    top, mid, bot = (np.array([255, 255, 255]), np.array([170, 180, 195]), np.array(accent))
    g = np.where(t < 0.5, top + (mid - top) * (t / 0.5), mid + (bot - mid) * ((t - 0.5) / 0.5))
    arr = np.zeros((h, w, 4), 'uint8')
    arr[..., :3] = np.repeat(g[:, None, :], w, axis=1).astype('uint8')
    arr[..., 3] = np.array(a)
    img = Image.fromarray(arr)
    out = Image.new('RGBA', (w + 40, h + 40), (0, 0, 0, 0))
    gl = text_layer(text, 'bold', size, tuple(accent) + (255,), stroke=8, stroke_fill=tuple(accent) + (255,), max_w=max_w).filter(ImageFilter.GaussianBlur(12))
    out.alpha_composite(gl, (20 - (gl.width - w) // 2, 20 - (gl.height - h) // 2))
    out.alpha_composite(img, (20, 20))
    return out

def brick_img(col, w=170):
    s = 2
    W2, H2 = (w * s, int(w * 0.62) * s)
    im = Image.new('RGBA', (W2 + 40, H2 + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    dep = int(w * 0.14) * s
    x0, y0, bw, bh = (10, 30 + dep, W2 - dep, H2 - dep - 10)
    top = tuple((min(255, int(c * 1.3)) for c in col))
    side = tuple((int(c * 0.62) for c in col))
    d.polygon([(x0, y0), (x0 + dep, y0 - dep), (x0 + bw + dep, y0 - dep), (x0 + bw, y0)], fill=top + (255,))
    d.polygon([(x0 + bw, y0), (x0 + bw + dep, y0 - dep), (x0 + bw + dep, y0 + bh - dep), (x0 + bw, y0 + bh)], fill=side + (255,))
    d.rectangle((x0, y0, x0 + bw, y0 + bh), fill=col + (255,))
    d.rectangle((x0, y0, x0 + bw, y0 + int(bh * 0.18)), fill=tuple((min(255, int(c * 1.12)) for c in col)) + (255,))
    for k in range(4):
        cx = x0 + bw * (0.14 + 0.24 * k) + dep * 0.5
        cy = y0 - dep * 0.5
        d.ellipse((cx - dep * 0.62, cy - dep * 0.42, cx + dep * 0.62, cy + dep * 0.42), fill=top + (255,), outline=side + (255,), width=3)
        d.rectangle((cx - dep * 0.62, cy - dep * 0.1 - 6, cx + dep * 0.62, cy + dep * 0.05), fill=top + (255,))
        d.ellipse((cx - dep * 0.62, cy - dep * 0.62, cx + dep * 0.62, cy + dep * 0.2), fill=tuple((min(255, int(c * 1.4)) for c in col)) + (255,), outline=side + (255,), width=3)
    return im.resize((im.width // s, im.height // s), Image.LANCZOS)

def vgrad_full(c1, c2, a1, a2):
    t = np.linspace(0, 1, H)[:, None, None]
    a, b = (np.array(c1 + (a1,), float)[None, None, :], np.array(c2 + (a2,), float)[None, None, :])
    return Image.fromarray(np.repeat(a + (b - a) * t, W, axis=1).astype('uint8'), 'RGBA')

class Film:

    def __init__(self, cfg, prod, theme, tag, mascot, beat, d, kind='reel', variant=0):
        theme.style = dict(theme.style, accent=VARIANTS[variant % len(VARIANTS)][0])
        self.var = VARIANTS[variant % len(VARIANTS)]
        self.kind, self.theme, self.mascot, self.beat, self.date, self.tag = (kind, theme, mascot, beat, d, tag)
        rl = R.Reel(cfg, prod, 0, style=theme.style)
        self.rl, self.L, self.f, self.code, self.brand, self.cat = (rl, rl.L, rl.fields, rl.code, rl.brand, rl.cat)
        acc = tuple(theme.style['accent'])
        self.acc = acc
        L = self.L
        slug = rl.slug
        box = R.asset('BOX', R.BOX_BY_SLUG.get(slug, ''))
        logo = R.asset('LOGO', R.LOGO_BY_SLUG.get(slug, 'truck part logo')) or R.asset('LOGO', 'truck part logo')
        pimg = Image.open(prod.path).convert('RGBA')
        pimg = pimg.resize((pimg.width * 2, pimg.height * 2), Image.LANCZOS).filter(ImageFilter.UnsharpMask(2, 80, 2))
        self.box = shadowed(fit(box, 720, 720), 26, (0, 24), 170) if box is not None else None
        self.box_small = shadowed(fit(box, 400, 400), 18, (0, 14), 150) if box is not None else None
        self.prod = shadowed(fit(pimg, 600, 600), 26, (0, 24), 170)
        self.prod_h = fit(pimg, 600, 600).height
        self.prod_big = shadowed(fit(pimg, 840, 840), 26, (0, 24), 170)
        plate = rounded((760, 300), 44, (255, 255, 255, 255))
        li = fit(logo, 680, 240)
        plate.alpha_composite(li, ((760 - li.width) // 2, (300 - li.height) // 2))
        self.logo_plate = shadowed(plate, 24, (0, 16), 160)
        tp = R.asset('LOGO', 'truck part logo')
        tplate = rounded((760, 280), 44, (255, 255, 255, 255))
        ti = fit(tp, 680, 220)
        tplate.alpha_composite(ti, ((760 - ti.width) // 2, (280 - ti.height) // 2))
        self.tpt_plate = shadowed(tplate, 24, (0, 16), 160)
        self.poster = L['poster']
        self.contact = L['contact']
        self.country = L.get('country')
        self.specs = R.specs_for(self.f)[:4]
        self.bricks = [brick_img(BRICK_COLS[i % len(BRICK_COLS)]) for i in range(10)]
        rng = random.Random(self.date.toordinal())
        self.brick_start = [(rng.choice([-400, W + 400]), rng.randint(200, 1500), rng.randint(-70, 70)) for _ in range(10)]
        self.fa_name = L['name_fa']
        self.code_metal = metal_text(self.code, 230, acc)
        sl = []

        def big(en):
            mk = lambda x: text_layer(x, 'bold', 190, (255, 255, 255, 255), stroke=6, stroke_fill=acc + (255,), max_w=960)
            ws = en.split(' ')
            if len(en) > 11 and len(ws) > 1:
                best = min(range(1, len(ws)), key=lambda i: abs(len(' '.join(ws[:i])) - len(' '.join(ws[i:]))))
                a, b = (mk(' '.join(ws[:best])), mk(' '.join(ws[best:])))
                im = Image.new('RGBA', (max(a.width, b.width), a.height + b.height - 20), (0, 0, 0, 0))
                im.alpha_composite(a, ((im.width - a.width) // 2, 0))
                im.alpha_composite(b, ((im.width - b.width) // 2, a.height - 20))
                return im
            return mk(en)
        for en, fa in tag:
            sl.append((big(en), text_layer(fa, 'fa', 74, (255, 255, 255, 255), stroke=3, stroke_fill=(0, 0, 0, 200), max_w=960)))
        self.slams = sl
        self.T_presents = text_layer('TRUCK PART TRADING', 'cond', 72, (255, 255, 255, 255))
        self.T_presents2 = text_layer('P R E S E N T S', 'cond', 50, acc + (255,))
        self.T_starring = text_layer('S T A R R I N G', 'cond', 64, acc + (255,))
        self.T_genuine = text_layer('ORIGINAL  •  GENUINE  •  TESTED', 'cond', 50, (225, 228, 235, 255))
        self.T_box_en = text_layer('ORIGINAL BOX', 'bold', 84, (255, 255, 255, 255), stroke=3, stroke_fill=acc + (255,))
        self.T_box_fa = text_layer('جعبه اصلی', 'fa', 66, (255, 255, 255, 255))
        self.T_avail = text_layer('AVAILABLE NOW', 'bold', 130, acc + (255,), stroke=5, stroke_fill=(0, 0, 0, 255), max_w=980)
        self.T_avail_fa = text_layer('هم\u200cاکنون موجود است', 'fa', 70, (255, 255, 255, 255), stroke=3, stroke_fill=(0, 0, 0, 220))
        credits = f'STARRING {self.code}   •   DIRECTED BY TRUCK PART TRADING   •   RATED G FOR GENUINE'
        self.T_credits = text_layer(credits, 'cond', 34, (225, 228, 235, 255), max_w=1000)
        self.T_cta = text_layer('کد قطعه را در دایرکت بفرستید', 'fa', 66, (255, 255, 255, 255), stroke=3, stroke_fill=(0, 0, 0, 220))
        self.spec_layers = []
        for lab, val in self.specs:
            self.spec_layers.append((text_layer(lab.upper(), 'cond', 74, acc + (255,)), text_layer(val, 'bold', 210, (255, 255, 255, 255), stroke=5, stroke_fill=(0, 0, 0, 255), max_w=960)))
        if kind == 'reel':
            self.slam_t = [1.2, 1.9, 2.6]
            self.star_t, self.box_t, self.ped_t, self.drop_t = (3.5, 5.3, 7.4, 8.9)
            self.spec_t, self.spec_dur = (10.0, 0.6)
        else:
            self.slam_t = [0.35, 0.85]
            self.star_t, self.box_t, self.ped_t, self.drop_t = (-1, 1.7, 3.1, 4.3)
            self.spec_t, self.spec_dur = (5.2, 0.7)
        nspec = len(self.specs[:4 if kind == 'reel' else 2]) + (1 if self.country is not None and kind == 'reel' else 0)
        self.nspec = nspec
        self.fin_t = self.spec_t + self.spec_dur * nspec + 0.15
        self.total = self.fin_t + (3.4 if kind == 'reel' else 2.6)
        self.impacts = []
        if kind == 'reel':
            for i, t0 in enumerate(self.slam_t):
                self.impacts.append((t0, 0.9 if i == 0 else 0.6, 'boom' if i == 0 else 'hit', (W / 2, 900)))
            self.impacts.append((self.star_t, 1.0, 'boom', (W / 2, 900)))
        else:
            for i, t0 in enumerate(self.slam_t):
                self.impacts.append((t0, 0.7, 'hit', (W / 2, 900)))
        self.impacts.append((self.box_t, 1.2, 'boom', (W / 2, 940)))
        self.impacts.append((self.drop_t, 1.0, 'boom', (420, 1250)))
        for i in range(nspec):
            self.impacts.append((self.spec_t + i * self.spec_dur, 0.5, 'hit', (W / 2, 900)))
        self.impacts.append((self.fin_t, 1.2, 'boom', (W / 2, 900)))
        self.dark = Image.new('RGBA', (W, H), (0, 0, 0, 118))
        self.tone = vgrad_full(self.var[1], self.var[2], 70, 80)
        nz = np.random.default_rng(5).random((24, 14))
        fog = Image.fromarray((nz * 255).astype('uint8')).resize((W, H), Image.BICUBIC).filter(ImageFilter.GaussianBlur(40))
        fa = np.array(fog).astype('float32')
        self.fog = Image.fromarray(np.stack([np.full_like(fa, 200), np.full_like(fa, 210), np.full_like(fa, 220), fa * 0.22], axis=2).astype('uint8'), 'RGBA')
        r2 = random.Random(self.date.toordinal() + 9)
        self.embers = [(r2.random() * W, r2.random() * H, r2.uniform(30, 120), r2.random() * 6) for _ in range(70)]
        self.spark_cache = {}

    def shake(self, t):
        dx = dy = 0.0
        for t0, k, _, _ in self.impacts:
            age = t - t0
            if 0 <= age < 0.6:
                a = 26 * k * math.exp(-age * 9)
                dx += a * math.sin(age * 71)
                dy += a * math.cos(age * 89)
        return (int(dx), int(dy))

    def flash(self, t):
        f = 0.0
        for t0, k, _, _ in self.impacts:
            age = t - t0
            if 0 <= age < 0.5:
                f = max(f, 0.85 * min(1, k) * math.exp(-age * 15))
        return f

    def impact_layer(self, t):
        ov = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov, 'RGBA')
        acc = self.acc
        for n, (t0, k, kind, (cx, cy)) in enumerate(self.impacts):
            age = t - t0
            if age < 0 or age > 1.3:
                continue
            if age < 0.3 and kind == 'boom':
                for i in range(30):
                    a = i / 30 * 6.2832 + n
                    r0, r1 = (160 + 1500 * age, 260 + 2200 * age)
                    d.line((cx + math.cos(a) * r0, cy + math.sin(a) * r0, cx + math.cos(a) * r1, cy + math.sin(a) * r1), fill=(255, 255, 255, int(150 * (1 - age / 0.3))), width=3 + i % 3 * 2)
            if age < 0.9:
                rr = 80 + 1100 * (1 - math.exp(-age * 5.0))
                al = int(220 * math.exp(-age * 3.2) * min(1, k))
                d.ellipse((cx - rr, cy - rr * 0.55, cx + rr, cy + rr * 0.55), outline=acc + (al,), width=int(14 * (1 - age)) + 2)
                d.ellipse((cx - rr * 0.8, cy - rr * 0.44, cx + rr * 0.8, cy + rr * 0.44), outline=(255, 255, 255, int(al * 0.6)), width=4)
            rng = self.spark_cache.get(n)
            if rng is None:
                r = random.Random(1000 + n)
                rng = [(r.uniform(0, 6.283), r.uniform(450, 1500), r.uniform(0.5, 1.2)) for _ in range(46 if kind == 'boom' else 22)]
                self.spark_cache[n] = rng
            for a, v, life in rng:
                if age > life:
                    continue
                px = cx + math.cos(a) * v * age
                py = cy + math.sin(a) * v * age + 900 * age * age * 0.5
                qx = px - math.cos(a) * v * 0.035
                qy = py - (math.sin(a) * v + 900 * age) * 0.035
                al = int(255 * (1 - age / life))
                d.line((qx, qy, px, py), fill=(255, 230, 170, al), width=4)
                d.ellipse((px - 3, py - 3, px + 3, py + 3), fill=acc + (al,))
        return ov

    def background(self, t, pulse):
        bg = self.theme.bg(t, pulse)
        bg.alpha_composite(self.dark)
        bg.alpha_composite(self.tone)
        fog = ImageChops.offset(self.fog, int(t * 24) % W, 0)
        bg.alpha_composite(fog)
        ov = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        for i in range(3):
            x = 200 + i * 340 + math.sin(t * 0.6 + i * 2) * 140
            al = int(14 + 10 * math.sin(t * 1.3 + i) + 16 * pulse)
            d.polygon([(x - 30, 0), (x + 40, 0), (x + 420, H), (x - 230, H)], fill=(255, 235, 200, max(3, al)))
        for x, y, sp, ph in self.embers:
            yy = (y - t * sp) % H
            xx = x + math.sin(t * 1.5 + ph) * 22
            r = 3 + 2 * math.sin(t * 8 + ph)
            d.ellipse((xx - r, yy - r, xx + r, yy + r), fill=(255, 160 + int(60 * math.sin(t * 5 + ph)), 60, 190))
        bg.alpha_composite(ov)
        return bg

    def slam(self, cv, layer, cx, cy, age, rot=0.0, hold=True):
        if age < 0:
            return
        s = 1 + 1.3 * math.exp(-age * 15)
        put(cv, layer, cx, cy, s, clamp(age / 0.05), rot)

    def frame(self, t):
        pulse = self.beat.pulse(t)
        cv = self.background(t, pulse)
        acc = self.acc
        kind = self.kind
        top_y = 960
        if kind == 'reel' and t < self.slam_t[0]:
            a = ease_out(t / 0.6) * clamp((self.slam_t[0] - 0.1 - t) / 0.25)
            put(cv, self.tpt_plate, W / 2, 860, 1.0 + 0.04 * t, a)
            put(cv, self.T_presents, W / 2, 1090, 1, ease_out((t - 0.3) / 0.5) * clamp((self.slam_t[0] - 0.1 - t) / 0.25))
            put(cv, self.T_presents2, W / 2, 1170, 1, ease_out((t - 0.5) / 0.5) * clamp((self.slam_t[0] - 0.1 - t) / 0.25))
            sx = t / 1.1 * 1600 - 300
            ov = Image.new('RGBA', (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(ov).polygon([(sx, 560), (sx + 80, 560), (sx - 60, 1160), (sx - 140, 1160)], fill=(255, 255, 255, 70))
            cv.alpha_composite(ov)
        for i, t0 in enumerate(self.slam_t):
            end = self.slam_t[i + 1] if i + 1 < len(self.slam_t) else (self.star_t if self.star_t > 0 else self.box_t) - 0.12
            if t0 <= t < end:
                en, fa = self.slams[i]
                age = t - t0
                self.slam(cv, en, W / 2, 860 if kind == 'reel' else 800, age, rot=-1.6 if i % 2 else 1.4)
                put(cv, fa, W / 2, 1090 if kind == 'reel' else 1010, 1, ease_out((age - 0.1) / 0.25))
        if kind == 'reel' and self.star_t <= t < self.box_t - 0.15:
            age = t - self.star_t
            s = 1 + 1.6 * math.exp(-age * 14)
            put(cv, self.T_starring, W / 2, 600, 1, ease_out((age - 0.1) / 0.3))
            put(cv, self.logo_plate, W / 2, 900, s, clamp(age / 0.05))
            put(cv, self.T_genuine, W / 2, 1160, 1, ease_out((age - 0.3) / 0.3))
        if self.box is not None and self.box_t - 0.3 <= t < self.spec_t:
            tb = t - self.box_t
            if t < self.ped_t:
                if tb < 0:
                    p = clamp((tb + 0.3) / 0.3)
                    s = 3.4 - 2.4 * p * p
                    put(cv, self.box, W / 2, 940, s, p, rot=(1 - p) * 14)
                else:
                    put(cv, self.box, W / 2, 940 + 8 * math.sin(t * 2.2), 1 + 0.06 * math.exp(-tb * 8), 1, rot=2 * math.sin(t * 1.4))
                    put(cv, self.T_box_en, W / 2, 1420, 1, ease_out((tb - 0.15) / 0.3))
                    put(cv, self.T_box_fa, W / 2, 1520, 1, ease_out((tb - 0.3) / 0.3))
            else:
                p = ease_out((t - self.ped_t) / 0.5)
                x, y, s = (W / 2 + (790 - W / 2) * p, 940 + (1130 - 940) * p, 1 - 0.45 * p)
                put(cv, self.box, x, y, s, 1.0)
        if self.ped_t <= t < self.spec_t:
            tp = t - self.ped_t
            idx = 0
            for row, (n, y, dx) in enumerate(((5, 1415, 0), (4, 1340, 88))):
                for k in range(n):
                    arr_t = 0.08 * idx
                    p = clamp((tp - arr_t) / 0.5)
                    sx, sy, rot0 = self.brick_start[idx]
                    tx, ty = (W / 2 - (n - 1) * 88 + k * 176 + (0 if row == 0 else 0), y)
                    e = ease_out(p)
                    x = sx + (tx - sx) * e
                    yy = sy + (ty - sy) * e - 90 * math.sin(p * math.pi) * (1 - e)
                    put(cv, self.bricks[idx], x, yy, 1, clamp(p * 3), rot0 * (1 - e))
                    idx += 1
            td = t - self.drop_t
            top_surface = 1300
            py = top_surface - self.prod_h / 2
            if td < -0.45:
                pass
            elif td < 0:
                p = (td + 0.45) / 0.45
                put(cv, self.prod, 430, -300 + (py + 300) * p * p, 1, 1)
            else:
                sq = 1 + 0.08 * math.exp(-td * 9) * math.sin(td * 28)
                put(cv, self.prod, 430, py, sq, 1)
                self.slam(cv, self.code_metal, W / 2, 560, td, rot=0)
                put(cv, self.fa_name, W / 2, 700, 1, ease_out((td - 0.15) / 0.3))
        if self.spec_t <= t < self.fin_t:
            ov = Image.new('RGBA', (W, H), (0, 0, 0, int(170 * clamp((t - self.spec_t) / 0.15))))
            cv.alpha_composite(ov)
            i = min(int((t - self.spec_t) / self.spec_dur), self.nspec - 1)
            age = t - self.spec_t - i * self.spec_dur
            if i < len(self.spec_layers):
                lab, val = self.spec_layers[i]
                put(cv, lab, W / 2, 760, 1, ease_out(age / 0.12))
                self.slam(cv, val, W / 2, 940, age)
                d = ImageDraw.Draw(cv, 'RGBA')
                bw = 700 * ease_out(age / 0.25)
                d.rectangle((W / 2 - bw / 2, 1100, W / 2 + bw / 2, 1110), fill=acc + (255,))
            elif self.country is not None:
                self.slam(cv, self.country, W / 2, 940, age)
        if t >= self.fin_t:
            age = t - self.fin_t
            cv.alpha_composite(Image.new('RGBA', (W, H), (0, 0, 0, int(190 * clamp(age / 0.2)))))
            self.slam(cv, self.T_avail, W / 2, 330 if kind == 'reel' else 420, age)
            put(cv, self.T_avail_fa, W / 2, 440 if kind == 'reel' else 530, 1, ease_out((age - 0.15) / 0.3))
            if kind == 'reel':
                z = 0.9 + 0.1 * ease_out(age / 1.2) + 0.03 * clamp(age / 3.2)
                put(cv, self.poster, W / 2, 1010, z, ease_out((age - 0.1) / 0.3))
                put(cv, self.T_credits, W / 2, 1650, 1, ease_out((age - 0.8) / 0.4))
                put(cv, self.contact, W / 2, 1760, 1, ease_out((age - 0.5) / 0.4))
                put(cv, T.draw_mascot(self.mascot, t, self.beat, self.rl.st, 300), 930, 190, 1, ease_out((age - 0.6) / 0.4))
            else:
                put(cv, self.prod_big, W / 2, 960, 0.9 + 0.1 * ease_out(age / 1.0), ease_out((age - 0.1) / 0.3))
                put(cv, self.T_cta, W / 2, 1450, 1, ease_out((age - 0.5) / 0.3))
                put(cv, self.contact, W / 2, 1600, 0.9, ease_out((age - 0.7) / 0.3))
        cv.alpha_composite(self.impact_layer(t))
        dx, dy = self.shake(t)
        if dx or dy:
            cv = ImageChops.offset(cv, dx, dy)
        fl = self.flash(t)
        if fl > 0.02:
            cv.alpha_composite(Image.new('RGBA', (W, H), (255, 246, 228, int(255 * fl))))
        if t > self.total - 0.35:
            cv.alpha_composite(Image.new('RGBA', (W, H), (0, 0, 0, int(255 * clamp((t - (self.total - 0.35)) / 0.35)))))
        return cv.convert('RGB')

def load_state(path):
    p = Path(path)
    if p.exists():
        return json.loads(p.read_text())
    return dict(used=[], tags=[], audio=[], day=0, ptr={}, last_loc='', log=[])

def pick_loc(d, st, salt=0):
    cur = (d.month, d.day)
    elig = list(LOCS)
    for n, (a, b) in ((k, v) for k, v in T.EVENTS.items() if k in ('yalda', 'newyear')):
        inwin = a <= cur <= b if a <= b else cur >= a or cur <= b
        if inwin:
            elig += [n, n]
    forced = T.FORCED_DAYS.get(cur)
    rng = random.Random(d.toordinal() * 7919 + len(st['used']) * 31 + 7 + salt)
    for _ in range(2):
        cands = []
        for n in [forced] if forced else elig:
            if n == st['last_loc'] and (not forced):
                continue
            for p in range(T.n_palettes(n)):
                for m in MASCOTS:
                    for v in range(len(VARIANTS)):
                        key = f'{n}|{p}|{m}|{v}'
                        if key not in st['used']:
                            cands.append((n, p, m, v, key))
        if cands:
            return rng.choice(cands)
        st['used'] = []
    raise RuntimeError('no candidates')

def pick_tag(d, st, salt=0):
    rng = random.Random(d.toordinal() * 104729 + len(st['tags']) + salt)
    for _ in range(500):
        a, b, c = (rng.randrange(len(TAG_A)), rng.randrange(len(TAG_B)), rng.randrange(len(TAG_C)))
        key = f'{a}-{b}-{c}'
        if key not in st['tags']:
            st['tags'].append(key)
            return [TAG_A[a], TAG_B[b], TAG_C[c]]
    st['tags'] = []
    return pick_tag(d, st, salt)

def pick_audio(d, st, salt=0):
    files = sorted((ROOT / 'mp3').glob('*.mp3'))
    left = [f for f in files if f.name not in st['audio']]
    if not left:
        st['audio'] = []
        left = files
    f = random.Random(d.toordinal() * 131 + len(st['audio']) + salt).choice(left)
    st['audio'].append(f.name)
    return f

def pools_for(prods):
    by = {p.code: p for p in prods}
    pri = [by[c] for c in R.PRIORITY_SEALS if c in by]
    return {'seal': pri + [p for p in prods if p.category == 'seal' and p.code not in R.PRIORITY_SEALS], 'bearing': [p for p in prods if p.category == 'bearing'], 'shock': [p for p in prods if p.category == 'shock'], 'suspension': [p for p in prods if p.category == 'suspension'], 'kaan': [p for p in prods if p.category == 'kaan'], 'afre': [p for p in prods if p.category == 'disc']}

def account_pools(cfg, prods, account):
    import zlib
    sc = json.loads((ROOT / 'schedule.json').read_text(encoding='utf-8'))
    acc = next((x for x in sc['accounts'] if x['name'] == account), None)
    if acc is None:
        raise SystemExit('unknown account ' + account)
    salt = zlib.crc32(account.encode()) % 997
    rule = acc.get('products', 'all')
    if rule == 'all':
        return (pools_for(prods), None, salt)
    slugs = set(rule.get('slugs', []))
    pools = {}
    for p in prods:
        brand = (R.data.record(p.category, p.code).get('brand') or '').upper()
        if R.resolve_slug(cfg, p.category, brand) in slugs:
            pools.setdefault(p.category, []).append(p)
    pools = {k: sorted(v, key=lambda x: x.code) for k, v in pools.items() if v}
    if not pools:
        raise SystemExit('no products for ' + account)
    return (pools, sorted(pools), salt)

def choose_day(cfg, prods, pools, d, st, groups=None, salt=0):
    name, pal, mascot, var, key = pick_loc(d, st, salt)
    groups = groups or [x for x in R.GROUP_ROTATION if pools.get(x)]
    g = groups[st['day'] % len(groups)]
    pool = pools[g]
    idx = st['ptr'].get(g, salt % len(pools[g]))
    prod, sprod = (pool[idx % len(pool)], pool[(idx + 3) % len(pool)])
    tag = pick_tag(d, st, salt)
    music_r, music_s = (pick_audio(d, st, salt), pick_audio(d, st, salt + 77))
    st['used'].append(key)
    st['last_loc'] = name
    st['day'] += 1
    st['ptr'][g] = idx + 1
    return (dict(date=d.isoformat(), loc=name, pal=pal, mascot=mascot, variant=var, group=g, reel_code=prod.code, story_code=sprod.code, tag=[t[0] for t in tag], music_reel=music_r.name, music_story=music_s.name), prod, sprod, tag, music_r, music_s)

def render(film: Film, out: Path, music: Path, fx_names=('bloom', 'vignette', 'grain', 'chroma')):
    out.parent.mkdir(parents=True, exist_ok=True)
    sfx = out.with_suffix('.sfx.wav')
    imp = [(t0, k, kind) for t0, k, kind, _ in film.impacts]
    ris = [(max(0, film.slam_t[0] - 1.2), 1.2)] if film.kind == 'reel' else [(0, 0.35)]
    ris.append((film.drop_t - 0.9, 0.9))
    who = [(film.box_t - 0.45, 0.45), (film.fin_t - 0.4, 0.4)]
    sfx_track(film.total, imp, ris, who, sfx)
    T_ = film.total
    fc = f'[1:a]afade=t=in:d=0.3,afade=t=out:st={T_ - 1.4}:d=1.4,volume=0.55[m];[2:a]volume=1.0[s];[m][s]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.95[a]'
    cmd = ['ffmpeg', '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-', '-i', str(music), '-i', str(sfx), '-filter_complex', fc, '-map', '0:v', '-map', '[a]', '-c:a', 'aac', '-b:a', '160k', '-t', f'{T_:.2f}', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '26', '-maxrate', '5M', '-bufsize', '10M', '-preset', 'veryfast', '-movflags', '+faststart', str(out)]
    pr = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    fx = film.theme.fx
    fx.names = set(fx_names)
    for i in range(int(T_ * FPS)):
        t = i / FPS
        pr.stdin.write(fx.apply(film.frame(t), t, film.beat.pulse(t)))
    pr.stdin.close()
    pr.wait()
    sfx.unlink(missing_ok=True)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--date', default=date.today().isoformat())
    ap.add_argument('--out', default='out')
    ap.add_argument('--state', default=str(STATE_DEFAULT))
    ap.add_argument('--save-state', default='', help='where to write the updated state (default: not written)')
    ap.add_argument('--plan-only', type=int, default=0)
    ap.add_argument('--only', choices=['reel', 'story'], default='')
    ap.add_argument('--sheet', action='store_true')
    ap.add_argument('--account', default='')
    a = ap.parse_args()
    cfg = load_config()
    prods = R.scan_products()
    pools = pools_for(prods)
    groups, salt = (None, 0)
    if a.account:
        pools, groups, salt = account_pools(cfg, prods, a.account)
        if a.state == str(STATE_DEFAULT):
            a.state = str(ROOT / 'state' / (a.account + '.json'))
    st = load_state(a.state)
    start = date.fromisoformat(a.date)
    if a.plan_only:
        plan = []
        for i in range(a.plan_only):
            info, *_ = choose_day(cfg, prods, pools, start + timedelta(days=i), st, groups, salt)
            plan.append(info)
        Path(a.out).mkdir(parents=True, exist_ok=True)
        (Path(a.out) / 'year_plan.json').write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding='utf-8')
        print(f'planned {len(plan)} days; {len(set(((p["loc"], p["pal"], p["mascot"], p["variant"]) for p in plan)))} distinct look combos; {len(set((p["reel_code"] for p in plan)))} distinct reel products')
        return
    d = start
    info, prod, sprod, tag, mr, ms = choose_day(cfg, prods, pools, d, st, groups, salt)
    folder = Path(a.out) / d.isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    theme_r = T.Theme(info['loc'], info['pal'], d.toordinal() * 13 + info['pal'], dict(code=prod.code), d.month)
    theme_s = T.Theme(info['loc'], info['pal'], d.toordinal() * 17 + info['pal'], dict(code=sprod.code), d.month)
    print(f'[{d}] {theme_r.label} | mascot={info["mascot"]} | reel {prod.code} ({info["group"]}) | story {sprod.code} | tag={" / ".join(info["tag"])}')
    if a.sheet:
        film = Film(cfg, prod, theme_r, tag, info['mascot'], T.analyze(mr, 0, 16), d, 'reel', info['variant'])
        times = [0.6, 1.5, 3.9, 5.45, 6.5, 8.0, 9.1, 10.3, film.fin_t + 0.5, film.fin_t + 2.5]
        sheet = Image.new('RGB', (216 * len(times), 384))
        for i, t in enumerate(times):
            sheet.paste(Image.frombytes('RGB', (W, H), film.theme.fx.apply(film.frame(t), t, 0.5)).resize((216, 384)), (i * 216, 0))
        sheet.save(folder / 'sheet.jpg')
        print('sheet saved; reel length', film.total)
        return
    if a.only != 'story':
        film = Film(cfg, prod, theme_r, tag, info['mascot'], T.analyze(mr, 0, 18), d, 'reel', info['variant'])
        render(film, folder / f'{d.isoformat()}_{prod.code}_reel.mp4', mr)
        (folder / 'caption.txt').write_text(R.caption(cfg, film.rl), encoding='utf-8')
        print('reel', round(film.total, 1), 's')
    if a.only != 'reel':
        tag_s = [('NEW ARRIVAL', 'ورود جدید'), ('IN STOCK', 'موجود در انبار')]
        film = Film(cfg, sprod, theme_s, tag_s, info['mascot'], T.analyze(ms, 0, 14), d, 'story', info['variant'])
        render(film, folder / f'{d.isoformat()}_{sprod.code}_story.mp4', ms)
        print('story', round(film.total, 1), 's')
    info['reel_file'] = f'{d.isoformat()}_{prod.code}_reel.mp4'
    info['story_file'] = f'{d.isoformat()}_{sprod.code}_story.mp4'
    if a.only != 'story' or not (folder / 'info.json').exists():
        (folder / 'info.json').write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding='utf-8')
    if a.save_state:
        Path(a.save_state).parent.mkdir(parents=True, exist_ok=True)
        Path(a.save_state).write_text(json.dumps(st, ensure_ascii=False, indent=1))
if __name__ == '__main__':
    main()
