# EDA Analyst

Upload a CSV and get the analysis a careful junior-to-mid data scientist would do: profiling, data-quality audit, distributions, relationships, correlations, outliers, multivariate anomalies, time series, ranked insights, a grounded AI Analyst, and an exportable report (PDF, HTML, Markdown).

**Principle:** Python computes every number. The language model (optional) only words results that were already computed, and every number in its answer is checked against those results.

## Quick start

Requirements: Python 3.10+, Node 18+.

### Backend

Open a terminal:

```cmd
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

The LLM API key is optional. The application works without one.

### Frontend

Open a SECOND terminal from the project root:

```cmd
cd frontend
npm install
npm run dev
```

Open the URL displayed in the terminal, usually http://localhost:5173.

### Production

From the frontend directory:

```cmd
npm run build
```

FastAPI can then serve the production frontend.

## Session persistence

The active dataset id, current page (and its params), global filters and sample size are kept in the browser's `localStorage` (`eda.session.dataset`, `eda.session.view`), so a refresh returns you to the same dataset and page without re-uploading or re-running the analysis. Only ids and view state are stored, never data.

On startup the stored id is checked against `GET /api/datasets/{id}/status`: finished -> dashboard reopens; still running -> the progress view resumes; unknown to the backend (404) -> the entry is cleared and the upload screen is shown; backend unreachable -> the id is kept and a retry is offered. **New dataset** clears the stored session. Because every analysis is also saved as a project (below), a restored session survives a backend restart too: the backend reloads the project on demand.

## Recent Projects (local history)

Every completed analysis is saved as one **project** in a local SQLite database, so it survives refreshing, closing the browser and restarting the frontend or backend. No cloud service and no login are involved. **Privacy note:** uploaded datasets are now stored on this computer, under `backend/data/` (or `DATA_DIR`), until you delete the project.

```
React  ->  FastAPI routes  ->  ProjectService  ->  SQLite (metadata)  +  artifact files (dataset, analysis)
```

- `backend/data/projects.sqlite3`: table `projects` (`id`, `name`, `status` = analyzing/ready/failed/interrupted, `rows`, `columns`, `created_at`, `analyzed_at`, `analysis_version`, `sample_size`, `load_report` JSON, `error` JSON). Schema changes go through `PRAGMA user_version` migrations.
- `backend/data/projects/<id>/`: `dataset.csv.gz` + `dataset.schema.json` (column types) and `analysis.json.gz` (the computed result bundle). Plain JSON/CSV, no pickle.
- Refreshing never creates a duplicate; one finished analysis is one project.
- **Open** reloads the saved dataset and analysis without re-uploading and without re-running the pipeline. It re-runs only if the analysis was interrupted, is from an older `analysis_version`, or its file is damaged.
- **Delete** asks first, then removes that project's row and files only.
- Set `PERSIST_PROJECTS=false` to turn history off (the app then behaves as before).
- Assumes a single backend process (one writer).

## Plain-English explanations

Each analytical page ends with **What does this mean? / Key takeaway / What should we be careful about?** (`POST /api/datasets/{id}/explain`). The text is built by rules from the numbers actually computed for the current filters (and the selected column or pair), so it changes with the data. It works with no LLM key. If an LLM is configured it may reword each section, but a section is kept only if every number in it exists in the computed results and it contains no causal claim; otherwise the rule-based text is shown. Time Series explains only when a datetime column exists. A collapsible "Numbers this is based on" lists the evidence.

## Mobile and tablet

The layout adapts from 390px phones to desktop: navigation becomes a slide-in drawer (Esc/backdrop closes it), tables and wide controls scroll inside their panel instead of the page, six-option chart selectors become a native picker on phones, the filter panel and record viewer go full screen, buttons and inputs are at least 44px tall on touch devices, and charts resize with smaller margins. On touch screens the Plotly toolbar is hidden and charts do not capture drags, so the page scrolls normally; tapping a bar or point still opens its rows.

## LLM configuration (optional)

Without a key the app runs fully, using deterministic rule-based narratives.

| Variable                               | Meaning                                      |
| -------------------------------------- | -------------------------------------------- |
| `LLM_PROVIDER`                         | `offline` (default), `anthropic` or `openai` |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | used when provider is `anthropic`            |
| `OPENAI_API_KEY`, `OPENAI_MODEL`       | used when provider is `openai`               |

If an LLM answer contains a number that is not in the computed facts, it is retried once and then replaced by the rule-based answer.

Other settings in `backend/.env`: `MAX_UPLOAD_MB` (200), `MAX_ROWS`, `MAX_COLUMNS`, `SAMPLE_SIZE` (100000), `ANOMALY_SAMPLE_SIZE`, `MAX_DATASETS_IN_MEMORY`, `DATASET_TTL_MINUTES`, `CORS_ORIGINS`.

## Architecture

```
CSV -> Loader -> Typed analysis view -> Profiler / Schema roles -> Planner
        -> Tools (quality, numeric, categorical, correlation, relationships,
                  outliers, anomalies, time series)
        -> Aggregator -> Insight engine -> (optional LLM wording) -> Dashboard / Report
```

- **Loader** detects encoding, delimiter and header, tolerates malformed rows, enforces limits. The raw frame is never modified.
- **Typed view** converts numeric-looking and date-looking text, with a coercion report and date-ambiguity warnings.
- **Schema roles:** id, constant, empty, boolean, binary, discrete/continuous numeric, categorical, high-cardinality, text, datetime, plus target-candidate scoring. IDs are never correlated; no chart is drawn blindly per column.
- **Planner** is rule-based and records why each tool ran or was skipped (for example anomalies need at least 3 numeric features and 100 rows; time series needs a datetime column). A failing tool is isolated and does not stop the pipeline.
- **Global filters** (categorical, numeric range, date) are applied on every endpoint, so stats, charts, insights, assistant and report all reflect them and are labelled as filtered.
- **Sampling:** large inputs are analysed on a reproducible sample, with a visible notice and a configurable size.
- **AI Analyst:** a fact store flattens results into citable facts (F1..Fn); answers retrieve by column and topic and cite their facts.

```
backend/app/
  core/        config, errors, filters, dataset store (TTL + LRU)
  ingestion/   loader, coercion
  profiling/   schema roles
  analysis/    quality, numeric, categorical, correlation, relationships,
               outliers, anomalies, timeseries, methodology
  agent/       tools registry, planner, insights, orchestrator
  llm/         providers, grounding validator, fact store, analyst
  reporting/   figures, report builder, HTML / Markdown / PDF exporters
  api/         schemas, services, routes
frontend/src/
  pages/       one file per page; components/, charts/, lib/
```

## API

All under `/api`. Analysis endpoints take `{filters, sample_size, ...}`.

| Endpoint                                                              | Purpose                                                                                          |
| --------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| `GET health`, `config`, `methodology`                                 | status, LLM state, info-icon text                                                                |
| `POST datasets`, `datasets/demo`                                      | upload CSV / load demo                                                                           |
| `GET datasets/{id}/status`                                            | pipeline progress (Uploading, Profiling, Quality, Statistics, Relationships, Outliers, Insights) |
| `POST datasets/{id}/analysis`                                         | full result bundle                                                                               |
| `POST .../distribution`, `categorical`, `relationship`, `correlation` | on-demand views with chart controls                                                              |
| `POST .../outliers/rows`, `anomalies`, `timeseries`, `records`        | row inspection and drill-down                                                                    |
| `GET .../filter-options`, `assistant/suggestions`                     | UI helpers                                                                                       |
| `POST .../assistant`                                                  | grounded Q&A                                                                                     |
| `POST .../report`                                                     | `format` = `html`, `pdf` or `md` (zip with figures)                                              |
| `POST .../explain`                                                    | plain-English explanation for a page (`{page, focus}`)                                           |
| `GET projects`, `GET projects/{id}`                                   | saved analyses, newest first                                                                     |
| `POST projects/{id}/open`                                             | restore a saved analysis                                                                         |
| `DELETE projects/{id}` (or `datasets/{id}`)                           | delete project and its files                                                                     |

Errors always return `{"error": {"code", "title", "detail", "hint"}}`.

## Methods used

Pearson, Spearman, VIF, Cramér's V (bias-corrected), chi-square, ANOVA, Kruskal-Wallis, Mann-Whitney, Cohen's d, eta squared, IQR / z-score / modified z-score, Isolation Forest, Local Outlier Factor, Mahalanobis distance, PCA projection, LOWESS, Kendall trend test, ACF seasonality, robust-z spike detection. Every page has info icons explaining the method, how to read it and its pitfalls.

## Limitations

- Projects are stored locally (SQLite + files) for one user and one backend process; there is no retention limit or automatic pruning, so delete old projects to free disk. Use a proper database and object store for multi-user deployment.
- The LLM check for explanations verifies numbers and causal wording per section; it cannot judge whether a purely qualitative sentence is meaningful, which is why the rule-based text is the default.
- Correlation and association results never imply causation; the UI says so wherever it applies.
- The frontend bundle is large (Plotly); code-splitting per page would reduce first load.
- Upload handling checks size, type and structure, but add authentication and rate limiting before exposing it publicly.
