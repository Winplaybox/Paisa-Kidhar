#!/usr/bin/env bash
# Paisa Kidhar on the Hostinger VPS: self-hosted Postgres + Adminer (DB GUI) + the API, all in Docker, bound to 127.0.0.1.
# Existing sites are not touched. Re-runnable: secrets and data are kept; the API image is rebuilt and migrations are applied once each.
# Needs: DOMAIN (API host). Optional: ADMINER_DOMAIN (DB GUI behind HTTPS + basic auth), BACKUP_AGE_RECIPIENT (age public key),
#        PAISA_BUNDLE (tar.gz with apps/api, supabase/migrations, deploy/vps; default = this checkout).
set -euo pipefail
: "${DOMAIN:?}"
BASE=/opt/paisa-api; DBDIR=/opt/paisa-db; NAME=paisa-api
mkdir -p "$BASE" "$DBDIR"; cd "$BASE"
log(){ printf '\n== %s\n' "$*"; }

log "Docker"
command -v docker >/dev/null || { curl -fsSL https://get.docker.com | sh; }
systemctl enable --now docker >/dev/null 2>&1 || true

log "Source"
rm -rf src && mkdir src
if [ -n "${PAISA_BUNDLE:-}" ] && [ -f "$PAISA_BUNDLE" ]; then tar xzf "$PAISA_BUNDLE" -C src; else cp -r "$(dirname "$0")/../../." src/; fi
for p in apps/api supabase/migrations deploy/vps/db; do [ -d "src/$p" ] || { echo "bundle is missing $p"; exit 1; }; done

log "Database (Postgres 16 + Adminer)"
mkdir -p "$DBDIR/data"; cp src/deploy/vps/db/docker-compose.yml src/deploy/vps/db/backup.sh "$DBDIR/"; chmod +x "$DBDIR/backup.sh"
if [ ! -f "$DBDIR/.env" ]; then
  umask 077
  printf 'POSTGRES_PASSWORD=%s\nPAISA_API_PASSWORD=%s\n' "$(openssl rand -hex 24)" "$(openssl rand -hex 24)" > "$DBDIR/.env"
fi
chmod 600 "$DBDIR/.env"
# shellcheck disable=SC1091
set -a; . "$DBDIR/.env"; set +a
( cd "$DBDIR" && docker compose up -d )
for i in $(seq 1 40); do docker exec paisa-db pg_isready -U postgres -d paisa >/dev/null 2>&1 && break; sleep 2; [ "$i" = 40 ] && { docker logs --tail 40 paisa-db; echo "Postgres did not start"; exit 1; }; done
PSQL="docker exec -i paisa-db psql -U postgres -d paisa -v ON_ERROR_STOP=1"; export PSQL
$PSQL -q < src/deploy/vps/db/00-bootstrap.sql
bash src/deploy/vps/db/migrate.sh src/supabase/migrations
# The password reaches psql over stdin, never via argv.
printf "alter role paisa_api with login password '%s';\n" "$PAISA_API_PASSWORD" | $PSQL -q

log ".env for the API (kept if it already exists, so secrets stay stable across re-runs)"
if [ ! -f .env ]; then
  umask 077
  cat > .env <<ENV
ENVIRONMENT=production
FIREBASE_PROJECT_ID=paisa-kidhar
DATABASE_URL=postgresql://paisa_api:$PAISA_API_PASSWORD@paisa-db:5432/paisa
PLEDGE_TOKEN_SECRET=$(openssl rand -hex 32)
IP_HASH_SALT=$(openssl rand -hex 16)
TRUSTED_PROXY_HOPS=1
PUBLIC_WEB_URL=https://paisa.winplaybox.in
CORS_ORIGINS=https://paisa.winplaybox.in
APP_CHECK_MODE=monitor
PAYMENTS_ENABLED=false
DODO_PAYMENTS_ENVIRONMENT=test_mode
CHECKOUT_RETURN_URL=https://paisa.winplaybox.in/billing/return
ENV
else
  # Upgrade path from the Supabase-era .env: drop dead keys, point at the local database.
  sed -i '/^SUPABASE_/d;/^LEGACY_SUPABASE_/d' .env
  grep -q '^FIREBASE_PROJECT_ID=' .env || echo 'FIREBASE_PROJECT_ID=paisa-kidhar' >> .env
  sed -i "s#^DATABASE_URL=.*#DATABASE_URL=postgresql://paisa_api:$PAISA_API_PASSWORD@paisa-db:5432/paisa#" .env
fi
chmod 600 .env

log "Pick a free local port"
if [ -f port ] && docker ps --format '{{.Names}}' | grep -qx "$NAME"; then PORT=$(cat port)
else PORT=8100; while ss -ltn "sport = :$PORT" | grep -q LISTEN; do PORT=$((PORT+1)); done; fi
echo "$PORT" > port; echo "using 127.0.0.1:$PORT"

log "Build + run"
docker build -t "$NAME" src/apps/api
docker rm -f "$NAME" >/dev/null 2>&1 || true
docker run -d --name "$NAME" --restart unless-stopped --network paisa-net -p "127.0.0.1:$PORT:8000" --env-file .env --memory 512m "$NAME" >/dev/null
for i in $(seq 1 30); do curl -fsS "http://127.0.0.1:$PORT/readyz" >/dev/null 2>&1 && { echo "API healthy (db reachable)"; break; }; sleep 2; [ "$i" = 30 ] && { docker logs --tail 50 "$NAME"; echo "API did not become ready"; exit 1; }; done

log "Cron: nightly backup + 5-minute watchdog (replaces the GitHub Actions backup)"
cp src/deploy/vps/watchdog.sh /usr/local/bin/paisa-watchdog; chmod +x /usr/local/bin/paisa-watchdog
cat > /etc/cron.d/paisa-kidhar <<CRON
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
BACKUP_AGE_RECIPIENT=${BACKUP_AGE_RECIPIENT:-}
23 2 * * * root $DBDIR/backup.sh >> /var/log/paisa-backup.log 2>&1
*/5 * * * * root /usr/local/bin/paisa-watchdog
CRON
chmod 644 /etc/cron.d/paisa-kidhar
[ -z "${BACKUP_AGE_RECIPIENT:-}" ] || command -v age >/dev/null || apt-get install -y -qq age >/dev/null 2>&1 || true
"$DBDIR/backup.sh" || echo "first backup failed (see above)"

log "HTTPS in front of it ($DOMAIN)"
if systemctl is-active --quiet caddy 2>/dev/null; then
  CF=/etc/caddy/Caddyfile; cp "$CF" "$CF.bak.$(date +%s)"
  grep -q "^$DOMAIN" "$CF" || printf '\n%s {\n\treverse_proxy 127.0.0.1:%s\n}\n' "$DOMAIN" "$PORT" >> "$CF"
  caddy validate --config "$CF" && systemctl reload caddy && echo "Caddy: added $DOMAIN"
elif systemctl is-active --quiet nginx 2>/dev/null; then
  SA=/etc/nginx/sites-available/$DOMAIN
  cat > "$SA" <<NG
server {
  listen 80; listen [::]:80; server_name $DOMAIN;
  location / { proxy_pass http://127.0.0.1:$PORT; proxy_set_header Host \$host; proxy_set_header X-Forwarded-For \$remote_addr; proxy_set_header X-Forwarded-Proto \$scheme; }
}
NG
  ln -sf "$SA" /etc/nginx/sites-enabled/$DOMAIN
  nginx -t && systemctl reload nginx
  command -v certbot >/dev/null || apt-get install -y -qq certbot python3-certbot-nginx
  certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos -m support@winplaybox.in --redirect && echo "nginx: HTTPS ready for $DOMAIN"
elif ss -ltn 'sport = :80 or sport = :443' | grep -q LISTEN; then
  echo "Something else already owns ports 80/443 (not Caddy/nginx). Left untouched. Listeners:"; ss -ltnp 'sport = :80 or sport = :443'
  echo "Point that proxy at 127.0.0.1:$PORT for $DOMAIN."
else
  apt-get install -y -qq caddy
  printf '%s {\n\treverse_proxy 127.0.0.1:%s\n}\n' "$DOMAIN" "$PORT" > /etc/caddy/Caddyfile
  systemctl enable --now caddy && systemctl reload caddy && echo "Caddy installed for $DOMAIN"
fi

if [ -n "${ADMINER_DOMAIN:-}" ] && systemctl is-active --quiet caddy 2>/dev/null; then
  log "Adminer behind HTTPS + basic auth ($ADMINER_DOMAIN)"
  CF=/etc/caddy/Caddyfile
  if ! grep -q "^$ADMINER_DOMAIN" "$CF"; then
    AP=$(openssl rand -base64 18 | tr -d '/+=' | cut -c1-20); HASH=$(caddy hash-password --plaintext "$AP")
    printf '\n%s {\n\tbasicauth {\n\t\tadmin %s\n\t}\n\treverse_proxy 127.0.0.1:8081\n}\n' "$ADMINER_DOMAIN" "$HASH" >> "$CF"
    caddy validate --config "$CF" && systemctl reload caddy
    echo "ADMINER LOGIN (shown once): user=admin password=$AP  -> then in Adminer: System=PostgreSQL, Server=paisa-db, user=postgres, password=POSTGRES_PASSWORD from $DBDIR/.env, DB=paisa"
  fi
fi

log "Check"
sleep 5; curl -fsS "https://$DOMAIN/healthz" && echo " <- public HTTPS OK" || echo "Public HTTPS not ready yet (DNS/cert can take a few minutes). Local API is healthy on 127.0.0.1:$PORT."
