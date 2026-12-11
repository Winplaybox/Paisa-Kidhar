# Deploy runbook — Paisa Kidhar

Production runs on Hostinger (VPS: API + self-hosted Postgres + Adminer, and the static web), Firebase Auth (sign-in), and EAS for Android builds. Supabase and Render are no longer used.

- API: https://paisa-api.winplaybox.in/readyz checks database readiness.
- Web: https://paisa.winplaybox.in uses a `.htaccess` SPA rewrite.
- Billing: https://paisa-api.winplaybox.in/v1/billing/plans reports whether Dodo checkout is enabled. A healthy API does not mean checkout is enabled.
- Android: follow the [Play Store kit](PLAY_STORE_RELEASE.md); verify the active track and release status in Play Console.

## Re-deploying the web app (Hostinger)

Download the `paisa-kidhar-web-<sha>` artifact from the successful CI run for the commit to deploy. Extract it once to get `site.zip`. To build the same archive locally from the repo root (requires Node 22 and `zip`):

```bash
npm ci --prefix apps/mobile
node apps/mobile/scripts/package-web-release.mjs
```

The script writes `apps/mobile/dist/site.zip`, uses the shared production endpoints from `apps/mobile/eas.json`, and checks that both ad verification files and Android App Links are present. The optional `EXPO_PUBLIC_ADSENSE_REGISTRY_SLOT_ID` (a repository Actions variable in CI) stays unset until the site and consent setup are approved for ads.

Deploy `site.zip` to the existing website in hPanel, keeping the previous archive for rollback. Then run:

```bash
bash scripts/check-web-release.sh
```

A successful check confirms that the web host serves the exact verification files, not the SPA fallback HTML, and that the API is ready. Open a registry share link and the [privacy policy](https://paisa.winplaybox.in/legal/privacy) in a browser to verify deep links. If the release breaks, redeploy the previous known-good archive.

## 1. VPS: database + API (one command, re-runnable)

`deploy/vps/install.sh` (run as root on the VPS) installs Docker, Postgres 16 + Adminer (`/opt/paisa-db`, both on 127.0.0.1), applies `deploy/vps/db/00-bootstrap.sql` and every `supabase/migrations/*.sql` once, sets the `paisa_api` role password, builds and runs the API on the private `paisa-net` network, puts Caddy/nginx in front, and installs the cron jobs (nightly backup, 5-minute watchdog; see [BACKUPS.md](BACKUPS.md)).

```bash
DOMAIN=paisa-api.winplaybox.in ADMINER_DOMAIN=db.paisa.winplaybox.in bash deploy/vps/install.sh
```

`ADMINER_DOMAIN` is optional (needs Caddy and a DNS A record): it serves Adminer over HTTPS with basic auth and prints the login once. Without it, reach Adminer through `ssh -L 8081:127.0.0.1:8081 root@<vps>` then http://localhost:8081 (System: PostgreSQL, Server: `paisa-db`, user `postgres`, password `POSTGRES_PASSWORD` in `/opt/paisa-db/.env`, database `paisa`).

Grant yourself admin (only way to become admin). Sign in once in the app first (that creates your row), then in Adminer's SQL command:
```sql
insert into paisa.user_roles(user_id, role)
select user_id, 'admin' from paisa.profiles where email = '<your google email>';
```

## 2. Firebase Auth settings (console.firebase.google.com → paisa-kidhar → Authentication)

- **Sign-in method → Email/Password**: enabled. **Google**: enabled, and under *Safelist client IDs from external projects* add the **Web** OAuth client ID used as `EXPO_PUBLIC_GOOGLE_WEB_CLIENT_ID` (native sign-in sends an ID token with that audience).
- **Settings → Authorized domains**: `paisa.winplaybox.in` (for web popup sign-in).
- The API verifies Firebase ID tokens against Google's public keys (`FIREBASE_PROJECT_ID`); no secret is needed.

## 3. Google Cloud (OAuth for Android)

Google Cloud → APIs & Services → Credentials (same project as your existing WinPlayBox OAuth):
1. Keep/create an **OAuth client ID — Web application** → this is `EXPO_PUBLIC_GOOGLE_WEB_CLIENT_ID`.
2. Create an **OAuth client ID — Android** with package `com.winplaybox.paisakidhar` and the SHA-1 of:
   - the EAS upload key (`npx eas-cli credentials` → Android → show), and
   - the Play **app signing** key (Play Console → Setup → App signing) once the app exists in Play.
   No client secret goes in the app.

## 4. Dodo Payments (digital products only — never guest gifts)

1. Dodo dashboard (**test mode** first) → Products → create one-time product *Premium Registry*, ₹499, digital.
2. Developer → API keys → `DODO_PAYMENTS_API_KEY`. Developer → Webhooks → production endpoint `https://paisa-api.winplaybox.in/v1/webhooks/dodo`, events `payment.succeeded`, `payment.failed`, `payment.cancelled`, `refund.succeeded` → signing secret → `DODO_PAYMENTS_WEBHOOK_KEY`.
3. In a test environment, set `DODO_PREMIUM_PRODUCT_ID` and `PAYMENTS_ENABLED=true`. Use a test payment and confirm the registry turns Premium.
4. After owner approval for live payments, configure the matching live credentials, webhook and product IDs on the VPS API with `DODO_PAYMENTS_ENVIRONMENT=live_mode`. Events are filtered by `metadata.app`.

## 4b. Google Play Billing (Android Premium)

1. Play Console → app → Monetize → **In-app products** → create `premium_registry` (one-time, ₹499), set Active.
2. Google Cloud: enable **Google Play Android Developer API**; create a service account; Play Console → Users and permissions → invite its email with **View financial data** and **Manage orders and subscriptions** for this app.
3. On the VPS API env: `PLAY_BILLING_ENABLED=true`, `PLAY_PACKAGE_NAME=com.winplaybox.paisakidhar`, `PLAY_PREMIUM_PRODUCT_ID=premium_registry`, `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON='<the key JSON on one line>'`. Restart the API. Apply migration `20261211000100_play_billing.sql`.
4. Test with a licence-tester account on an internal-track build: buy, confirm the registry turns Premium and the order shows in Play Console. Refunds are not synced automatically yet: refund in Play, then set the order `refunded` and registry `plan='free'` by hand.

## 5. Android build & Play (EAS)

### Rewarded Shagun Cards and web ads

- Apply the rewarded-card migration before deploying the API. Set `ADMOB_REWARDED_AD_UNIT_ID` on the API and the same full unit ID as `EXPO_PUBLIC_ADMOB_REWARDED_ID` in the Android build. Use `https://paisa-api.winplaybox.in/v1/webhooks/admob/reward` as the rewarded unit's AdMob server-side verification URL. The Android sample unit shows test ads when the app unit ID is unset or in dev; it does not verify against a different live unit ID. Use AdMob test devices with the configured unit to test the full callback and unlock.
- For web, configure AdSense Privacy & messaging for the site, leave Auto ads off, and set `EXPO_PUBLIC_ADSENSE_REGISTRY_SLOT_ID` to the display unit ID at export time. Confirm `https://paisa.winplaybox.in/ads.txt` serves the exported file. Without a slot ID, the app neither requests the script nor renders the slot.

```bash
cd apps/mobile
npx eas-cli@latest login
npx eas-cli@latest project:info             # confirm the existing winplaybox/paisa-kidhar project
npx eas-cli@latest build --platform android --profile preview      # APK to test on your phone
npx eas-cli@latest build --platform android --profile production   # AAB for Play
```
First Play upload must be manual (Play Console → Create app → Internal testing → upload the AAB). After that:
`npx eas-cli@latest submit --platform android --profile production` (needs a Play service-account JSON at `apps/mobile/play-service-account.json`, git-ignored).

Then: copy the Play app-signing SHA-256 into `apps/mobile/public/.well-known/assetlinks.json` and redeploy web (makes `paisa.winplaybox.in/r/...` links open the app).

## 6. Rollback

- API: re-run `deploy/vps/install.sh` from the previous known-good commit (data and secrets are kept). Web: redeploy the previous `site.zip`.
- App: Play Console → halt staged rollout; ship the previous AAB with a higher versionCode.
- DB: migrations are additive. To remove Paisa Kidhar entirely: `drop schema paisa cascade; drop role paisa_api;` (destroys all Paisa data — owner approval required).
- Backups: nightly `pg_dump` by cron on the VPS; see [database backups](BACKUPS.md) for restore. Take a VPS snapshot too.

## Updates after release (OTA + Play in-app update)

- **OTA (expo-updates)** — JS/asset-only fixes reach installed apps of the *same version* with no Play review:
  `cd apps/mobile && npx eas update --channel production --message "<what changed>"`.
  Builds made with the `production` profile listen on the `production` channel (see eas.json). Anything that changes native code,
  permissions, app.config plugins or the SDK needs a new AAB instead. The app downloads the bundle silently and shows a localized
  "Restart now / Later" dialog (`src/components/UpdateGate.tsx`).
- **Play in-app update** — after publishing a new versionCode, the app shows a localized "Update available" dialog and Google's
  download UI. In Play Console → Release → *Update priority* (set when creating the release): **0–3 = dismissible prompt,
  4–5 = blocking immediate update** (use 5 when an old build would break against the API). Works only for Play-installed builds.
- Settings → *Check for updates* runs both checks on demand. Rate/feedback (`/feedback`) posts to `POST /v1/public/feedback`
  (table `paisa.app_feedback`, read it in Adminer).

## Change the app from the backend (no Play release)

Everything below is live for all users within ~1 minute (the app refetches `/v1/public/config` on open and on resume):

| What | How |
|---|---|
| Announcement banner (4 languages, optional link) | In the app: Profile → Admin → **App controls (live)** → Publish announcement |
| Maintenance mode (blocks the app with a message) | Same card → Maintenance ON/OFF |
| Force update (minimum Android version) | Same card → Minimum version (e.g. `1.0.1`); older apps see a blocking "Update" screen linking to Play |
| Feature flags (`shagun_cards`, `premium`, `feedback`, `ads`) | Same card → tap a flag |
| Legal text (privacy/terms/delete-account, per language) | `PUT /v1/admin/config/legal` with `{"value": {"updated": "22 November 2026", "privacy": {"en": "...", "hi": "..."}}}` (admin bearer token); omit a key to fall back to the bundled text |

JS/UI changes that are not config: publish an OTA update with the **Publish production OTA update** EAS workflow
(`apps/mobile/.eas/workflows/publish-update.yml`, run it on `main`). Native changes (new permissions, new native modules, SDK bump) always need a new AAB.

### Web deploy (Hostinger static) — what works from the sandbox
1. Use the CI release artifact above, or build `site.zip` with the same command locally. Make the archive available to the authenticated upload browser.
2. Get upload credentials with `hosting_files_generate-upload-url` (Hostinger connector).
3. Upload from a browser tab on `https://hpanel.hostinger.com/` (TUS endpoint only allows that CORS origin): fetch the zip from raw.githubusercontent.com, `POST` then `PATCH` to `<url>/site.zip?override=true` with `X-Auth`, `X-Auth-Rest`, `Tus-Resumable: 1.0.0`.
4. `hosting_websites_deploy-static-site-archive` with `archive_path: <zip>`.
