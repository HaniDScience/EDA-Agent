# Supabase setup (accounts mode)

Local development needs none of this: leave `AUTH_MODE=local`.

## 1. Create the project
Create a Supabase project. Copy from *Project Settings -> API*: Project URL, `anon` key, `service_role` key.
The service-role key goes only in the backend environment (Render secret), never in the frontend.

## 2. Run the migrations, in order (SQL editor or `supabase db push`)
1. `supabase/migrations/0001_profiles_and_settings.sql` - profiles, platform settings, signup trigger (everyone becomes `client`)
2. `0002_datasets_and_sharing.sql` - datasets, shares, invitations, `dataset_role()`
3. `0003_activity_and_analytics.sql` - append-only activity log, analyses, presence
4. `0004_storage.sql` - private buckets and storage policies
5. `0005_admin_overview.sql` - the aggregate function behind the admin home page (service role only)
6. `0006_admin_users.sql` - the user directory function behind Admin > Users (service role only)
7. `0007_admin_datasets.sql` - the platform-wide dataset directory behind Admin > Datasets (service role only; metadata only, never file contents)
8. `0008_admin_storage.sql` - storage totals, growth series and per-user quota accounting behind Admin > Storage (service role only)
9. `0009_feature_controls.sql` - adds the AI Analyst / report export / demo switches to `platform_settings`
10. `0010_admin_monitoring.sql` - `admin_monitoring_platform()`: platform-wide activity series and database health (service role only)
11. `0011_permissions_introspection.sql` - **tightens** `profiles_select` to own-row only (administrators previously could read every profile through the Supabase API), adds `admin_permissions_introspect()` (service role only; reads RLS, policies, column grants and function execute rights from the catalogs), and revokes EXECUTE on the app's `public` functions from `anon`/PUBLIC while keeping the rights `authenticated`/`service_role` already had

All tables use forced RLS with minimal grants. Users can update only their own `full_name`; role/status cannot be changed from the client.

## 3. Authentication settings
- Auth -> Providers -> Email: enable; turn on *Confirm email*.
- Auth -> Providers -> Google: enable with your Google OAuth client ID/secret; add Supabase's callback URL in Google Cloud.
- Auth -> URL Configuration: Site URL = your Netlify URL; Redirect URLs = `<site>/` and `http://localhost:5173/` for development.
- Custom SMTP is recommended for production (the built-in sender is heavily rate limited).

## 4. Environment variables
Backend (Render): `APP_ENV=production`, `AUTH_MODE=supabase`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `CORS_ORIGINS=https://<your-site>`.
The backend refuses to start in production with local mode or localhost-only CORS. Run a single instance for now (in-memory dataset cache).
Frontend (Netlify build): `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, `VITE_API_URL`.

## 5. Create the Super Admin
Admin is never self-assignable, and there is exactly one: the account whose email is in `SUPER_ADMIN_EMAIL` (backend env). Register normally with that email, verify it, then on a trusted machine with the backend env set:

    cd backend && python -m app.cli grant-admin --email you@example.com
    python -m app.cli revoke-admin --email you@example.com

## 6. Import your existing local projects (one-off)
Register and verify your account, make it admin (step 5), then with the backend env set (including the service-role key) and `DATA_DIR` pointing at the old data folder:

    cd backend && python -m app.cli import-local --owner-email you@example.com

It copies each project (row, dataset, saved analysis) onto that account, skips ids already imported (safe to re-run) and leaves the local files untouched. Delete them yourself after checking.

## Where data lives
With `PROJECT_STORAGE=auto` and a service-role key, project rows are in `public.datasets` and files in the private `datasets` / `analysis` buckets under `<owner_id>/<dataset_id>/`. The backend reads and writes them with the service-role key *after* its own access check; RLS is the second layer for anything that reaches Supabase directly. Each user has an upload quota (`STORAGE_QUOTA_MB`, default 500).

## Super Admin control panel
Open `/admin` while signed in as the super admin (also linked from the account menu). Access needs ALL of: accounts mode, `role = admin` in the database, and an email equal to `SUPER_ADMIN_EMAIL`. Everyone else gets 404 from `/api/admin/*` (401 when signed out) and never downloads the panel's code. `grant-admin` refuses any other email.
Pages so far: Overview, Users (search/filter, details, suspend/reactivate, demote, delete with a 30-day grace period), Audit log. Overview (live users/datasets/storage/activity/health, from the database and the running server) and Audit log. The "online" figures come from a heartbeat the app sends about once a minute while the tab is visible; the window is `platform_settings.online_timeout_seconds`.

### Account deletion and the purge job
Deleting a user in the panel (type their email to confirm) blocks access immediately and schedules permanent deletion after the grace period (`platform_settings.account_deletion_grace_days`, default 30). Nothing is removed until then and the deletion can be cancelled. The permanent removal is done by a scheduled job running `cd backend && python -m app.cli purge-accounts` daily with the backend's Supabase environment: the GitHub Actions workflow `.github/workflows/purge-accounts.yml` (free; see DEPLOYMENT.md), or a Render Cron Job on a paid plan. It removes each due account's datasets and files, then its Supabase Auth user; audit entries are kept without the email. Suspending also bans the user's Supabase session (best effort); the backend and RLS check the profile status on every request regardless.

## Known limits at this stage
Google sign-in, confirmation and reset emails, and the Supabase repository against a real project need to be verified by you (tests use an in-process fake of PostgREST/Storage).
Sharing UI, invitations and the admin dashboard arrive in Phases 5-6.

### Admin > Datasets
Lists every dataset on the platform (owner, file name, upload date, size, rows, columns, status) with search (file name or owner email), status filter, sort and paging. Detail pages show metadata and share *counts* only: there is no code path that reads a dataset's stored files, column names, previews or analysis results. Deleting needs the exact file name typed and an optional reason; the audit entry is written first (if it cannot be stored, nothing is deleted), then the stored files and the row are removed, which releases the owner's storage quota. If Storage refuses to delete the files the row is kept so the delete can be retried (no uncounted orphan files). The owner sees "Removed by an administrator" in their own activity. Requires `PROJECT_STORAGE=supabase` (the default with `AUTH_MODE=supabase` and a service-role key).

### Admin > Storage
**Overview:** total storage used, users storing data, average per user (among users storing data and across all users), users at/near their limit, a 30-day growth chart, and the limits. Storage is counted as each dataset's *uploaded file size*; that is what quotas are checked against and it is released the moment a dataset is deleted. It is not the provider's billed byte count (stored copies are compressed and an analysis bundle is kept per dataset). The growth chart shows datasets that still exist, by upload date; deleted datasets are not in it (there is no snapshot history yet).

**Limits you configure vs provider capacity** are shown in separate panels. The first is enforced by this server. The second is *only* what you declare in `PROVIDER_STORAGE_CAPACITY_MB` (Supabase's API does not report plan capacity); it is labelled "declared by you, not measured", and a warning appears when the quotas promised to users add up to more than it (or any user has no limit).

**Quota rules (enforced by the backend on every upload, read fresh from the database, no cache):**
* effective quota = the user's individual quota if set, otherwise the platform default (`platform_settings.default_storage_quota_mb`; **0 = no limit**). If the settings row is missing, `STORAGE_QUOTA_MB` is the fallback; in local mode `STORAGE_QUOTA_MB` is the only quota.
* an individual quota of **0 = uploads turned off** for that user; "Use the platform default" removes the individual quota.
* a user is refused when `used >= quota` at the start, when the file would take them over it while streaming, and once more just before it is registered (closes the window for two parallel uploads).
* lowering a quota (or the default) below what someone already stores never deletes anything; it only blocks further uploads until they are under it.
* the default quota applies to every user without an individual quota, new accounts and existing ones alike.
* users cannot change any quota: the `profiles.storage_quota_bytes` and `platform_settings` columns are not writable with a user's token (tested on Postgres), and the only write path is the super-admin API.

Every quota change and default change is audited (`admin.storage.quota_set`, `admin.storage.default_quota_set`) with previous and new values, written before the change is applied. "By dataset" lists dataset sizes (file name, owner, size, share of the filtered list) with search, status filter and sort, metadata only.

### Admin > Settings (platform settings)
Super Admin only (`GET/PATCH /api/admin/settings`; anyone else gets 404). Values are validated server-side (unknown fields, wrong types and out-of-range numbers are rejected), every change is audited as `admin.settings.update` with previous and new values **before** it is applied, and changes apply without a restart (settings are cached for `SETTINGS_CACHE_SECONDS`, default 5 s, and the cache is cleared on every save on the instance that handled it; run a single backend instance, or expect up to that lag on others).

**Implemented and enforced by this backend**

| Setting | Effect | Limits |
|---|---|---|
| Registration | Off: the database signup trigger refuses new accounts; sign-in page hides "Create an account" | on/off |
| Google sign-in | Off: new Google accounts are refused by the trigger; existing Google sessions get 403 `google_disabled` (detected through the JWT `amr` claim); the button is hidden. The Super Admin is exempt | on/off |
| Largest upload (MB) | Checked while streaming; 413 above it | 1 to `MAX_UPLOAD_MB` (env, a hard ceiling) |
| Default storage quota (MB) | Applies to every user without an individual quota, existing users included; individual quotas are never touched | 0 (no limit) to 1,000,000 |
| Maintenance mode + message | Every signed-in user except the Super Admin gets 503 `maintenance` with the message; the sign-in page shows a banner. Admin routes stay reachable to the Super Admin | message up to 500 chars |
| Account deletion grace (days) | Used when scheduling deletion and by the purge job | 1 to 365 |
| Online-user window (seconds) | What counts as "online" in Admin > Overview/Users | 120 to 86,400 |
| AI Analyst | Off: no external AI call is made; page explanations and reports fall back to the rule-based text; the assistant endpoint returns 403 | on/off |
| Report export | Off: report download endpoints return 403 | on/off |
| Public demo dataset | Off: the demo endpoint returns 403 and the button is hidden | on/off |

**Needs external provider configuration (shown but not editable here):** Google OAuth client id/secret and redirect URLs, email delivery (SMTP), and session/JWT lifetime. These live in the Supabase dashboard (Authentication). The panel lists them as such. **Not enforced yet:** activity-log retention (the value is stored, but no clean-up job exists, so it is shown as not enforced and is not editable until one does).

Turning registration off blocks the trigger, not the API in front of it, so it also holds against someone calling Supabase Auth directly. Maintenance mode never locks out the Super Admin, so it cannot be used to lock yourself out.

### Admin > Monitoring
Super Admin only (`GET /api/admin/monitoring/summary?range=`, `GET /api/admin/monitoring/errors`, `POST /api/admin/monitoring/errors/clear`; anyone else gets 404, signed-out gets 401). **Every number is measured; nothing is simulated, back-filled or estimated except where the page says so.** The page keeps two kinds of figures apart and labels each one:

| | **This server instance** | **Whole platform** |
|---|---|---|
| Measured by | the backend process answering the request (ASGI middleware, a metered AI provider, a sampler thread) | the database, at request time (`admin_monitoring_platform`) |
| Contains | API request volume, 4xx/5xx counts, response times (p50/p95, estimated from a histogram), busiest routes, signed-in users seen, CPU / memory / disk of this process, database and storage round-trip checks, AI calls and failures, recent server errors | uploads and bytes, analyses completed / failed / running / stuck, time to analyse, new accounts, users online now, users with recorded activity, database size and connections |
| Survives a restart | **No.** In memory, starts empty, keeps at most 24 h | Yes |
| Several instances | each has its own numbers (the page shows the instance id) | identical whichever instance answers |

Things that are deliberately **not** shown because the data does not exist: platform-wide request volume, latency, CPU and error logs (they only exist per instance), and an online-users *history* (only the latest heartbeat is stored). Ranges longer than 24 h show the full 24 h an instance can know and say so; platform series use hourly buckets up to 7 days and daily buckets for 30 days. Failure counts for analyses are placed at the time the dataset was marked failed.

**Health** is derived, with the reasons listed: *Degraded* if the database or storage check fails, if more than 5% of at least 20 recent requests failed with a 5xx, or if p95 is above 2 s; *Down* if both checks fail. **AI provider** status comes from real calls only (not configured / switched off / no calls yet / working / failing); there is no test call because that would spend tokens on every refresh.

**Logs and privacy.** The error log stores the time, route *template* (never the URL or ids), method, status, exception *class* (never its message, which can quote data), error code and a request id (also returned as the `X-Request-ID` header). It holds the last `ERROR_LOG_SIZE` entries in memory. Request bodies, query strings, e-mail addresses, tokens and dataset contents are never recorded. In production the server log for an unhandled error also carries only the class and code location, not the message (set `APP_ENV=development` for full tracebacks). Viewing the error log is audited (`admin.monitoring.errors_viewed`, at most once per 5 minutes per admin so auto-refresh does not flood the audit log) and clearing it is audited first, with the entry count and reason (`admin.monitoring.errors_cleared`). The page's own polling is not counted as traffic. The page refreshes every 30 s by default (15 s, 30 s, 60 s or off), only while the tab is visible.

Environment: `METRICS_SAMPLE_SECONDS` (CPU/memory reading interval, default 15; 0 = no background thread), `METRICS_PROBE_SECONDS` (database/storage ping interval, default 60), `ERROR_LOG_SIZE` (default 200). On Render's free plan the service sleeps when idle, so instance history restarts after each wake-up; the page shows the "since" time for exactly that reason. psutil is required for CPU/memory/disk readings.

### Admin > Roles & permissions
Super Admin only (`GET /api/admin/permissions`; anyone else gets 404, signed-out 401; every other method answers 405 - there is **no** permission editor and no write endpoint). The matrix lists capabilities (rows) against Super Admin, Regular Admin, Client (global roles), Dataset owner / editor / viewer (apply to one dataset only) and Signed out. Each cell is **Allowed / Denied / Conditional / Not applicable**, written as text as well as colour.

**Where the answers come from.** Not from hand-written descriptions:
- *Who may call what* is read off the running route table. The few dependencies that enforce access carry an `@authz(...)` tag (`app/auth/policy.py`: public / optional / signed_in / dataset(viewer|editor|owner) / super_admin); each row's requirement is the strongest tag found on its routes. Tags only label; the dependencies enforce. A route missing from the catalogue is shown as "Routes missing from this matrix" and fails a test, so nothing is silently omitted.
- *Conditions* (AI Analyst, report export and demo switches) are found by reading each handler's `ctx.feature(...)` calls. Upload limits and account-wide conditions (suspension, maintenance, Google switch, registration) are listed separately.
- *Database rules* (RLS, column grants, function rights) are read live through `admin_permissions_introspect()` and compared with what the design requires; a difference is shown as MISMATCH. If the function is missing or fails, the section says so and shows nothing.
- *Labels, notes and the restrictions text* are hand-written and describe only. The test suite sends a real request for every route as every role and compares the outcome with the matrix.
- **Database only** rows (invite / accept / manage shares, rename) are enforced by RLS today but the app has no screens or endpoints for them yet. **Unavailable** rows (promote to admin, edit permissions, read others' dataset contents) are deliberately impossible. **External** items (Supabase Auth settings, bucket privacy, service-key secrecy) cannot be verified by the backend and are listed with how to check them.

Related hardening in this stage: `APP_ENV=production` now serves no `/docs`, `/redoc` or `/openapi.json` (they listed every admin route); migration 0011 as above.

### What is and is not verified
Automated tests use a Postgres 16 for the SQL and an in-process fake of the Supabase HTTP APIs. Anything that only a real Supabase project can confirm is listed separately in [SUPABASE_VERIFICATION.md](SUPABASE_VERIFICATION.md).
