#!/bin/sh
# Starts the builder and the web app together. Press Ctrl+C to stop both.
# Use "./scripts/dev.sh --production" for the faster, optimised web app.
cd "$(dirname "$0")/.." || exit 1
for tool in node ffmpeg; do
  command -v "$tool" >/dev/null || { echo "Install $tool first (on a Mac: brew install $tool)."; exit 1; }
done
# Older Python versions can't run the packages that have security fixes.
python=""
for name in python3.15 python3.14 python3.13 python3.12 python3; do
  if "$name" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then python="$name"; break; fi
done
[ -n "$python" ] || { echo "Install Python 3.12 or newer first (on a Mac: brew install python)."; exit 1; }

# Install again whenever the package lists change.
if ! cmp -s requirements.lock .venv/installed.lock; then
  "$python" -m venv --clear .venv && .venv/bin/pip install -q -r requirements.lock \
    && .venv/bin/playwright install chromium-headless-shell && cp requirements.lock .venv/installed.lock || exit 1
fi
if ! cmp -s v0dev-frontend/package-lock.json v0dev-frontend/node_modules/.installed-lock.json; then
  (cd v0dev-frontend && npm ci && cp package-lock.json node_modules/.installed-lock.json) || exit 1
fi

run=dev
if [ "$1" = "--production" ]; then
  (cd v0dev-frontend && npm run build) || exit 1
  run=start
fi
trap 'kill 0' EXIT INT TERM
# Start the builder again if it ever crashes. Finished versions are saved on disk.
(while true; do .venv/bin/python -m src.server.app; echo "The builder stopped. Starting it again."; sleep 2; done) &
cd v0dev-frontend && npm run "$run"
