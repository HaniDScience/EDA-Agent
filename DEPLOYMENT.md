# Deploying EDA Analyst (Supabase + Render + Cloudflare Pages, free plans)

Production layout:

| Piece | Host (plan) | Config in this repo |
|---|---|---|
| Accounts, Postgres, file storage | Supabase (Free) | `supabase/migrations/0001`-`0011`, `SUPABASE_SETUP.md` |
| API (FastAPI + analytical engine) | Render web service `eda-analyst-api` (Free) | `render.yaml` |
| Daily account purge | GitHub Actions schedule | `.github/workflows/purge-accounts.yml` |
| Frontend (React/Vite) | Cloudflare Pages (Free) | `frontend/public/_headers`; build settings in the Cloudflare dashboard |
| Old address eda-agent.netlify.app | Netlify, redirect only, builds stopped | `netlify.toml` |

The backend refuses to start in production unless `AUTH_MODE=supabase`, the service-role key is set (projects must live in Supabase, Render's disk is ephemeral), Supabase is reachable, and `CORS_ORIGINS` lists only the deployed frontend origin. A misconfigured deploy fails at startup instead of coming up open.

## What the free plans mean for this app
- **Render Free**: 512 MB RAM; the API sleeps after 15 minutes without requests and takes up to about a minute to wake. On wake, the in-memory dataset cache and Admin > Monitoring's instance history start empty (the page shows the "since" time). 750 free instance hours per month. `render.yaml` therefore caps uploads at 25 MB and keeps at most 2 datasets in memory; raise `MAX_UPLOAD_MB` / `MAX_DATASETS_IN_MEMORY` together with the plan.
- **Supabase Free**: 500 MB database, 1 GB file storage (declared to Admin > Storage via `PROVIDER_STORAGE_CAPACITY_MB=1024`), no backups. The project is paused after about a week with too little database activity; the daily purge workflow and normal use count as activity. A paused project is restored from the Supabase dashboard (Resume project).
- **Render cron jobs are not free** (minimum $1/month), so the purge runs on GitHub Actions instead.
- Do not add a "keep-awake" pinger to the Render service; Render treats that as abuse of the free tier. Upgrade the plan if it must stay awake.

Live deployment: frontend `https://eda-analyst.pages.dev` (Cloudflare Pages project `eda-analyst`, linked to this repo; the old `https://eda-agent.netlify.app` redirects there); API `https://eda-analyst-api.onrender.com` (Render service `eda-analyst-api`); Supabase project `eda-analyst` in organization "EDA Agent" (eu-west-1).

## 1. Repository
Push the project to a **private** GitHub repository. `.gitignore` keeps out `.env` files, `backend/data`, `node_modules`, `frontend/dist` and caches. Never commit a filled-in `.env`.

## 2. Supabase
1. Create a project on the Free plan, region `eu-central-1` (Frankfurt, same as Render).
2. SQL editor: run `supabase/migrations/0001_...sql` to `0011_...sql` **in order**, one file at a time; each must finish without error.
3. Authentication, as in `SUPABASE_SETUP.md` section 3: email provider with *Confirm email* on; Google only if wanted.
   **Custom SMTP is required**: Supabase's built-in sender only delivers to the project team's own addresses, 2 per hour, so real users never get their confirmation email. Live setup: Brevo free plan (300 emails/day), Authentication -> Emails -> SMTP Settings: host `smtp-relay.brevo.com`, port `587`, username = the Brevo SMTP login, password = a Brevo SMTP key (Brevo -> SMTP & API; expires after 1 year or 90 days unused), sender = a Brevo-verified address, sender name `EDA Analyst`. Supabase then allows 30 auth emails per hour (Authentication -> Rate limits).
4. Settings -> API Keys -> *View legacy API keys*: use the legacy `anon` and `service_role` keys. The backend sends the service key as `Authorization: Bearer`, which the new `sb_publishable_` / `sb_secret_` keys do not support (they are not JWTs). Supabase retires the legacy keys in early 2027, so the backend must move to the new keys (sent only in the `apikey` header) before then. The service-role key goes only into Render and GitHub secrets.

## 3. Render (API)
1. Dashboard -> New -> Blueprint -> select the repository. Render reads `render.yaml` and asks for every `sync: false` value:
   - `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`
   - `SUPABASE_JWT_SECRET`: leave **empty** (new projects sign with ES256/RS256 and are verified through JWKS)
   - `SUPER_ADMIN_EMAIL`: the one super admin's email
   - `CORS_ORIGINS`: `https://eda-analyst.pages.dev` (no trailing slash; add a custom domain later, comma separated)
   - `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`: optional; empty = AI Analyst uses deterministic offline narratives
2. Wait for the deploy, then open `https://eda-analyst-api.onrender.com/api/health`: expect `{"status":"ok",...}`. `/docs` must return 404 (docs are off in production).
3. Keep **one instance, one worker**: datasets are cached in process memory.

Free-plan sizing applied in Admin -> Settings: default storage quota 50 MB per user (Supabase Free has 1 GB in total), largest upload 25 MB.

## 4. GitHub Actions (daily purge)
Repository -> Settings -> Secrets and variables -> Actions -> New repository secret: `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`. Then Actions -> purge-accounts -> Run workflow once; it should end with `purged 0 account(s) ... failed 0`.

## 5. Cloudflare Pages (frontend)
Moved here from Netlify: Netlify's free plan pauses every site once its 300 monthly credits are used (each production deploy costs 15, bandwidth costs more); Cloudflare Pages' free plan has no bandwidth or request limit for static files.
1. Workers & Pages -> Create -> Pages -> Import an existing Git repository -> `EDA-Agent`, project name `eda-analyst`, production branch `main`.
2. Build settings: root directory `frontend`, build command `npm run build`, output directory `dist`. Single-page routing needs no rule: Pages serves `index.html` for unknown paths when the build has no `404.html`. `frontend/public/_headers` adds the security headers.
3. Environment variables: `NODE_VERSION=22`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, `VITE_API_URL=https://eda-analyst-api.onrender.com`. Never the service-role key.
4. Deploy (and redeploy after any `VITE_*` change: they are baked in at build time; Deployments -> Retry deployment).

## 6. Connect the pieces
Supabase -> Authentication -> URL Configuration: Site URL = `https://eda-analyst.pages.dev`; Redirect URLs = `https://eda-analyst.pages.dev/` (keep `http://localhost:5173/` for development). For Google sign-in also add Supabase's callback URL in Google Cloud.

## 7. Super Admin
Render's Shell is not available on free instances, so promotion is run from a trusted local machine:
1. Register on the deployed site with exactly `SUPER_ADMIN_EMAIL` and confirm the email.
2. Locally, in `backend/` with the requirements installed:

       export AUTH_MODE=supabase SUPABASE_URL=... SUPABASE_ANON_KEY=... SUPABASE_SERVICE_ROLE_KEY=... SUPER_ADMIN_EMAIL=you@example.com
       python -m app.cli grant-admin --email you@example.com

   (PowerShell: `$env:NAME="value"` for each variable.) Close the terminal afterwards so the key does not linger in the session.
3. Sign out and in again, open `/admin`.

## 8. Smoke checks after deploy
- Signed out: the app shows the sign-in screen; `GET /api/admin/overview` -> 401.
- A normal account: upload a CSV, analysis completes, report export works; `/api/admin/*` -> 404.
- A second account cannot see or open the first account's dataset (404).
- Super admin: every admin page loads; maintenance mode returns 503 to others and not to the super admin.
- Render logs show no tracebacks with data values, tokens or emails.

Then work through `SUPABASE_VERIFICATION.md` rows 1-41 against the real project.

## Changing things later
- Custom domain: add it to the Cloudflare Pages project, to `CORS_ORIGINS` on Render, and to Supabase Site URL / Redirect URLs.
- Rotating the service-role key: update Render and the GitHub secret.
- Upgrading Render: change `plan` in `render.yaml` and raise `MAX_UPLOAD_MB` / `MAX_DATASETS_IN_MEMORY`.
- Pushing to the default branch redeploys both Render and Cloudflare Pages automatically.
