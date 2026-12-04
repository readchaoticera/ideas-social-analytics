#!/usr/bin/env python3
"""Read each TikTok account's public profile for the counts shown on it.

Usage: python3 scripts/collect_tiktok_public.py [--only handle]

No credentials. This fills two gaps Social Blade leaves on TikTok: its upload
total is unreliable, and it does not index very small accounts at all. The
profile page states the video count exactly, and the follower count — exact for
small accounts, rounded to three figures for large ones, the same as the app.

Each reading is merged into the account's series in data/series/tiktok/. The
video count from the profile always wins. The follower and like counts only
fill a day Social Blade has no reading for, so the two sources never fight over
a rounded number.
"""
import argparse
import datetime
import json
import os
import re
import sys
import time
import urllib.request

USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/125.0 Safari/537.36")
FIELDS = {"followers": "followerCount", "posts": "videoCount", "likes": "heartCount"}


def read_profile(handle):
    req = urllib.request.Request("https://www.tiktok.com/@" + handle, headers={
        "User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=40) as resp:
        page = resp.read().decode("utf-8", "replace")
    # The profile embeds the account's own stats first; take the first match of each.
    out = {}
    for ours, theirs in FIELDS.items():
        m = re.search(r'"%s":(\d+)' % theirs, page)
        if m:
            out[ours] = int(m.group(1))
    if "followers" not in out or "posts" not in out:
        raise LookupError("profile page carried no stats (blocked, private or renamed)")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--accounts", default="data/accounts.json")
    ap.add_argument("--out", default="data/series")
    ap.add_argument("--only", action="append", default=[], metavar="handle")
    args = ap.parse_args()

    with open(args.accounts) as fh:
        brands = json.load(fh)["brands"]
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")

    ok, failed = [], []
    for brand in brands:
        for account in brand["accounts"]:
            if account["platform"] != "tiktok":
                continue
            handle = account["handle"]
            if args.only and handle not in args.only:
                continue
            if ok or failed:
                time.sleep(2.0)
            try:
                stats = read_profile(handle)
            except Exception as err:  # one blocked page must not stop the rest
                failed.append((brand["name"], handle, str(err)))
                continue

            path = os.path.join(args.out, "tiktok", handle + ".json")
            record = {"platform": "tiktok", "handle": handle, "query": handle, "daily": {}, "totals": {}}
            if os.path.exists(path):
                with open(path) as fh:
                    record = json.load(fh)
            point = record["daily"].setdefault(today, {})
            point["posts"] = stats["posts"]
            for key in ("followers", "likes"):
                if key in stats:
                    point.setdefault(key, stats[key])
            record["totals"] = dict(record.get("totals") or {}, posts=stats["posts"])
            record["totals"].setdefault("followers", stats["followers"])
            record["public_profile_read_at"] = today
            record["daily"] = dict(sorted(record["daily"].items()))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                json.dump(record, fh, indent=2)
                fh.write("\n")
            ok.append((brand["name"], handle, stats))

    print("## TikTok public profiles — %s\n" % today)
    for brand, handle, stats in ok:
        print("- %s · `@%s` — %s followers, %s videos, %s likes" % (
            brand, handle, format(stats["followers"], ","), format(stats["posts"], ","),
            format(stats.get("likes", 0), ",")))
    for brand, handle, why in failed:
        print("- NOT READ: %s · `@%s` — %s" % (brand, handle, why))
    if not ok:
        sys.exit("No TikTok profile could be read.")


if __name__ == "__main__":
    main()
