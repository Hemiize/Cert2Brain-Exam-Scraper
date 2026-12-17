#!/usr/bin/env bash
# Upload the study site to the home server. Only files changed since the last
# deploy are sent (the site grows to gigabytes with every exam); --full sends
# everything. HTML is gzipped once on the server for nginx gzip_static.
#
# Usage (Git Bash, from the project folder):
#   bash deploy/deploy-site.sh [site-dir] [--full]
# Host: C2B_HOST (default root@192.168.2.163)
set -euo pipefail

SITE=c2b-site
FULL=0
for a in "$@"; do
    case "$a" in
        --full) FULL=1 ;;
        *) SITE="$a" ;;
    esac
done
HOST="${C2B_HOST:-root@192.168.2.163}"
DEST=/srv/exam-library/site

[ -f "$SITE/index.html" ] || { echo "No site in '$SITE' (build it with: python cert2brain_downloader.py --site)"; exit 1; }
cd "$SITE"

LIST=$(mktemp)
trap 'rm -f "$LIST"' EXIT
if [ "$FULL" = 1 ] || [ ! -f .deployed ]; then
    find . -type f ! -name .deployed -print0 > "$LIST"
else
    find . -type f ! -name .deployed -newer .deployed -print0 > "$LIST"
fi
COUNT=$(tr -cd '\0' < "$LIST" | wc -c)
if [ "$COUNT" = 0 ]; then
    echo "Nothing changed since the last deploy."
    exit 0
fi
BYTES=$(xargs -0 -r du -cb < "$LIST" | tail -1 | cut -f1)
echo "Uploading $COUNT file(s), $((BYTES / 1024 / 1024)) MB, to $HOST:$DEST ..."
STAMP=$(date +%s)

tar --null -T "$LIST" -cf - | ssh "$HOST" "
    set -e
    mkdir -p '$DEST'
    tar -xmf - -C '$DEST' --no-same-owner   # -m: upload time as mtime, so the gzip step sees them
    cd '$DEST'
    # compress new/changed pages once; nginx serves the .gz copy
    find . -name '*.html' -newer .gz-stamp -print0 2>/dev/null | xargs -0 -r gzip -9 -k -f || true
    [ -f .gz-stamp ] || find . -name '*.html' -print0 | xargs -0 -r gzip -9 -k -f
    touch .gz-stamp
    chmod -R a+rX .
    echo \"Server: \$(find . -name '*.html' | wc -l) page(s), \$(du -sh . | cut -f1) in total\"
"
touch -d "@$STAMP" .deployed
echo "Done. Open http://${HOST#*@}:8090/ on a device in the home network."
