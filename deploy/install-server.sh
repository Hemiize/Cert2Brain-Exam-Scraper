#!/usr/bin/env bash
# One-time (idempotent) setup on the home server: nginx site for the exam
# library, home network only, port 8090, no sign-in.
# Run from the PC:  ssh root@192.168.2.163 'bash -s' < deploy/install-server.sh
set -euo pipefail

PORT="${PORT:-8090}"
ROOT=/srv/exam-library/site

mkdir -p "$ROOT"
chmod 755 /srv/exam-library "$ROOT"

cat > /etc/nginx/sites-available/exam-library <<EOF
# Exam library (cert2brain study site): home network only, static files.
# Deployed from C:\\Claude\\cert2brain-scraper with deploy/deploy-site.sh.
server {
    listen ${PORT};                  # IPv4 only, like the other sites here
    server_name _;

    allow 192.168.2.0/24;
    allow 127.0.0.1;
    deny all;

    root ${ROOT};
    index index.html;
    access_log off;
    gzip_static on;                  # .html.gz written by the deploy script

    add_header X-Robots-Tag "noindex, nofollow" always;
    add_header Referrer-Policy "no-referrer" always;
    add_header X-Content-Type-Options "nosniff" always;

    location ~* \.html\$ {
        add_header Cache-Control "no-cache" always;
        add_header X-Robots-Tag "noindex, nofollow" always;
        add_header Referrer-Policy "no-referrer" always;
        add_header X-Content-Type-Options "nosniff" always;
        try_files \$uri =404;
    }
    location ~* \.webmanifest\$ {
        types { application/manifest+json webmanifest; }
        add_header Cache-Control "no-cache" always;
        try_files \$uri =404;
    }
    location ~* \.png\$ {
        expires 7d;
        try_files \$uri =404;
    }
    location ~ /\. { deny all; }     # .deployed and other dot files
    location / {
        try_files \$uri \$uri/ =404;
    }
}
EOF

ln -sfn /etc/nginx/sites-available/exam-library /etc/nginx/sites-enabled/exam-library
nginx -t
systemctl reload nginx
echo "exam-library: listening on port ${PORT}, root ${ROOT}"
