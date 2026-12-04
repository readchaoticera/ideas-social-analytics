#!/usr/bin/env python3
"""Turn the per-account series in data/series/ into what the dashboard's brand
tracker draws: Monday-to-Sunday weekly figures for every account of every brand.

Imported by parse_emails.py, which writes the single generated payload; run it
directly to print a summary.

Three rules keep the weekly figures honest:

* A weekly figure is a difference between two readings, so it exists only when
  both ends were actually observed. A week that begins before an account was
  tracked has a follower count but no growth.
* Followers are a net change and can fall. Posts, views and likes are counted
  as the sum of the day-to-day increases, so a deleted post or a removed video
  does not cancel out the ones that were added; a week where the running count
  fell is flagged.
* For accounts the weekly email used to report, the email's follower counts
  fill the weeks it covered, and the collected series carries on from there.
"""
import datetime
import json
import os

PLATFORM_LABELS = {"instagram": "Instagram", "tiktok": "TikTok", "youtube": "YouTube", "facebook": "Facebook"}
PROFILE_URLS = {
    "instagram": "https://www.instagram.com/%s/",
    "tiktok": "https://www.tiktok.com/@%s",
    "youtube": "https://www.youtube.com/@%s",
}
COUNTERS = ("posts", "views", "likes")
# A reading for a week boundary may come from the Sunday itself, the Monday
# morning after it (when the weekly collection runs), or up to two days before.
BOUNDARY = (0, 1, -1, -2)
# Points older than a gap this long belong to an earlier stretch of tracking
# and are not joined to the current one.
MAX_GAP_DAYS = 14


def day(s):
    return datetime.date.fromisoformat(s)


def current_run(daily):
    """The most recent stretch of readings with no gap longer than MAX_GAP_DAYS."""
    dates = sorted(daily)
    keep = dates[-1:]
    for d in reversed(dates[:-1]):
        if (day(keep[0]) - day(d)).days > MAX_GAP_DAYS:
            break
        keep.insert(0, d)
    return {d: daily[d] for d in keep}


def reading(daily, date, key, last=None):
    """(date, value) of the reading that stands for the end of `date`."""
    for off in BOUNDARY:
        d = date + datetime.timedelta(days=off)
        if last and d > last:
            continue
        point = daily.get(d.isoformat())
        if point and point.get(key) is not None:
            return d, point[key]
    return None, None


def gained(daily, key, start, end):
    """Sum of the increases in a running count between two reading dates."""
    values = [daily[d][key] for d in sorted(daily)
              if start <= day(d) <= end and daily[d].get(key) is not None]
    ups = sum(b - a for a, b in zip(values, values[1:]) if b > a)
    fell = sum(a - b for a, b in zip(values, values[1:]) if b < a)
    return ups, fell


def follower_step(daily):
    """Platforms round large public follower counts; report the rounding in use."""
    vals = [p["followers"] for p in daily.values() if p.get("followers")]
    if not vals or max(vals) < 1000:
        return 1
    for step in (100, 10):
        if all(v % step == 0 for v in vals):
            return step
    return 1


def week_of(date):
    monday = date - datetime.timedelta(days=date.weekday())
    sunday = monday + datetime.timedelta(days=6)
    return monday, sunday, "%d/%d-%d/%d" % (monday.month, monday.day, sunday.month, sunday.day)


def collected_weeks(daily, today, after=None):
    """Weekly rows from a daily series; `after` skips weeks already covered."""
    dates = sorted(day(d) for d in daily)
    if not dates:
        return []
    last = dates[-1]
    monday = week_of(dates[0])[0]
    rows = []
    while monday <= min(today, last):
        _, sunday, label = week_of(monday)
        if after and monday <= after:
            monday += datetime.timedelta(days=7)
            continue
        end = min(sunday, today, last)
        before = monday - datetime.timedelta(days=1)
        row = {"week_start": monday.isoformat(), "week_end": sunday.isoformat(), "label": label,
               "in_progress": sunday >= today, "source": "collected", "notes": {}}
        _, row["followers"] = reading(daily, end, "followers", last)
        _, prev = reading(daily, before, "followers", last)
        row["follower_growth"] = (row["followers"] - prev) if None not in (row["followers"], prev) else None
        for key in COUNTERS:
            a, _ = reading(daily, before, key, last)
            b, _ = reading(daily, end, key, last)
            if a is None or b is None or a >= b:
                row[key] = None
                continue
            row[key], fell = gained(daily, key, a, b)
            if fell:
                row["notes"][key] = ("The running %s count fell by %s during this week (content removed "
                                     "or made private); only the increases are counted." % (key, format(fell, ",")))
        rows.append(row)
        monday += datetime.timedelta(days=7)
    return rows


def email_weeks(weeks, row_name):
    """Follower counts the weekly email reported for one platform row."""
    out, prev = [], None
    for w in weeks:
        if w.get("placeholder"):
            continue
        followers = (w["platforms"].get(row_name) or {}).get("followers")
        if followers is None:
            continue
        out.append({
            "week_start": w["week_start"], "week_end": w["week_end"], "label": w["label"],
            "in_progress": False, "source": "email", "notes": {},
            "followers": followers,
            "follower_growth": followers - prev if prev is not None else None,
            "posts": None, "views": None, "likes": None,
        })
        prev = followers
    return out


def build(root="data", reported=None, today=None):
    """`reported` is the list of weeks parsed from the weekly emails, if any."""
    with open(os.path.join(root, "accounts.json")) as fh:
        brands = json.load(fh)["brands"]
    today = today or datetime.date.today()

    latest = None
    out = []
    for brand in brands:
        accounts = []
        for account in brand["accounts"]:
            platform, handle = account["platform"], account["handle"]
            path = os.path.join(root, "series", platform, handle + ".json")
            entry = {
                "platform": platform,
                "platform_label": PLATFORM_LABELS.get(platform, platform),
                "handle": handle,
                # A page with no @handle (a Facebook page known only by its id)
                # carries its own label and link in accounts.json.
                "label": account.get("label") or "@" + handle,
                "url": account.get("url") or PROFILE_URLS.get(platform, "%s") % handle,
                # Social Blade reports page likes for Facebook, not followers.
                "follower_unit": {"youtube": "subscribers", "facebook": "page likes"}.get(platform, "followers"),
                "collected": os.path.exists(path),
                # Why an account has no readings, when that is known.
                "note": account.get("note"),
                "weeks": [],
            }
            history = email_weeks(reported or [], account["email_row"]) if account.get("email_row") else []
            if entry["collected"]:
                with open(path) as fh:
                    record = json.load(fh)
                daily = current_run(record["daily"])
                dates = sorted(daily)
                as_of = day(dates[-1])
                latest = max(latest, as_of) if latest else as_of
                covered = day(history[-1]["week_start"]) if history else None
                fresh = collected_weeks(daily, today, after=covered)
                # Per-account posts, views and likes were never in the email, so
                # take them from the collected series for the weeks it overlaps.
                overlap = {w["week_start"]: w for w in collected_weeks(daily, today)}
                for w in history:
                    extra = overlap.get(w["week_start"])
                    if extra:
                        for key in COUNTERS:
                            w[key] = extra[key]
                        w["notes"] = extra["notes"]
                # Measure the first collected week from the email's last count, so
                # every change on the chart is the difference of two plotted points.
                if history and fresh and fresh[0]["followers"] is not None:
                    fresh[0]["follower_growth"] = fresh[0]["followers"] - history[-1]["followers"]
                history = history + fresh
                latest_point = daily[dates[-1]]
                entry.update({
                    "display_name": record.get("display_name"),
                    "tracked_since": history[0]["week_start"] if history and history[0]["source"] == "email" else dates[0],
                    "collected_since": dates[0],
                    "as_of": dates[-1],
                    "follower_step": follower_step(daily),
                    "current": {k: latest_point.get(k, record.get("totals", {}).get(k))
                                for k in ("followers", "posts", "views", "likes")},
                })
            entry["weeks"] = history
            accounts.append(entry)
        out.append({"key": brand["key"], "name": brand["name"], "accounts": accounts})

    starts = sorted({w["week_start"] for b in out for a in b["accounts"] for w in a["weeks"]})
    weeks = []
    if starts:
        monday, final = day(starts[0]), day(starts[-1])
        while monday <= final:
            _, sunday, label = week_of(monday)
            weeks.append({"week_start": monday.isoformat(), "week_end": sunday.isoformat(), "label": label,
                          "in_progress": sunday >= today})
            monday += datetime.timedelta(days=7)

    return {
        "as_of": latest.isoformat() if latest else None,
        "sources": ["Social Blade", "public TikTok profiles"],
        "weeks": weeks,
        "brands": out,
    }


if __name__ == "__main__":
    reported = []
    if os.path.exists("data/crooked-ideas.json"):
        with open("data/crooked-ideas.json") as fh:
            reported = json.load(fh)["weeks"]
    t = build(reported=reported)
    print("as of %s, %d weeks" % (t["as_of"], len(t["weeks"])))
    for b in t["brands"]:
        for a in b["accounts"]:
            print("\n%s · %s @%s — %d weeks, step %s, current %s" % (
                b["name"], a["platform_label"], a["handle"], len(a["weeks"]),
                a.get("follower_step"), a.get("current")))
            for w in a["weeks"][-6:]:
                print("   %-11s %-9s followers %-6s growth %-6s posts %-5s views %-6s likes %-6s %s%s" % (
                    w["label"], w["source"], w["followers"], w["follower_growth"], w["posts"],
                    w["views"], w["likes"], "(in progress) " if w["in_progress"] else "", " | ".join(w["notes"].values())))
