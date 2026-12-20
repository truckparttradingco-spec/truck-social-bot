import datetime
import json
import sys

d = datetime.date.fromisoformat(sys.argv[1])
cfg = json.load(open("schedule.json", encoding="utf-8"))
acc = [a for a in cfg.get("accounts", []) if a.get("enabled")]
paused = bool(cfg.get("paused")) or not acc
a = acc[0] if acc else {}
doy = d.timetuple().tm_yday
rn = int(a.get("reel_every_n_days", 1) or 0)
sn = int(a.get("story_every_n_days", 2) or 0)
reel = rn > 0 and doy % rn == 0
story = sn > 0 and doy % sn == 0
skip = paused or not (reel or story)
print("SKIP=" + ("true" if skip else "false"))
print("DO_REEL=" + ("true" if reel else "false"))
print("DO_STORY=" + ("true" if story else "false"))
print("ACCOUNT=" + str(a.get("name", "")))
if len(acc) > 1:
    print("::warning::more than one account is enabled; this version posts only for the first one (" + str(a.get("name")) + ")", file=sys.stderr)
