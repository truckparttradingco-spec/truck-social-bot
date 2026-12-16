from __future__ import annotations
import csv
import json
import re
from functools import lru_cache
from pathlib import Path
from .config import ROOT

def norm(s: str) -> str:
    return re.sub('[^A-Z0-9]', '', str(s).upper())

@lru_cache(maxsize=1)
def load_db() -> dict[str, dict[str, str]]:
    p = ROOT / 'data' / 'products_db.json'
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}

def record(category: str, code: str) -> dict[str, str]:
    db = load_db()
    r = db.get(f'{category}/{norm(code)}')
    if r is None:
        base = re.sub('-\\d+$', '', str(code).upper())
        r = db.get(f'{category}/{norm(base)}', {})
    return r

def load(path: Path | None=None) -> dict[tuple[str, str], dict[str, str]]:
    path = path or ROOT / 'data' / 'products.csv'
    rows: dict[tuple[str, str], dict[str, str]] = {}
    if not path.exists():
        return rows
    with open(path, encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f):
            cat, code = ((r.get('category') or '').strip().lower(), (r.get('code') or '').strip().upper())
            if cat and code:
                rows[cat, code] = {k: (v or '').strip() for k, v in r.items() if k}
    return rows

def fields_for(cfg: dict, category: str, code: str, table: dict | None=None) -> dict[str, str]:
    cat = cfg['categories'].get(category, {})
    defaults = cfg.get('poster', {}).get('defaults', {}) or {}
    fields = {k: v for k, v in defaults.items() if v}
    fields.update(record(category, code))
    row = (table or {}).get((category.lower(), code.upper()), {})
    fields.update({k: v for k, v in row.items() if v})
    fields['code'] = code
    if not fields.get('name_en'):
        fields['name_en'] = cat.get('title', category.title())
    if not fields.get('name_fa'):
        fields['name_fa'] = cat.get('title_fa', '')
    return fields
