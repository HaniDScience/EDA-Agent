# Real-Supabase verification checklist

The automated tests (Postgres 16 for SQL/RLS; an in-process fake for Supabase's HTTP APIs) prove *our* code behaves correctly **given** the documented behaviour of Supabase. They cannot prove Supabase behaves that way. Run these once against a real (throwaway) project after applying migrations 0001–0007, and tick them off. Use a test project and test accounts, never production data.

Setup: backend `.env` with `AUTH_MODE=supabase`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPER_ADMIN_EMAIL`; frontend `.env.local` with `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`. Create three accounts: the super admin, `a@test`, `b@test`.

| # | Check | Expected | Simulated by |
|---|-------|----------|--------------|
| 1 | Sign up with email; confirmation email arrives; profile row created with role `client` | role is `client` | signup trigger tested on Postgres; email delivery **not** tested |
| 2 | Google sign-in (if enabled) | lands in app, profile created | not tested |
| 3 | Password reset email and flow | link works, new password signs in | not tested |
| 4 | Super admin: `python -m app.cli set-role` grants admin only to `SUPER_ADMIN_EMAIL` | other emails refused | unit-tested |
| 5 | Admin RPCs (`admin_overview`, `admin_users`, `admin_datasets`) callable via PostgREST with the service key, and **refused** with an anon/user JWT (`/rest/v1/rpc/...` → 401/403) | as stated | SQL tested on Postgres; PostgREST grants **not** tested |
| 6 | Suspend `a@test` in the panel: her next API call returns 403; her Supabase session is banned (refresh fails) | both | fake models `PUT /auth/v1/admin/users/{id}` `ban_duration` |
| 7 | Reactivate: she can sign in again (`ban_duration: "none"`) | yes | fake |
| 8 | Schedule deletion, cancel, then run `python -m app.cli purge-accounts` on a throwaway account with the date moved back: Auth user, rows, objects all gone; audit rows kept without email | yes | fake (`DELETE /auth/v1/admin/users/{id}`) |
| 9 | Upload a CSV as `a@test`: objects appear in private buckets `datasets` and `analysis` under `<user-id>/<dataset-id>/`; buckets are not public; `b@test` cannot read them with their own JWT | yes | fake Storage |
| 10 | Admin > Datasets: delete that dataset: objects removed from both buckets, row gone, `a@test`'s usage drops, audit entry `admin.datasets.delete` exists | yes | fake Storage (`DELETE /storage/v1/object/{bucket}` with `prefixes`) |
| 11 | Storage delete semantics: deleting an already-missing object is not an error (our code treats 404 as success and any other ≥400 as failure) | confirm the status Supabase returns | fake returns 200/404/500 |
| 12 | PostgREST filter behaviour our code relies on: `like.admin.*`, `eq.`, `in.`, `offset`/`limit`, `Prefer: return=representation` | as expected | fake re-implements these |
| 13 | RLS as `a@test` and `b@test` through the anon key from a browser console: each sees only their own `datasets`; cannot read `activity_events`, others' `profiles`, or change their own `role`/`status` | yes | tested on Postgres with real RLS (role switching); Supabase's JWT-to-`auth.uid()` wiring **not** tested |
| 14 | `/api/health`, CORS from the Netlify origin, and a production start with `APP_ENV=production` on Render | starts; refuses unsafe settings | settings validation unit-tested |
| 15 | Render Cron Job for `purge-accounts` is created and its first run succeeds | exit 0 | not tested |

**Storage management (Stage 5)**

| # | Check | Expected | Simulated by |
|---|-------|----------|--------------|
| 16 | Compare Admin > Storage "Total storage used" with the Storage usage in the Supabase dashboard after a few uploads | Same order of magnitude; the dashboard figure is usually **larger** (compressed copies + analysis bundle). Decide whether the quota basis (uploaded file size) is acceptable for your plan | not testable offline |
| 17 | Set `PROVIDER_STORAGE_CAPACITY_MB` to your real plan limit (Free plan: 1 GB file storage) | Panel shows it as "declared, not measured" | unit-tested |
| 18 | As `a@test`, upload beyond the quota set in the panel; then raise it and retry; set it to 0; reset to default | Refused / accepted / refused ("turned off") / default applies, each on the very next upload | real uploads against the in-process fake |
| 19 | Through the anon key from a browser console as `a@test`: `update profiles set storage_quota_bytes=...` and `update platform_settings ...` | Both refused (permission denied) | Postgres with role switching; Supabase JWT wiring not tested |
| 20 | `admin_storage_overview` / `admin_storage_users` via PostgREST with a user JWT | 401/403 | SQL grants tested on Postgres; PostgREST exposure not tested |

**Platform settings (Stage 6)**

| # | Check | Expected | Simulated by |
|---|-------|----------|--------------|
| 21 | Registration off, then sign up from the real sign-up form (email and Google) | Refused; check the message the browser shows when the trigger raises ("Database error saving new user" is the usual Supabase wording) and that no `auth.users` row is left | Trigger tested on Postgres; Supabase Auth error surfacing **not** tested |
| 22 | Google sign-in off: sign in with Google as an existing user, then as a new one | Existing user's API calls return 403 `google_disabled`; new user refused. Confirm the real access token carries `amr` with method `oauth` (the backend relies on it) | JWT built with `amr` in tests; real Google token shape not tested |
| 23 | Maintenance on with real tokens: user gets the maintenance screen, Super Admin keeps working, off again restores access | As stated | Fake Supabase + real JWT signing |
| 24 | Settings change on a second backend instance (if you scale out) | Takes effect within `SETTINGS_CACHE_SECONDS` | Single process only |
| 25 | Supabase dashboard: Google provider credentials, SMTP/email delivery, JWT expiry / session length | Configured and working | Not simulated; the panel only lists these as external |
| 26 | `platform_settings` is not writable or readable-for-write with a user JWT via PostgREST | 401/403 | Postgres role switching; PostgREST exposure not tested |

**Monitoring (Stage 7)**

| # | Check | Expected | Simulated by |
|---|-------|----------|--------------|
| 27 | Apply `0010_admin_monitoring.sql` on the real project, then open Admin > Monitoring | "Whole platform" figures load; database size and connections are plausible. `pg_database_size` and `pg_stat_activity` must be permitted for the function owner (they are for `postgres`; if Supabase refuses, the platform block reports unavailable rather than zero) | Real Postgres 16 (not Supabase's managed one) |
| 28 | Database and storage round trips on the real project | `Database check` and `File storage check` show real latencies (tens of ms), `Failed` when you revoke the key or pause the project | Fake Supabase answering in microseconds: **latency magnitudes are not representative** |
| 29 | Real Render instance: CPU / memory / disk tiles | Process memory and CPU look right for the plan; "host memory" is what the container reports and may not equal the plan limit; disk is scratch space | Local container |
| 30 | Render logs after a forced error | The log line shows the exception class and code location, no message; the `X-Request-ID` in the browser matches the entry in Admin > Monitoring | Local server |
| 31 | Real AI provider: make one analyst request, then watch Admin > Monitoring; then use a bad key | Status moves No calls yet -> Working -> Failing with the real exception class, and the key never appears | A fake provider class |
| 32 | Free-plan sleep / restart | After a cold start the instance section says it started recently and shows no earlier history; platform figures are unchanged | Process restarts not simulated |
| 33 | More than one backend instance (if you scale out) | Each instance reports only its own traffic; the instance id differs between refreshes | Single process only |

**Roles & permissions (Stage 8)**

| # | Check | Expected | Simulated by |
|---|-------|----------|--------------|
| 34 | Apply `0011_permissions_introspection.sql` on the real project (SQL editor), then open Admin > Roles & permissions | "Database rules (live)" lists all checks as Matches. If the RPC errors (e.g. a catalog function the Supabase `postgres` role may not use), the section says it could not be read and shows no results | Real Postgres 16, not Supabase's managed one |
| 35 | With a user JWT, `GET {SUPABASE_URL}/rest/v1/profiles?select=email` as a client and as any account holding role=admin | Only that user's own row (administrators included) | Role switching in Postgres; PostgREST not involved |
| 36 | With the anon key, `POST {SUPABASE_URL}/rest/v1/rpc/dataset_role` and `/rpc/is_admin` | 401/403/404 (not executable while signed out); with a user JWT, `/rpc/admin_permissions_introspect` and every `admin_*` function: denied | Postgres `has_function_privilege`; PostgREST not involved |
| 37 | Supabase's own default grants on the real project (some projects apply `ALTER DEFAULT PRIVILEGES` for new objects) | Run the introspection page after every migration: no MISMATCH | Harness reproduces Supabase's documented defaults |
| 38 | Dashboard > Authentication: password policy, e-mail confirmation, session length, Google credentials; Storage: the bucket is private | As intended - the backend cannot see these (listed on the page as external) | Not simulated |
| 39 | Production deploy: open `https://<api>/docs` and `/openapi.json` | Not served (404 or the app's index page) | `APP_ENV=production` in tests |
| 40 | Sign in as the pinned account on the deployed site and open Admin > Roles & permissions; then as any other account | Page loads for the pinned account only; others are redirected and the API answers 404 | Fake Supabase + real JWT signing |
| 41 | After any `SUPER_ADMIN_EMAIL` change or manual role edit, check "Administrator accounts right now" | Exactly one admin account, the pinned one | Fake profiles table |

Record the date, project, and result of each row here when verified.
