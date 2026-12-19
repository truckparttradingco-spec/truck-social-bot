import argparse, json, os, sys, time
from pathlib import Path
import requests

API = "https://backend.composio.dev/api/v3.1/tools/execute/"
KEY = os.environ.get("COMPOSIO_API_KEY", "")
ACC = os.environ.get("COMPOSIO_CONNECTED_ACCOUNT_ID", "")
UID = os.environ.get("IG_USER_ID", "29495254166767032")


def find_id(o):
    if isinstance(o, dict):
        if isinstance(o.get("id"), (str, int)):
            return str(o["id"])
        for v in o.values():
            r = find_id(v)
            if r:
                return r
    return None


def run(slug, args):
    r = requests.post(API + slug, headers={"x-api-key": KEY, "Content-Type": "application/json"},
                      json={"connected_account_id": ACC, "arguments": args}, timeout=420)
    try:
        j = r.json()
    except Exception:
        j = {"raw": r.text[:400]}
    if r.status_code >= 300 or j.get("successful") is False or j.get("error"):
        raise RuntimeError(slug + " -> " + str(r.status_code) + " " + json.dumps(j, ensure_ascii=False)[:600])
    return j.get("data", j)


def post(url, kind, caption=""):
    args = {"ig_user_id": UID, "video_url": url, "media_type": kind}
    if kind == "REELS":
        args["caption"] = caption
        args["share_to_feed"] = True
    c = run("INSTAGRAM_POST_IG_USER_MEDIA", args)
    cid = find_id(c)
    if not cid:
        raise RuntimeError("no container id: " + json.dumps(c)[:300])
    p = run("INSTAGRAM_POST_IG_USER_MEDIA_PUBLISH", {"ig_user_id": UID, "creation_id": cid, "max_wait_seconds": 240})
    return find_id(p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--folder", required=True)
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    folder = Path(a.folder)
    info = json.loads((folder / "info.json").read_text(encoding="utf-8"))
    caption = (folder / "caption.txt").read_text(encoding="utf-8")
    items = []
    rf = folder / info["reel_file"]
    if rf.exists():
        items.append(("REELS", rf.name))
    sf = folder / info["story_file"]
    if sf.exists():
        items.append(("STORIES", sf.name))
    if a.dry_run:
        for k, n in items:
            print("[dry-run]", k, a.base_url + n)
        return 0
    if not (KEY and ACC):
        print("::warning::COMPOSIO_API_KEY / COMPOSIO_CONNECTED_ACCOUNT_ID secrets missing - nothing published")
        return 0
    ok = 0
    for kind, name in items:
        for attempt in range(3):
            try:
                mid = post(a.base_url + name, kind, caption)
                print("published", kind, name, mid)
                ok += 1
                break
            except Exception as e:
                print("::warning::attempt", attempt + 1, kind, e)
                time.sleep(20)
        else:
            print("::error::failed", kind, name)
    if ok and any(k == "REELS" for k, _ in items) and ok >= 1:
        (folder / "published.flag").write_text("ok")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
