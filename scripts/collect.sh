#!/usr/bin/env bash
# The weekly collection, start to finish: read every account in
# data/accounts.json, then rebuild what the dashboard loads.
#
#   scripts/collect.sh
#
# Social Blade needs SOCIALBLADE_CLIENT_ID and SOCIALBLADE_TOKEN (or SB_CLIENT_ID
# and SB_TOKEN) in the environment; the TikTok profile read needs nothing. Each
# step runs even if the one before it failed, so a Social Blade outage still
# leaves a TikTok reading for the week, and the exit status says if any failed.
cd "$(dirname "$0")/.." || exit 1
status=0
python3 scripts/collect_socialblade.py || status=1
python3 scripts/collect_tiktok_public.py || status=1
python3 scripts/parse_emails.py || status=1
exit $status
