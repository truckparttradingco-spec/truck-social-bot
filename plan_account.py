import datetime
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

acct, ndays = sys.argv[1], int(sys.argv[2] or 7)
start_arg = sys.argv[3] if len(sys.argv) > 3 else ""
cfg = json.load(open("schedule.json", encoding="utf-8"))
a = next(x for x in cfg["accounts"] if x["name"] == acct)
tz = ZoneInfo(cfg.get("metricool", {}).get("timezone", "Asia/Tehran"))
start = datetime.datetime.now(tz).date() + datetime.timedelta(days=1)
until = Path("state") / (acct + ".until")
if start_arg:
    start = datetime.date.fromisoformat(start_arg)
elif until.exists():
    start = max(start, datetime.date.fromisoformat(until.read_text().strip()) + datetime.timedelta(days=1))
rn = int(a.get("reel_every_n_days", 1) or 0)
sn = int(a.get("story_every_n_days", 2) or 0)
last = start
for i in range(ndays):
    d = start + datetime.timedelta(days=i)
    doy = d.timetuple().tm_yday
    reel = rn > 0 and doy % rn == 0
    story = sn > 0 and doy % sn == 0
    if reel or story:
        print(d.isoformat(), "reel" if reel else "-", "story" if story else "-")
    last = d
Path("/tmp/last.txt").write_text(last.isoformat())
