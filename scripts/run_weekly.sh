#!/usr/bin/env bash
# run_weekly.sh — Weekly CFP Monitor pipeline (macOS / Linux)
#
# Usage:
#   chmod +x scripts/run_weekly.sh
#   ./scripts/run_weekly.sh
#   ./scripts/run_weekly.sh --force          # re-fetch all sources
#   ./scripts/run_weekly.sh --notify         # send Slack/email after scrape
#
# Add to cron (every Monday 07:00):
#   0 7 * * 1 cd /path/to/cfp-monitor && ./scripts/run_weekly.sh >> logs/cron.log 2>&1

set -euo pipefail

# Resolve project root (directory containing this script's parent)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_ROOT"

# Activate virtual environment if present
if [ -d ".venv" ]; then
    # shellcheck disable=SC1091
    source ".venv/bin/activate"
elif [ -d "venv" ]; then
    # shellcheck disable=SC1091
    source "venv/bin/activate"
fi

PYTHON="${PYTHON:-python}"

# Parse args
SCRAPE_ARGS=""
for arg in "$@"; do
    case "$arg" in
        --force)   SCRAPE_ARGS="$SCRAPE_ARGS --force" ;;
        --notify)  SCRAPE_ARGS="$SCRAPE_ARGS --notify" ;;
        --verbose) SCRAPE_ARGS="$SCRAPE_ARGS --verbose" ;;
    esac
done

echo "============================================================"
echo " CFP Monitor — Weekly Run  $(date '+%Y-%m-%d %H:%M:%S')"
echo "============================================================"

echo "[1/4] Scraping..."
# shellcheck disable=SC2086
$PYTHON -m src.main scrape $SCRAPE_ARGS

echo "[2/4] Marking expired records..."
$PYTHON -m src.main expire

echo "[3/4] Exporting CSV + JSON..."
$PYTHON -m src.main export

echo "[4/4] Generating Markdown summary..."
$PYTHON -m src.main summary

echo ""
echo "Done. Outputs written to outputs/"
echo "  → outputs/latest_cfps.csv"
echo "  → outputs/latest_cfps.json"
echo "  → outputs/weekly_summary.md"
