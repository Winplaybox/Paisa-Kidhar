# Paisa Kidhar database backups

The [Supabase backup workflow](../.github/workflows/supabase-backup.yml) runs daily at 02:23 UTC on GitHub's standard hosted runner and can also be run from **Actions → Supabase backup → Run workflow**. It backs up only the `paisa` schema of the shared Supabase project, not Supabase Auth, Storage, other schemas, or database roles. It uses GitHub Actions artifacts for storage (14 days); no separate storage service is needed. Monitor Actions usage and keep any spending budget at zero if your account allows overages.

## Set up

1. On a trusted offline machine with `age` installed, generate a keypair:

   ```sh
   umask 077
   age-keygen -o paisa-backup.agekey
   age-keygen -y paisa-backup.agekey
   ```

   Securely store the private identity file offline with a recovery copy. Never put it in GitHub. Keep old identities until the backups they decrypt have expired.
2. In **Settings → Secrets and variables → Actions → Variables**, add `BACKUP_AGE_RECIPIENT` with the public `age1...` recipient printed above.
3. In the shared Supabase project's **Connect** panel, copy its **Session pooler** URI (IPv4, port `5432`; not the transaction pooler on `6543`). Use a database role authorized to dump all rows in `paisa` despite RLS; the API's `paisa_api` role is not meant for backups. URL-encode special characters in the password and include `sslmode=require`. Add the URI as the `SUPABASE_DB_URL` repository secret under **Actions → Secrets**. Confirm the project's PostgreSQL version: this workflow uses a PostgreSQL 17 client and cannot dump servers newer than 17.

The workflow warns and skips if either setting is missing. It streams the compressed custom-format dump through `age`, so no plaintext dump is written or uploaded. The repository is public: treat the encrypted artifact as publicly downloadable.

## Restore

Download the artifact ZIP from a successful run and extract `paisa.dump.age`. Test recovery in an isolated database with no existing `paisa` schema. Prepare the referenced `auth.users` table and matching user IDs, and the `paisa_api` role required by the RLS policies. Plan Auth/user recovery separately; this archive cannot recreate those users. Use `pg_restore` 17 or later and run in Bash:

```bash
set -o pipefail
age -d -i /secure/path/paisa-backup.agekey paisa.dump.age |
  pg_restore --dbname="$RESTORE_DB_URL" --no-owner --no-privileges --single-transaction
```

Set `RESTORE_DB_URL` to the isolated target URI without entering the password into shell history. Ownership and grants are not applied by this restore; reapply the required schema and object grants from the migrations and verify RLS and API access before using the restored data. Do not restore over production without owner approval.
