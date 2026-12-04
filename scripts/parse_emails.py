#!/usr/bin/env python3
"""Extract the Crooked Ideas weekly numbers from the Weekly Social Analytics emails.

Usage: python3 scripts/parse_emails.py [dir-of-.eml-files] [out.json]

Defaults to data/emails, the Crooked Ideas sections kept in this repository by
scripts/ingest_email.py. Point it at a folder of full .eml files to parse those
instead — it reads either.

Writes the canonical JSON (default data/crooked-ideas.json) and a sibling
assets/data.js that assigns the same payload to window.CI_DATA, so the dashboard
works from file:// as well as from GitHub Pages.

Each email carries one "Crooked Ideas" section: a post count plus a per-platform
table (Instagram / Threads / TikTok) and a TOTALS row. The plain-text part of the
email is used; blank-line-separated tokens are walked row by row.
"""
import email
import glob
import json
import os
import re
import sys
from email import policy

import build_tracker

# Every platform label that can head a row, so a new one (YouTube arrived in the
# 9/14-9/20 email) starts its own row instead of spilling into the one above.
PLATFORMS = ["Instagram", "Threads", "TikTok", "YouTube", "Twitter", "Facebook", "Bluesky", "TOTALS"]
TRACKED = ["Instagram", "Threads", "TikTok", "YouTube"]
METRICS = ["followers", "impressions", "engagements", "engagement_rate"]


def body_text(path):
    msg = email.message_from_file(open(path, encoding="utf-8", errors="replace"), policy=policy.default)
    part = msg.get_body(preferencelist=("plain",))
    return msg["subject"], part.get_content()


def num(tok):
    """'16,360' -> 16360 ; '7.5%' -> 7.5 ; '—' -> None"""
    tok = tok.strip()
    if tok in ("—", "-", "–", ""):
        return None
    if tok.endswith("%"):
        return float(tok[:-1].replace(",", "") or 0)
    tok = tok.replace(",", "")
    return int(tok) if re.fullmatch(r"-?\d+", tok) else None


def section(text, heading="Crooked Ideas"):
    m = re.search(r"^%s\s*$" % re.escape(heading), text, re.M)
    if not m:
        raise ValueError("no %s section" % heading)
    rest = text[m.end():]
    end = re.search(r"^Top 3 Posts", rest, re.M)
    return rest[: end.start()] if end else rest


def parse_table(seg):
    lines = [l.strip() for l in seg.splitlines() if l.strip()]
    try:
        start = lines.index("Engagement Rate")
    except ValueError:
        raise ValueError("no table header")
    rows, current = {}, None
    for tok in lines[start + 1:]:
        if tok in PLATFORMS:
            current = tok
            rows[current] = {"values": [], "wow": []}
            continue
        if current is None:
            continue
        # A cell is usually a value on one line and its "(+623 WoW)" note on the
        # next, but some weeks put both on one line — the 10/5-10/11 TOTALS row
        # reads "31,779 (+623 WoW)". Split those rather than losing the value.
        value, note = tok, None
        if tok.startswith("("):
            value, note = None, tok
        elif "(" in tok:
            value, note = tok.split("(", 1)
            note = "(" + note

        if value is not None:
            rows[current]["values"].append(num(value))
        if note:
            while len(rows[current]["wow"]) < len(rows[current]["values"]) - 1:
                rows[current]["wow"].append(None)
            rows[current]["wow"].append(note.strip("()").replace(" WoW", "").replace(" Wow", ""))
    out = {}
    for name, row in rows.items():
        vals = row["values"][:4]
        vals += [None] * (4 - len(vals))
        out[name] = dict(zip(METRICS, vals))
    return out


def week_dates(subject, year=2026):
    m = re.search(r"(\d{1,2})/(\d{1,2})\s*[-–]\s*(\d{1,2})/(\d{1,2})", subject)
    if not m:
        raise ValueError("no week range (like 9/21-9/27) in subject: %r" % subject)
    sm, sd, em, ed = (int(x) for x in m.groups())
    # A week that straddles New Year ends in the next year: 12/28-1/3.
    end_year = year + 1 if em < sm else year
    return (
        "%d-%02d-%02d" % (year, sm, sd),
        "%d-%02d-%02d" % (end_year, em, ed),
        "%d/%d-%d/%d" % (sm, sd, em, ed),
    )


def reconcile(week):
    """Compare the per-platform rows against the TOTALS row the email reports.

    The emails are hand-assembled, so the two rarely agree to the digit. Small
    gaps are noise; a large one means the platform rows are stale (the 7/13-7/19
    email, for one, repeats the previous week's Instagram and TikTok numbers).
    """
    checks, suspect = {}, False
    for metric in ("followers", "impressions", "engagements"):
        reported = week["totals"].get(metric)
        if reported in (None, 0):
            continue
        total = sum(v[metric] or 0 for v in week["platforms"].values())
        pct = (total - reported) / reported * 100
        checks[metric] = {"platform_sum": total, "reported": reported, "diff_pct": round(pct, 1)}
        if abs(pct) > 5:
            suspect = True
    return checks, suspect


def demographics(dest):
    """Monthly audience demographics, kept in their own hand-maintained file."""
    path = os.path.join(os.path.dirname(os.path.abspath(dest)), "demographics.json")
    if not os.path.exists(path):
        return []
    with open(path) as fh:
        months = json.load(fh).get("months", [])
    months.sort(key=lambda m: m["month"])
    return months


def manual_weeks(dest):
    """Load hand-entered weeks that sit alongside the parsed ones."""
    path = os.path.join(os.path.dirname(os.path.abspath(dest)), "manual-weeks.json")
    if not os.path.exists(path):
        return []
    with open(path) as fh:
        raw = json.load(fh)
    weeks = []
    for w in raw.get("weeks", []):
        week = dict(w)
        # Provisional unless the entry explicitly says it was transcribed from a
        # real email — an omitted flag should never pass guesswork off as reported.
        week["placeholder"] = bool(w.get("placeholder", True))
        week.setdefault("source_note", None)
        week.setdefault("posts", None)
        platforms = week.setdefault("platforms", {})
        for name in TRACKED:
            row = platforms.setdefault(name, {})
            for metric in METRICS:
                row.setdefault(metric, None)
        # Derive whatever totals the supplied platform rows support; a metric no
        # platform reports stays None rather than becoming a misleading zero.
        # No email printed an engagement rate for these weeks, so compute it
        # wherever both sides of the ratio were supplied.
        for row in platforms.values():
            if row["engagement_rate"] is None and row["impressions"] and row["engagements"]:
                row["engagement_rate"] = round(row["engagements"] / row["impressions"] * 100, 1)
        # A metric written as an explicit null in the entry's totals is a
        # known-unknown: leave it blank. Only an absent key gets derived, since
        # summing platform rows that are missing an account would read as a
        # drop rather than as a gap.
        totals = dict(week.get("totals") or {})
        for metric in ("followers", "impressions", "engagements"):
            if metric not in totals:
                vals = [platforms[n][metric] for n in platforms if platforms[n][metric] is not None]
                totals[metric] = sum(vals) if vals else None
        if totals.get("engagement_rate") is None and totals["impressions"] and totals["engagements"]:
            totals["engagement_rate"] = round(totals["engagements"] / totals["impressions"] * 100, 1)
        week["totals"] = totals
        week["checks"], week["platform_rows_suspect"] = reconcile(week)
        weeks.append(week)
    return weeks


def main(src, dest):
    weeks = []
    for path in glob.glob(os.path.join(src, "*.eml")):
        subject, text = body_text(path)
        seg = section(text)
        start, end, label = week_dates(subject)
        posts = re.search(r"published\s+([\d,]+)\s+posts", seg)
        table = parse_table(seg)
        weeks.append(
            {
                "week_start": start,
                "week_end": end,
                "label": label,
                "posts": int(posts.group(1).replace(",", "")) if posts else None,
                "totals": table.get("TOTALS", {}),
                # Always emit every tracked platform, so a week predating an
                # account still has the key, with nulls rather than a gap.
                "platforms": {
                    p: table.get(p, dict.fromkeys(METRICS)) for p in TRACKED
                },
                "source_email": os.path.basename(path),
            }
        )
        weeks[-1]["checks"], weeks[-1]["platform_rows_suspect"] = reconcile(weeks[-1])
        weeks[-1]["placeholder"] = False
    reported = {w["label"] for w in weeks}
    extra = [w for w in manual_weeks(dest) if w["label"] not in reported]
    weeks.extend(extra)
    weeks.sort(key=lambda w: w["week_start"])
    payload = {
        "brand": "Crooked Ideas",
        "source": "Crooked Media Weekly Social Analytics emails",
        "generated_from": len(weeks) - len(extra),
        "manual_weeks": len(extra),
        "placeholder_weeks": sum(1 for w in extra if w["placeholder"]),
        "weeks": weeks,
        "demographics": demographics(dest),
        # Every brand's accounts, from the collected series in data/series/.
        "tracker": build_tracker.build(os.path.dirname(os.path.abspath(dest)), reported=weeks),
    }
    with open(dest, "w") as fh:
        json.dump(payload, fh, indent=2)
        fh.write("\n")
    js = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(dest))), "assets", "data.js")
    if os.path.isdir(os.path.dirname(js)):
        with open(js, "w") as fh:
            fh.write("// Generated by scripts/parse_emails.py - do not edit by hand.\n")
            fh.write("window.CI_DATA = " + json.dumps(payload, indent=2) + ";\n")
        print("wrote %s" % js)
    print("wrote %s (%d parsed from email, %d hand-entered, %d of those placeholder, "
          "%d month(s) of demographics)"
          % (dest, len(weeks) - len(extra), len(extra),
             sum(1 for w in extra if w["placeholder"]), len(payload["demographics"])))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "data/emails",
         sys.argv[2] if len(sys.argv) > 2 else "data/crooked-ideas.json")
