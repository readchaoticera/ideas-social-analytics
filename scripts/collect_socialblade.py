#!/usr/bin/env python3
"""Fetch public account statistics from Social Blade into data/series/.

Usage: python3 scripts/collect_socialblade.py [--history default|extended|archive]
                                              [--only platform:handle] [--strict]

Credentials come from the environment, never from arguments or files:
SB_CLIENT_ID and SB_TOKEN, or SOCIALBLADE_CLIENT_ID and SOCIALBLADE_TOKEN — the
names the 2028socialtracker cloud environment already defines, so the same
saved credentials serve both projects.

Each call returns the account's current totals and a daily history — 30 days at
the default level, which costs the fewest credits — so one run a week still
yields a daily series, and a missed week heals itself on the next run. Days are
merged into one file per account, so the stored history grows past whatever a
single call returns.

What Social Blade can and cannot say, per platform:

  instagram  followers, posts                 no views or impressions
  tiktok     followers, posts, likes          no views
  youtube    subscribers, posts, views        views are lifetime; weekly is a diff
  facebook   page likes                       no views

Views for Instagram and TikTok exist only inside each account's own analytics.
Nothing public carries them, so this collector leaves them empty, never guessed.
"""
import argparse
import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://matrix.sbapis.com/b/%s/statistics"
USER_AGENT = "ideas-social-analytics-dashboard"

# Social Blade names the same idea differently per platform, and differently
# again between a daily row and the totals block. Map both onto one vocabulary.
DAILY_FIELDS = {
    "instagram": {"followers": "followers", "posts": "media"},
    "tiktok": {"followers": "followers", "posts": "uploads", "likes": "likes"},
    "youtube": {"followers": "subs", "views": "views"},
    "facebook": {"followers": "likes"},
}
# TikTok's total upload count is left out on purpose: Social Blade's figure
# contradicts its own daily readings (444 against a series climbing past 688,
# where TikTok's profile says 721). collect_tiktok_public.py supplies it instead.
TOTAL_FIELDS = {
    "instagram": {"followers": "followers", "posts": "media"},
    "tiktok": {"followers": "followers", "likes": "likes"},
    "youtube": {"followers": "subscribers", "posts": "uploads", "views": "views"},
    "facebook": {"followers": "likes"},
}


class Fatal(Exception):
    """A failure that makes every further call pointless: bad credentials, no credits."""


def fetch(platform, query, history, client_id, token, base=API):
    url = (base % platform) + "?" + urllib.parse.urlencode({"query": query, "history": history})
    req = urllib.request.Request(url, headers={
        "clientid": client_id, "token": token, "User-Agent": USER_AGENT,
    })
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            body = json.load(resp)
    except urllib.error.HTTPError as err:
        try:
            body = json.load(err)
        except Exception:
            body = {"status": {"success": False, "status": err.code, "error": err.reason}}
    status = body.get("status", {})
    if not status.get("success"):
        code = status.get("status")
        message = str(status.get("error") or "request failed")
        if code in (401, 402, 403, 429):
            raise Fatal("Social Blade refused the request (%s): %s" % (code, message))
        raise LookupError("%s (%s)" % (message, code))
    return body


def pick(row, mapping):
    out = {}
    for ours, theirs in mapping.items():
        value = row.get(theirs)
        if isinstance(value, (int, float)):
            out[ours] = value
    return out


def scrub(daily):
    """Drop post counts of 0 from days when the account demonstrably has posts.

    Social Blade fills a daily row's upload count with 0 when it has no reading,
    which would otherwise look like every post vanishing and reappearing.
    """
    if any((point.get("posts") or 0) > 0 for point in daily.values()):
        for point in daily.values():
            if point.get("posts") == 0:
                del point["posts"]


def merge(path, platform, account, body, today):
    """Fold one response into the account's stored series and return the record."""
    record = {"daily": {}}
    if os.path.exists(path):
        with open(path) as fh:
            record = json.load(fh)

    data = body["data"]
    daily = record.setdefault("daily", {})
    for row in data.get("daily", []):
        date = str(row.get("date", ""))[:10]
        if len(date) == 10:
            daily.setdefault(date, {}).update(pick(row, DAILY_FIELDS[platform]))

    # The totals are today's reading. They carry what some daily rows lack —
    # YouTube's rows have no upload count — so record them as today's point.
    totals = pick(data.get("statistics", {}).get("total", {}), TOTAL_FIELDS[platform])
    daily.setdefault(today, {}).update(totals)
    scrub(daily)

    record.update({
        "platform": platform,
        "handle": account["handle"],
        "query": account.get("query", account["handle"]),
        "display_name": data.get("id", {}).get("display_name"),
        "socialblade_id": data.get("id", {}).get("id"),
        "fetched_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "totals": totals,
        "daily": dict(sorted(daily.items())),
    })
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        json.dump(record, fh, indent=2)
        fh.write("\n")
    return record


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--accounts", default="data/accounts.json")
    ap.add_argument("--out", default="data/series")
    ap.add_argument("--history", default="default", choices=["default", "extended", "archive"],
                    help="deeper history costs more credits; default is 30 days")
    ap.add_argument("--only", action="append", default=[], metavar="platform:handle")
    ap.add_argument("--strict", action="store_true", help="exit non-zero if any account fails")
    ap.add_argument("--base-url", default=API, help=argparse.SUPPRESS)
    args = ap.parse_args()

    env = os.environ.get
    client_id = (env("SB_CLIENT_ID") or env("SOCIALBLADE_CLIENT_ID") or "").strip()
    token = (env("SB_TOKEN") or env("SOCIALBLADE_TOKEN") or "").strip()
    if not client_id or not token:
        sys.exit("No Social Blade credentials in the environment: set SB_CLIENT_ID and "
                 "SB_TOKEN, or SOCIALBLADE_CLIENT_ID and SOCIALBLADE_TOKEN.")

    with open(args.accounts) as fh:
        brands = json.load(fh)["brands"]
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")

    rows, failed, credits = [], [], None
    first = True
    for brand in brands:
        for account in brand["accounts"]:
            platform, handle = account["platform"], account["handle"]
            if args.only and ("%s:%s" % (platform, handle)) not in args.only:
                continue
            # An account marked "collect": false is known not to be on Social
            # Blade; asking again every week would only spend credits. Naming it
            # with --only still tries, to check whether that has changed.
            if account.get("collect") is False and not args.only:
                continue
            if platform not in DAILY_FIELDS:
                failed.append((brand["name"], platform, handle, "platform not supported by Social Blade"))
                continue
            if not first:
                time.sleep(1.0)
            first = False
            try:
                body = fetch(platform, account.get("query", handle), args.history,
                             client_id, token, args.base_url)
            except Fatal as err:
                sys.exit(str(err))
            except (LookupError, urllib.error.URLError, ValueError) as err:
                failed.append((brand["name"], platform, handle, str(err)))
                continue
            available = body.get("info", {}).get("credits", {}).get("available")
            if isinstance(available, (int, float)):
                credits = available
            path = os.path.join(args.out, platform, "%s.json" % handle)
            record = merge(path, platform, account, body, today)
            rows.append((brand["name"], platform, handle, record["totals"], len(record["daily"])))

    lines = ["## Social Blade collection — %s" % today, ""]
    if rows:
        lines += ["| Brand | Platform | Account | Followers | Posts | Views | Days stored |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        for brand, platform, handle, totals, days in rows:
            fmt = lambda v: format(v, ",") if isinstance(v, (int, float)) else "—"
            lines.append("| %s | %s | %s | %s | %s | %s | %d |" % (
                brand, platform, handle, fmt(totals.get("followers")),
                fmt(totals.get("posts")), fmt(totals.get("views")), days))
    if failed:
        lines += ["", "**Not collected:**"]
        lines += ["- %s · %s · `%s` — %s" % f for f in failed]
    if credits is not None:
        lines += ["", "Credits remaining: %s" % format(credits, ",")]
    report = "\n".join(lines)
    print(report)

    # A record of the run itself, so what was and was not collected can be read
    # from the repository rather than from a log that scrolls away.
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "last-run-socialblade.json"), "w") as fh:
        json.dump({
            "date": today,
            "history": args.history,
            "collected": [{"brand": b, "platform": p, "handle": h, "totals": t, "days_stored": d}
                          for b, p, h, t, d in rows],
            "failed": [{"brand": b, "platform": p, "handle": h, "reason": r} for b, p, h, r in failed],
            "credits_remaining": credits,
        }, fh, indent=2)
        fh.write("\n")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as fh:
            fh.write(report + "\n")

    if not rows:
        sys.exit("No account could be collected.")
    if failed and args.strict:
        sys.exit(1)


if __name__ == "__main__":
    main()
