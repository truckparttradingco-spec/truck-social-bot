from __future__ import annotations
import argparse
import json
import math
import random
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
import numpy as np
import yaml
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from tsb import catalog, data, poster
from tsb.config import ROOT, load_config
W, H, FPS, DUR = (1080, 1920, 30, 10.0)
OUT = ROOT / 'reels'
PRIORITY_SEALS = ['2TP160', '2TP261', '7TP234', '6TP167', '1TP484', '1TP224', '1TP156', '1TP155', '1TP258', '8TP113']
GROUP_ROTATION = ['seal', 'bearing', 'shock', 'suspension', 'kaan', 'afre']
BOX_BY_SLUG = {'nok': 'NOK', 'kaan_seal': 'KAAN OIL SEALS', 'afre_seal': 'AFRE OIL SEALS', 'afre_disc': 'AFRE DISC', 'bearing': 'HUMMER BEARING', 'shock': 'HUMMER SHOCK ABSORBER (1)', 'wega': 'WEGA SUSPENSION (1)', 'wega_bolt': 'WEGA BOLT', 'abs': 'HUMMER ABS RING', 'adj': 'HUMMER BRAKE ADJUSTER', 'kaan': 'KAAN CALIPER', 'egd': 'EGD FREN', 'china': 'CHINESE TRUCK CALIPER'}
LOGO_BY_SLUG = {'nok': 'NOK', 'kaan_seal': 'KAAN', 'afre_seal': 'AFRE', 'afre_disc': 'AFRE', 'bearing': 'HUMMER', 'shock': 'HUMMER', 'wega': 'WEGA', 'wega_bolt': 'WEGA', 'abs': 'HUMMER', 'adj': 'HUMMER', 'kaan': 'KAAN', 'egd': 'EGD FREN', 'china': 'truck part logo'}
CAT_LABEL = {'seal': ('Oil Seal', 'کاسه نمد'), 'bearing': ('Wheel Bearing', 'بلبرینگ'), 'shock': ('Shock Absorber', 'کمک فنر'), 'suspension': ('Cab Shock Absorber', 'کمک فنر کابین'), 'kaan': ('Brake Caliper Parts', 'قطعات کالیپر'), 'disc': ('Brake Disc', 'دیسک ترمز'), 'abs': ('ABS Ring', 'دورخوان'), 'adj': ('Brake Adjuster', 'جغجغه'), 'bolt': ('Wheel Bolt', 'پیچ چرخ')}
SPEC_ROWS = [('Inner Ø', ('inner_diameter', 'inner')), ('Outer Ø', ('outer_diameter', 'outer', 'diameter')), ('Width', ('height', 'width')), ('Fitting', ('fitting_position', 'application')), ('Vehicles', ('vehicles',)), ('OE No.', ('oe', 'for_oe_number')), ('Weight', ('weight',)), ('Origin', ('country',)), ('Carton', ('carton_qty',))]

def ease_out(p):
    p = min(max(p, 0.0), 1.0)
    return 1 - (1 - p) ** 3

def ease_back(p):
    p = min(max(p, 0.0), 1.0)
    c1, c3 = (1.4, 2.4)
    return 1 + c3 * (p - 1) ** 3 + c1 * (p - 1) ** 2

def clamp(x):
    return min(max(x, 0.0), 1.0)

def font(style, size):
    return poster.get_font(style, size)

def text_layer(text, style, size, fill, stroke=0, stroke_fill=(0, 0, 0, 255), max_w=None):
    text = str(text)
    fa = poster._has_persian(text)
    st = 'fa' if fa else style
    if fa:
        text = poster._shape_fa(text)
    f = font(st, size)
    while max_w and f.getlength(text) > max_w and (size > 18):
        size -= 2
        f = font(st, size)
    bb = f.getbbox(text, stroke_width=stroke)
    pad = 6
    img = Image.new('RGBA', (bb[2] - bb[0] + pad * 2, bb[3] - bb[1] + pad * 2), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((pad - bb[0], pad - bb[1]), text, font=f, fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)
    return img

def rounded(size, radius, fill, outline=None, width=0):
    img = Image.new('RGBA', size, (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=fill, outline=outline, width=width)
    return img

def fit(img, box_w, box_h):
    s = min(box_w / img.width, box_h / img.height)
    return img.resize((max(1, int(img.width * s)), max(1, int(img.height * s))), Image.LANCZOS)

def shadowed(img, blur=18, offset=(0, 14), opacity=110):
    pad = blur * 3
    out = Image.new('RGBA', (img.width + pad * 2, img.height + pad * 2), (0, 0, 0, 0))
    sh = Image.new('RGBA', img.size, (0, 0, 0, opacity))
    sh.putalpha(Image.eval(img.getchannel('A'), lambda a: a * opacity // 255))
    out.paste(sh, (pad + offset[0], pad + offset[1]))
    out = out.filter(ImageFilter.GaussianBlur(blur))
    out.alpha_composite(img, (pad, pad))
    return out

def put(canvas, layer, cx, cy, scale=1.0, alpha=1.0, rot=0.0):
    if alpha <= 0.003 or scale <= 0.01:
        return
    img = layer
    if abs(scale - 1) > 0.002:
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.BILINEAR)
    if rot:
        img = img.rotate(rot, resample=Image.BILINEAR, expand=True)
    if alpha < 0.995:
        img = img.copy()
        a = img.getchannel('A').point(lambda v: int(v * alpha))
        img.putalpha(a)
    canvas.alpha_composite(img, (int(cx - img.width / 2), int(cy - img.height / 2)))

def load_aliases():
    extra = yaml.safe_load((ROOT / 'plan_config.yaml').read_text(encoding='utf-8'))
    return extra.get('folders', {})

def scan_products():
    aliases = load_aliases()
    items = []
    for p in catalog.scan(ROOT / 'products'):
        items.append(catalog.Product(aliases.get(p.category, p.category), p.code, p.path))
    return items

def resolve_slug(cfg, category, brand):
    t = cfg['templates'].get(category)
    if isinstance(t, str):
        return t
    if isinstance(t, dict):
        b = (brand or '').upper()
        for k, v in t.items():
            if k.upper() == b:
                return v
        return next(iter(t.values()))
    return None

def asset(folder, name):
    p = ROOT / folder / f'{name}.png'
    return Image.open(p).convert('RGBA') if p.exists() else None

def specs_for(f):
    rows = []
    for label, keys in SPEC_ROWS:
        for k in keys:
            v = str(f.get(k, '')).strip()
            if v and v != '-':
                rows.append((label, v))
                break
    return rows[:5]

class Reel:

    def __init__(self, cfg, prod, style_idx, style=None):
        self.cfg, self.prod = (cfg, prod)
        self.st = style
        self.cat = prod.category
        self.code = prod.code
        rec = data.record(self.cat, self.code)
        self.fields = data.fields_for(cfg, self.cat, self.code)
        self.brand = (rec.get('brand') or '').upper()
        self.slug = resolve_slug(cfg, self.cat, self.brand)
        self.bg = None
        self.build_layers()

    def build_layers(self):
        st, f = (self.st, self.fields)
        acc = st['accent'] + (255,)
        txt = st['text'] + (255,)
        sub = st['sub'] + (255,)
        L = {}
        prod_img = Image.open(self.prod.path).convert('RGBA')
        prod_img = prod_img.resize((prod_img.width * 2, prod_img.height * 2), Image.LANCZOS).filter(ImageFilter.UnsharpMask(2, 80, 2))
        box_img = asset('BOX', BOX_BY_SLUG.get(self.slug, ''))
        logo_img = asset('LOGO', LOGO_BY_SLUG.get(self.slug, 'truck part logo')) or asset('LOGO', 'truck part logo')
        tpt = asset('LOGO', 'truck part logo')

        def plate(img, w, h, pad=26, radius=34):
            pl = rounded((w, h), radius, st['plate'])
            inner = fit(img, w - pad * 2, h - pad * 2)
            pl.alpha_composite(inner, ((w - inner.width) // 2, (h - inner.height) // 2))
            return shadowed(pl, blur=16, opacity=120)
        L['brand_logo'] = plate(logo_img, 620, 250)
        L['tpt'] = plate(tpt, 330, 120, pad=14, radius=26)
        L['prod_big'] = shadowed(fit(prod_img, 600, 600), blur=22, opacity=90)
        L['prod_panel'] = plate(prod_img, 880, 560, pad=24)
        if box_img is not None:
            L['box_panel'] = plate(box_img, 880, 560, pad=24)
        cat_en, cat_fa = CAT_LABEL.get(self.cat, (f.get('name_en', ''), f.get('name_fa', '')))
        L['code'] = text_layer(self.code, 'bold', 190, txt, stroke=0, max_w=980)
        L['cat_en'] = text_layer(cat_en.upper(), 'cond', 54, acc, max_w=980)
        L['name_fa'] = text_layer(f.get('name_fa') or cat_fa, 'fa', 64, txt, max_w=980)
        L['name_en'] = text_layer(f.get('name_en', ''), 'bold', 50, sub, max_w=980)
        L['cap_box_en'] = text_layer('ORIGINAL BOX', 'cond', 52, acc)
        L['cap_box_fa'] = text_layer('جعبه اصلی', 'fa', 52, txt)
        L['cap_prod_en'] = text_layer('THE PRODUCT', 'cond', 52, acc)
        L['cap_prod_fa'] = text_layer('خود کالا', 'fa', 52, txt)
        L['spec_title'] = text_layer('SPECIFICATIONS', 'cond', 78, acc)
        L['spec_title_fa'] = text_layer('مشخصات فنی', 'fa', 62, txt)
        rows = specs_for(f)
        L['rows'] = []
        for i, (lab, val) in enumerate(rows):
            row = rounded((940, 150), 30, (0, 0, 0, 110) if st['text'][0] > 128 else (255, 255, 255, 220), outline=st['accent'] + (255,), width=3)
            row.alpha_composite(text_layer(lab.upper(), 'cond', 46, sub), (36, 46))
            v = text_layer(val, 'bold', 64, txt, max_w=560)
            row.alpha_composite(v, (940 - 36 - v.width, (150 - v.height) // 2))
            L['rows'].append(row)
        slug = self.slug
        try:
            pst = poster.render_poster(slug, self.prod.path, {**f, 'code': self.code}).convert('RGBA')
            ph = 1240
            pst = pst.resize((int(pst.width * ph / pst.height), ph), Image.LANCZOS)
            L['poster'] = shadowed(pst, blur=24, opacity=150)
        except Exception as e:
            print('poster fallback:', e)
            L['poster'] = L['prod_panel']
        b = self.cfg['brand']
        bar = rounded((980, 250), 40, (0, 0, 0, 175) if st['text'][0] > 128 else (255, 255, 255, 235))
        bar.alpha_composite(text_layer(b['website'], 'bold', 52, acc if st['text'][0] > 128 else (0, 60, 140, 255)), (40, 28))
        bar.alpha_composite(text_layer('Tel  ' + str(b.get('phone', '')), 'bold', 44, txt), (40, 105))
        bar.alpha_composite(text_layer('WhatsApp  ' + str(b.get('whatsapp', '')), 'bold', 44, txt), (40, 165))
        L['contact'] = shadowed(bar, blur=12, opacity=100)
        L['insta'] = text_layer(b.get('instagram', ''), 'bold', 48, acc)
        L['cta'] = text_layer('درخواست قیمت و موجودی', 'fa', 60, txt)
        L['country'] = None
        ctry = f.get('country', '')
        if ctry:
            badge = rounded((640, 96), 48, st['accent'] + (255,))
            fg = (20, 20, 20, 255) if sum(st['accent']) > 380 else (255, 255, 255, 255)
            t = text_layer(f'MADE IN {ctry.upper()}', 'bold', 48, fg)
            badge.alpha_composite(t, ((640 - t.width) // 2, (96 - t.height) // 2))
            L['country'] = badge
        self.L = L

def caption(cfg, reel: Reel):
    f, b = (reel.fields, cfg['brand'])
    cat_en, cat_fa = CAT_LABEL.get(reel.cat, (f.get('name_en', ''), ''))
    nm = f.get('name_fa') or f.get('name_en', '')
    lines = [f'{cat_fa} {reel.code} | {nm}', f"{f.get('name_en', '')} — {reel.brand}", '']
    for lab, val in specs_for(f):
        lines.append(f'• {lab}: {val}')
    lines += ['', '📞 ' + str(b.get('phone', '')) + '   |   واتساپ: ' + str(b.get('whatsapp', '')), '🌐 ' + str(b['website']), str(b.get('instagram', '')), '', 'برای استعلام قیمت و موجودی، کد قطعه را برایمان بفرستید.', '', f'#{reel.code} #truckparts #قطعات_کامیون #{reel.brand} #TruckPartTrading']
    return '\n'.join(lines)
