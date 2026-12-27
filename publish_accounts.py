import argparse
import datetime
import json
import os
import sys
import time
from zoneinfo import ZoneInfo
import requests

API = "https://backend.composio.dev/api/v3.1/tools/execute/"
RAW = "https://raw.githubusercontent.com/" + os.environ.get("GITHUB_REPOSITORY", "truckparttradingco-spec/truck-social-bot") + "/media/media/"


def find(o, key):
    if isinstance(o, dict):
        if key in o and isinstance(o[key], (str, int)):
            return str(o[key])
        for v in o.values():
            r = find(v, key)
            if r:
                return r
    return None


def run(creds, slug, args):
    r = requests.post(API + slug, headers={"x-api-key": creds["api_key"], "Content-Type": "application/json"},
                      json={"connected_account_id": creds["connected_account_id"], "arguments": args}, timeout=420)
    try:
        j = r.json()
    except Exception:
        j = {"raw": r.text[:300]}
    if r.status_code >= 300 or j.get("successful") is False or j.get("error"):
        raise RuntimeError(slug + " -> " + str(r.status_code) + " " + json.dumps(j, ensure_ascii=False)[:400])
    return j.get("data", j)


def identity(name, creds):
    d = run(creds, "INSTAGRAM_GET_USER_INFO", {"ig_user_id": "me"})
    return find(d, "username"), find(d, "id")


def load_accounts():
    raw = os.environ.get("ACCOUNTS_JSON", "")
    return json.loads(raw) if raw else {}


def cmd_check():
    accs = load_accounts()
    cfg = json.load(open("schedule.json", encoding="utf-8"))
    bad = 0
    for a in cfg["accounts"]:
        n = a["name"]
        c = accs.get(n)
        if not c:
            print("-", n, ": no credentials in ACCOUNTS_JSON")
            continue
        try:
            u, i = identity(n, c)
            ok = (u == n)
            print("OK " if ok else "WRONG", n, "-> connection belongs to:", u)
            bad += 0 if ok else 1
        except Exception as e:
            print("FAIL", n, str(e)[:300])
            bad += 1
    return 1 if bad else 0


def head_ok(url):
    try:
        return requests.head(url, timeout=30, allow_redirects=True).status_code == 200
    except Exception:
        return False


def post(creds, uid, url, kind, caption):
    args = {"ig_user_id": uid, "video_url": url, "media_type": kind}
    if kind == "REELS":
        args["caption"] = caption
        args["share_to_feed"] = True
    c = run(creds, "INSTAGRAM_POST_IG_USER_MEDIA", args)
    cid = find(c, "id")
    if not cid:
        raise RuntimeError("no container id")
    p = run(creds, "INSTAGRAM_POST_IG_USER_MEDIA_PUBLISH", {"ig_user_id": uid, "creation_id": cid, "max_wait_seconds": 240})
    return find(p, "id")


def cmd_publish(day, only, dry):
    accs = load_accounts()
    cfg = json.load(open("schedule.json", encoding="utf-8"))
    if cfg.get("paused"):
        print("paused in schedule.json")
        return 0
    if not day:
        day = datetime.datetime.now(ZoneInfo("Asia/Tehran")).date().isoformat()
    fails = 0
    for a in cfg["accounts"]:
        n = a["name"]
        if only and n not in only:
            continue
        if not only and not a.get("enabled"):
            continue
        base = RAW + n + "/" + day + "/"
        try:
            info = requests.get(base + "info.json", timeout=30)
            if info.status_code != 200:
                print("-", n, ": nothing prepared for", day)
                continue
            info = info.json()
            cap = requests.get(base + "caption.txt", timeout=30).text
            items = []
            for kind, key in (("REELS", "reel_file"), ("STORIES", "story_file")):
                f = info.get(key)
                if f and head_ok(base + f):
                    items.append((kind, f))
            if not items:
                print("-", n, ": no files for", day)
                continue
            creds = accs.get(n)
            if not creds:
                print("::warning::", n, ": no credentials in ACCOUNTS_JSON - skipped")
                continue
            if dry:
                print("[dry-run]", n, [k for k, _ in items])
                continue
            u, uid = identity(n, creds)
            if u != n:
                print("::error::", n, ": the connection belongs to", u, "- NOT posting")
                fails += 1
                continue
            for kind, f in items:
                for attempt in range(3):
                    try:
                        mid = post(creds, uid, base + f, kind, cap)
                        print("published", n, kind, f, mid)
                        break
                    except Exception as e:
                        print("::warning::", n, kind, "attempt", attempt + 1, str(e)[:300])
                        time.sleep(20)
                else:
                    fails += 1
        except Exception as e:
            print("::error::", n, str(e)[:400])
            fails += 1
    return 1 if fails else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["check", "publish"])
    ap.add_argument("--date", default="")
    ap.add_argument("--only", default="")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    only = [x.strip() for x in a.only.split(",") if x.strip()]
    sys.exit(cmd_check() if a.cmd == "check" else cmd_publish(a.date, only, a.dry_run))
