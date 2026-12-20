import datetime
import json
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo
import requests

CFG = json.load(open("schedule.json", encoding="utf-8"))
MC = CFG.get("metricool", {})
TZ = MC.get("timezone", "Asia/Tehran")


def load_queue():
    p = Path("queue.json")
    q = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    q.setdefault("scheduled", {})
    q.setdefault("rendered", {})
    return q


def flags_for(d, a):
    doy = d.timetuple().tm_yday
    rn = int(a.get("reel_every_n_days", 1) or 0)
    sn = int(a.get("story_every_n_days", 2) or 0)
    return (rn > 0 and doy % rn == 0), (sn > 0 and doy % sn == 0)


def cmd_plan():
    acc = [a for a in CFG.get("accounts", []) if a.get("enabled")]
    if CFG.get("paused") or not acc or not MC.get("enabled"):
        return
    a = acc[0]
    q = load_queue()
    horizon = int(os.environ.get("DAYS_AHEAD") or MC.get("days_ahead", 14))
    start = datetime.datetime.now(ZoneInfo(TZ)).date() + datetime.timedelta(days=1)
    for i in range(horizon):
        d = start + datetime.timedelta(days=i)
        iso = d.isoformat()
        reel, story = flags_for(d, a)
        have = set(q["scheduled"].get(iso, {}).keys()) | set(q["rendered"].get(iso, []))
        need_reel = reel and "reel" not in have
        need_story = story and "story" not in have
        if need_reel or need_story:
            print(iso, "reel" if need_reel else "-", "story" if need_story else "-")


def cmd_mark():
    q = load_queue()
    for folder in sorted(Path("/tmp/out").iterdir()):
        info = json.loads((folder / "info.json").read_text(encoding="utf-8"))
        kinds = set(q["rendered"].get(folder.name, []))
        if (folder / info["reel_file"]).exists():
            kinds.add("reel")
        if (folder / info["story_file"]).exists():
            kinds.add("story")
        q["rendered"][folder.name] = sorted(kinds)
    Path("queue.json").write_text(json.dumps(q, ensure_ascii=False, indent=1), encoding="utf-8")
    print("marked", len(q["rendered"]), "days as rendered")


def find_id(o):
    if isinstance(o, dict):
        if isinstance(o.get("id"), (str, int)):
            return str(o["id"])
        for v in o.values():
            r = find_id(v)
            if r:
                return r
    return None


def cmd_schedule(base, dry):
    token = os.environ.get("METRICOOL_USER_TOKEN", "")
    uid = os.environ.get("METRICOOL_USER_ID", "")
    if not dry and not (token and uid):
        print("::warning::METRICOOL_USER_TOKEN / METRICOOL_USER_ID secrets missing - files are rendered and waiting; schedule them from chat")
        return 0
    q = load_queue()
    ok = 0
    for folder in sorted(Path("/tmp/out").iterdir()):
        info = json.loads((folder / "info.json").read_text(encoding="utf-8"))
        cap = (folder / "caption.txt").read_text(encoding="utf-8") if (folder / "caption.txt").exists() else ""
        day = folder.name
        for kind, key, tkey in (("reel", "reel_file", "reel_time"), ("story", "story_file", "story_time")):
            f = folder / info[key]
            if not f.exists() or kind in q["scheduled"].get(day, {}):
                continue
            body = {
                "autoPublish": True,
                "draft": False,
                "media": [base + day + "/" + f.name],
                "providers": [{"network": "instagram"}],
                "publicationDate": {"dateTime": day + "T" + MC.get(tkey, "10:30") + ":00", "timezone": TZ},
                "text": cap if kind == "reel" else "",
                "instagramData": {"type": "REEL" if kind == "reel" else "STORY", "showReelOnFeed": True, "isAiGenerated": False},
            }
            if dry:
                print("[dry-run]", day, kind, body["media"][0], body["publicationDate"]["dateTime"])
                continue
            r = requests.post("https://app.metricool.com/api/v2/scheduler/posts", params={"blogId": MC.get("blog_id"), "userId": uid},
                              headers={"X-Mc-Auth": token, "Content-Type": "application/json"}, json=body, timeout=120)
            try:
                j = r.json()
            except Exception:
                j = {"raw": r.text[:300]}
            if r.status_code >= 300:
                print("::warning::schedule failed", day, kind, r.status_code, json.dumps(j, ensure_ascii=False)[:400])
                continue
            q["scheduled"].setdefault(day, {})[kind] = find_id(j) or "ok"
            ok += 1
            print("scheduled", day, kind, q["scheduled"][day][kind])
    Path("queue.json").write_text(json.dumps(q, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    c = sys.argv[1]
    if c == "plan":
        cmd_plan()
    elif c == "mark":
        cmd_mark()
    else:
        sys.exit(cmd_schedule(sys.argv[2], "--dry-run" in sys.argv))
