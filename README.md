# Crooked Ideas — Social Analytics

An interactive dashboard of Crooked Ideas social performance, built for GitHub Pages.
It has two parts:

- **Brand tracker** — followers, posts and views for every Crooked Ideas brand
  (Crooked Ideas, Anti-Doom Club, Present Tense), read each week from public
  sources with no login to any account.
- **Weekly email report** — the numbers the *Weekly Social Analytics* leadership
  email reported for the main Crooked Ideas accounts from June through November
  2026: posts, impressions, engagements, followers and engagement rate. The email
  has ended, so this part is a closed record.

## What's here

```
index.html               the dashboard (no build step, no framework)
assets/styles.css        brand tokens — colours, type, layout
assets/dashboard.js      hand-rolled SVG charts, tooltips, filters, table, CSV export
assets/data.js           generated — the dataset as window.CI_DATA
assets/fonts/            Archivo (variable, latin subset), SIL OFL 1.1
data/crooked-ideas.json  generated — the canonical dataset
data/manual-weeks.json   weeks entered by hand rather than parsed (see below)
data/demographics.json   monthly audience age and gender, entered by hand (see below)
scripts/parse_emails.py  reads .eml files and writes both generated files
scripts/ingest_email.py  keeps one email's Crooked Ideas section in data/emails/
scripts/gmail-forwarder.gs  Apps Script that forwards the weekly email to GitHub
data/emails/             the stored Crooked Ideas sections, one file per week
data/accounts.json       the accounts tracked, grouped by brand
data/series/             one file per account: its daily readings, whatever the source
scripts/collect.sh       the weekly collection, start to finish
scripts/collect_socialblade.py    reads every account from Social Blade
scripts/collect_tiktok_public.py  reads each TikTok account's public profile
scripts/build_tracker.py  turns the daily readings into weekly figures per account
.github/workflows/       the Action that ingests an email and rebuilds the data
```

Everything is static and self-contained: no CDN, no third-party requests, no
network at runtime. Opening `index.html` from disk works too.

## Published at

**https://readchaoticera.github.io/ideas-social-analytics/**

Pages deploys from this repository's default branch, root folder; `.nojekyll` is
committed so the files are served as-is. A push republishes the site within a
minute or two, though assets are cached for ten minutes — hard-refresh
(Cmd/Ctrl+Shift+R) if an update looks missing.

> **Note:** a Pages site on a public repo is public. These are internal numbers —
> keep the repository private (Pages on a private repo requires GitHub
> Enterprise Cloud) or confirm the figures are fine to publish.

## Updating with a new week

Automatic, once set up (see below): the weekly email arrives, a Gmail script
forwards it to GitHub, an Action stores the Crooked Ideas section and rebuilds
the data, and Pages redeploys. Nothing to do by hand.

To do it manually — or to backfill — point the parser at a folder of `.eml`
files:

```bash
python3 scripts/parse_emails.py ~/path/to/weekly-emails
```

With no argument it rebuilds from `data/emails/`, the sections already stored
here. Either way it rewrites `data/crooked-ideas.json` and `assets/data.js`
(any Python 3, no dependencies). Commit both and the dashboard picks the week
up — charts, tiles, table and CSV all read the same file.

**Whole emails are never committed.** They carry every Crooked brand's numbers;
`scripts/ingest_email.py` keeps only the Crooked Ideas section, in email form so
the same parser reads it. That is what lives in `data/emails/`, which is why the
full dataset can be rebuilt from this repository alone.

## The weekly collection

The weekly email ended after the week of 11/23–11/29/2026. Its replacement reads
public statistics, which needs no login to any of the accounts themselves:

```
scripts/collect.sh
```

That runs three steps and rebuilds what the dashboard loads:

1. `collect_socialblade.py` — follower and post counts (and YouTube views) for
   every account in `data/accounts.json`, with 30 days of daily history per call,
   so a missed week heals on the next run. Needs `SOCIALBLADE_CLIENT_ID` and
   `SOCIALBLADE_TOKEN` in the environment (`SB_CLIENT_ID` / `SB_TOKEN` also work).
   One credit per account per run.
2. `collect_tiktok_public.py` — each TikTok profile's own public page, for its
   exact video count and for accounts too small for Social Blade to index. No
   credentials.
3. `parse_emails.py` — rebuilds `data/crooked-ideas.json` and `assets/data.js`,
   now including the tracker's weekly figures from `build_tracker.py`.

Readings land in `data/series/<platform>/<handle>.json`. Commit `data/` and
`assets/data.js` afterwards and the published dashboard updates.

**Run it on Mondays.** A week's post count is the difference between the reading
at its start and its end, and the TikTok profile read is a single point in time,
so it has to be taken at the week boundary — Sunday, or Monday morning. Follower
counts are less sensitive because Social Blade returns daily history.

The Social Blade credentials live in the Claude Code cloud environment that runs
the collection, not in this repository. The **Collect brand statistics** workflow
does the same job from GitHub Actions if `SB_CLIENT_ID` and `SB_TOKEN` are added
as repository secrets; it is manual-only so it does not fail every week without
them.

To track a new account, add it to `data/accounts.json` under its brand. An
account the weekly email used to report carries `"email_row"`, naming its row in
the email, so its follower history continues from the email's numbers.

What can be read without logging in, and what cannot:

| | Followers | Posts | Views | Engagement |
|---|---|---|---|---|
| Instagram | yes | yes | **no** | **no** |
| TikTok | yes, rounded above 10K | yes | **no** | lifetime likes only |
| YouTube | yes, rounded | yes | yes | no |
| Facebook | page likes | no | no | no |

Instagram and TikTok impressions, reach and engagements exist only inside each
account's own analytics, so those stay empty rather than being estimated. Threads
is not covered at all.

## Automating the weekly email

> The email this section automates has ended; it is kept for the record and for
> reprocessing old weeks.


Three pieces: a Gmail script that forwards the email, a token so it can reach
GitHub, and an Action that does the work.

**1. Create a token.** GitHub → Settings → Developer settings → Personal access
tokens → Fine-grained tokens. Give it access to this repository only, with
**Repository permissions → Contents: Read and write**. Copy the token; set a
calendar reminder for its expiry, since the sync goes quiet when it lapses.

**2. Set up the Gmail script.** At [script.google.com](https://script.google.com),
create a new project and paste in `scripts/gmail-forwarder.gs`. Then:

- Project Settings → Script properties → add `GITHUB_TOKEN` with the token above.
- Check the `CONFIG` block at the top — the repository is already filled in, and
  `query` is the Gmail search that finds the email.
- Run `previewMatches` once. It sends nothing and logs which emails it found,
  so you can confirm the search is right before anything is live. Google will
  ask you to authorise Gmail access on this first run.
- Run `installTrigger` once. That schedules `syncWeeklyAnalytics` daily; it does
  nothing on days with no new email, so the exact hour does not matter.

**3. That's it.** When an email arrives the script posts its subject and plain
text to GitHub, the **Weekly analytics** workflow stores the section, rebuilds
the data and commits, and Pages republishes a few minutes later. The thread gets
the label `Ideas dashboard synced` so it is never sent twice, and re-sending the
same week changes nothing.

### When it breaks

- **The workflow ran and failed** → open it under the repository's Actions tab.
  The ingest step fails loudly rather than committing something wrong: no
  Crooked Ideas section, no week range in the subject, or a section with no
  metrics table. Usually the email's shape changed; the parser is the thing to
  adjust.
- **Nothing happened at all** → run `previewMatches` in Apps Script. Either the
  search missed the email (subjects have varied: "Weekly Social Analytics",
  "Social Weekly Analytics", "Weekly Social Report") or the token expired, which
  shows up as a `401` in the Apps Script execution log.
- **A week needs fixing by hand** → edit its file in `data/emails/`, run
  `python3 scripts/parse_emails.py`, and commit. Or run the workflow manually
  from the Actions tab to rebuild without an email.

The workflow lives on the default branch because `repository_dispatch` only
triggers there. If the default branch is ever renamed, the workflow file has to
move with it.

## Hand-entered weeks

A week with no `.eml` on hand goes in `data/manual-weeks.json`:

```json
{ "week_start": "2026-09-14", "week_end": "2026-09-20", "label": "9/14-9/20",
  "platforms": { "Instagram": { "followers": 17120, "impressions": 1333000 } } }
```

The parser merges it in and derives any totals it can from the platform rows.
Anything not supplied stays `null` and renders as a gap, never as a zero. A
parsed email for the same week always wins, so entries can be left in place
until their email lands.

Entries are **provisional by default** — drawn with a dashed line, hollow markers
and a washed-back fill, labelled in the table and tooltip, and marked
`placeholder` in the CSV. An entry transcribed from a real email should set
`"placeholder": false`; it then renders like any reported week, and a
`"source_note"` explaining where it came from shows on hover in the table and
lands in the JSON. The weeks of 6/15-6/21 and 6/22-6/28 are transcribed this way.

## Adding a month of demographics

Audience age and gender come from each platform's own analytics and are entered
by hand in `data/demographics.json`, newest month appended to `months`:

```json
{ "month": "2026-11", "label": "November 2026",
  "platforms": { "YouTube": { "basis": "views", "window": "last 28 days",
    "source_note": "where this came from",
    "gender": [{ "label": "Female", "value": 15.1 }],
    "age":    [{ "label": "13–17",  "value": 4.3 }] } } }
```

Run `python3 scripts/parse_emails.py` afterwards — it folds the file into the
generated data like everything else. With more than one month stored, a picker
appears in the Audience section header.

Keep each platform's own age bands and category names rather than forcing them
into a shared shape: TikTok reports no 13–17 band and merges everything above
55, and the three disagree on what a gender category is called. `basis` and
`window` are printed on the card, so say what the share is actually of — these
are **not** comparable across platforms (YouTube counts views, TikTok viewers,
Instagram followers). Set `window` to `null` if the export doesn't show one.

## How the numbers are derived

- **Totals come from each email's TOTALS row**, not from summing its platform rows.
  That's how the figures in the weekly deck were produced, so the charts match.
- **Platform rows and TOTALS rarely agree to the digit.** The parser reconciles them
  and records the gap per metric in `checks`. Anything off by more than 5% is
  flagged: a hollow marker on the chart, a note in the tooltip, a greyed cell in
  the table.
- **The week of 7/13–7/19 is the one real problem.** That email repeats the previous
  week's Instagram and TikTok rows, so its platform split is unreliable — its
  totals are fine.
- **Threads and YouTube** report followers only, so they appear just in the follower
  charts. YouTube's first row is the 9/14-9/20 email.
- **Week-over-week changes are computed** from the plotted totals rather than copied
  from the WoW figures printed in the email, which sometimes disagree with the
  email's own totals.
- **Engagement rate** is the rate printed in the email, not a recomputed ratio.
  Placeholder weeks are the exception: no email printed one, so it is computed as
  engagements ÷ impressions wherever both were supplied.

## Brand

Colours and type are set once at the top of `assets/styles.css`:

| Token | Value | Used for |
|---|---|---|
| `--surface` | `#f0eee9` | page + card background |
| `--blue` | `#3b5bf5` | impressions, accents, the inverted follower card |
| `--pink` | `#ff8ac5` | engagements |
| `--green` | `#1e6a45` | posts |
| `--yellow` | `#fce94d` | followers |
| `--series-instagram` / `--series-tiktok` / `--series-threads` / `--series-youtube` | `#3b5bf5` / `#e0489b` / `#2f8f5b` / `#7a5cd6` | platform lines |

The four platform steps are deliberately not the flat brand colours: they're
adjusted so the lines stay distinguishable under colour-vision deficiency and hold
3:1 contrast against the surface. Change them and check that still holds.
