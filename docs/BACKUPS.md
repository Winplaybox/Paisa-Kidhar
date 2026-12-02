# Paisa Kidhar database backups

Postgres runs on the Hostinger VPS (`/opt/paisa-db`). `deploy/vps/install.sh` installs `/etc/cron.d/paisa-kidhar`:

| When | What |
|---|---|
| 02:23 daily | `/opt/paisa-db/backup.sh`: `pg_dump` of the `paisa` schema to `/opt/paisa-db/backups/paisa-<UTC time>.dump` (custom format, mode 600). Keeps the newest 14. Log: `/var/log/paisa-backup.log`. |
| every 5 min | `paisa-watchdog`: if `/readyz` fails twice, restarts the DB and API containers. Log: `journalctl -t paisa-watchdog`. |

**Encryption (optional).** Re-run the installer with `BACKUP_AGE_RECIPIENT=age1...` (public key from `age-keygen`; keep the private key offline) and dumps are written as `.dump.age`.

**Off-box copy.** A backup on the same VPS does not survive losing the VPS. Take a Hostinger VPS snapshot regularly, or copy `/opt/paisa-db/backups` elsewhere (`rclone`/`scp`).

## Restore

Into a fresh Postgres that already ran `deploy/vps/db/00-bootstrap.sql` and the migrations (the installer does this):

```bash
# drop the empty schema, then restore (decrypt first with `age -d -i key` if the file ends in .age)
docker exec -i paisa-db psql -U postgres -d paisa -c 'drop schema paisa cascade'
docker exec -i paisa-db pg_restore -U postgres -d paisa --no-owner --no-privileges --single-transaction < paisa-XXXX.dump
# ownership/grants are not in the dump: re-run the migrations on a clean DB, or re-apply grants for role paisa_api
```

Users live in Firebase Auth, so there is no user table to restore: a user's id is derived from their Firebase uid.
