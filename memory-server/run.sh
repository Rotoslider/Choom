#!/bin/bash
# Run script for Choom Memory Server

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Check if venv exists
if [ ! -d "venv" ]; then
    echo "Virtual environment not found. Running setup first..."
    ./setup.sh
fi

# Activate virtual environment
source venv/bin/activate

# Run the server against Choom's canonical long-term memory folder.
#
# macOS note: do NOT default this under ~/Documents. That folder is TCC
# ("Privacy & Security") protected, and a launchd agent has no session to show
# the consent dialog in — open() on a path under it blocks forever, so the
# server hangs at "Waiting for application startup" and never binds :8100.
# ~/Library/Application Support is not TCC-gated, so the agent can use it.
if [ -z "${CHOOM_MEMORY_DATA_DIR:-}" ]; then
    if [ "$(uname -s)" = "Darwin" ]; then
        CHOOM_MEMORY_DATA_DIR="$HOME/Library/Application Support/Choom/ai_Choom_memory"
    else
        CHOOM_MEMORY_DATA_DIR="$HOME/Documents/ai_Choom_memory"
    fi
fi
export CHOOM_MEMORY_DATA_DIR
echo "Starting Choom Memory Server..."
echo "Data folder: $CHOOM_MEMORY_DATA_DIR"
echo ""

# Keep the server up. If Python crashes (2026-12-03: a GPU abort, exit 134, and the
# Chooms' memory calls failed until someone restarted the app), start it again after
# 5 s; the app's memory calls work again as soon as it is back. A clean stop (exit 0)
# or a stop by signal (INT 130, KILL 137, TERM 143) ends the script as before.
# Five quick crashes in a row (each within 60 s of starting) means something is
# really broken, so it stops and leaves the error in the log.
quick_crashes=0
while true; do
    started=$(date +%s)
    python run.py "$@"
    code=$?
    case $code in
        0|130|137|143) exit $code ;;
    esac
    if [ $(( $(date +%s) - started )) -lt 60 ]; then
        quick_crashes=$((quick_crashes + 1))
    else
        quick_crashes=1
    fi
    if [ "$quick_crashes" -ge 5 ]; then
        echo "Memory server crashed $quick_crashes times in a row right after starting (exit $code); not starting it again."
        exit $code
    fi
    echo "Memory server stopped with exit code $code at $(date '+%Y-%m-%d %H:%M:%S'); starting it again in 5 s."
    sleep 5
done
