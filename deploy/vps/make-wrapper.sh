#!/usr/bin/env bash
# Builds a single self-extracting installer you can paste into the Hostinger web console:
#   DOMAIN=paisa-api.winplaybox.in [ADMINER_DOMAIN=...] bash deploy/vps/make-wrapper.sh > paisa-install.sh
# The bundle holds no secrets (they are generated on the VPS).
set -euo pipefail
cd "$(dirname "$0")/../.."
B64=$(tar czf - --exclude='__pycache__' --exclude='.pytest_cache' --exclude='.venv' --exclude='.env' apps/api supabase/migrations deploy/vps | base64 -w0)
cat <<WRAP
#!/usr/bin/env bash
set -euo pipefail
export DOMAIN="${DOMAIN:-paisa-api.winplaybox.in}" ADMINER_DOMAIN="${ADMINER_DOMAIN:-}" BACKUP_AGE_RECIPIENT="${BACKUP_AGE_RECIPIENT:-}"
T=\$(mktemp -d); echo "$B64" | base64 -d > "\$T/b.tgz"; export PAISA_BUNDLE="\$T/b.tgz"
mkdir -p "\$T/x" && tar xzf "\$T/b.tgz" -C "\$T/x" && bash "\$T/x/deploy/vps/install.sh"
WRAP
