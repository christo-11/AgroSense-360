# AgroSense-360

AgroSense-360 is a Kerala-focused agriculture workspace with a local-first farmer dashboard, interactive 3D crop plots, Open-Meteo weather, market-rate references, and a local PlantVillage image classifier with an explicitly labelled colour-pattern fallback. Existing account-managed farm records and research tools remain available separately.

The project is **not a launched or production-ready service**. Local farmer features, the Kerala crop catalogue and local admin/farmer accounts use SQLite. This local mode does not bypass authentication or ownership checks on existing `/api/v1` farm and account routes. `VITE_PUBLIC_DEMO` and `PUBLIC_DEMO_MODE` do not authorize public demonstrations, data distribution, or deployment.

## Problem statement

Agricultural decisions depend on trustworthy, locally relevant information, but farm, crop, weather, soil, and market data are often fragmented. AgroSense-360 is being developed as a Kerala-focused platform to bring these capabilities together. Integrations and recommendations are shown as available only when supported by real, verified data; unfinished AI features are not represented as working predictions.

## Geographic scope

The catalogue is structured for all 14 Kerala districts. Idukki and cardamom are the initial pilot focus. District and crop catalogue entries do not imply that a crop is suitable for a district: suitability and agronomic profile data remain pending until supported by reviewed sources.

## Technology stack and architecture

- **Frontend:** React 18, TypeScript, Vite, Recharts, and Three.js / React Three Fiber.
- **Backend:** Python 3.11+, FastAPI, Pydantic Settings, and SQLAlchemy.
- **Data:** PostgreSQL/PostGIS for account-managed platform routes; local SQLite for the farmer workspace, crop catalogue, market cache and local accounts.
- **Authentication:** JWT access tokens with owner-scoped PostgreSQL farm APIs and Argon2-hashed SQLite local accounts.

The browser application calls the FastAPI REST API at `http://127.0.0.1:8000`. Local farmer routes and the local crop catalogue do not require PostgreSQL or Ollama. Optional local sign-in enables administrator-only account and crop management; all local account data is stored in the same SQLite workspace. Existing `/api/v1` routes continue to enforce authentication and ownership and use PostgreSQL/PostGIS through SQLAlchemy. Alembic manages that schema. Optional model-training entry points remain separately gated by dataset approval and provenance requirements.

## Screenshots

Reviewed local-demo captures are in [`docs/screenshots/`](./docs/screenshots/). The selected views are 3840×2400 and show non-identifying sample plots; market cards are clearly labelled with their provenance and source-date limitations, and the data-status view exposes no credential values.

- [Farmer dashboard](./docs/screenshots/01-dashboard.png)
- [Interactive schematic Digital Twin](./docs/screenshots/02-digital-twin.png)
- [Local Copilot answer with KAU source citation](./docs/screenshots/05-ai-copilot.png)
- [Crop recommendations](./docs/screenshots/09-crop-recommendations.png)
- [Soil analysis workflow (review required)](./docs/screenshots/08-soil-analysis-form.png)

Project guides:

- [Proposed local technical preview](./PORTFOLIO_DEMO_GUIDE.md)
- [Local development](./LOCAL_DEVELOPMENT_GUIDE.md)
- [Dataset licensing and provenance](./DATASET_LICENSING_STRATEGY.md)
- [Future product roadmap](./FUTURE_PRODUCT_ROADMAP.md)
- [Deployment requirements](./DEPLOYMENT_GUIDE.md)
- [Research data and dependency inventory](./RESEARCH_DATA_AND_DEPENDENCY_INVENTORY.md)

## What works now

- Responsive React/TypeScript dashboard, light/dark theme, reduced-motion support, navigation, source status, and an interactive Three.js schematic with selectable illustrative plots.
- Local-first farmer workspace with a 16-plot 3D field, crop/date/area/row records persisted in `.agrosense/farmer_workspace.sqlite3`, and click-to-add/remove controls.
- Live Open-Meteo current conditions and five-day forecast with district selection, durable last-reading cache, indicative crop health scores, and contextual weather alerts. If no reading is cached while offline, the interface reports unavailable values rather than inventing weather.
- Nearby Kerala market comparison for six crops, with ₹/kg and ₹/quintal rates. An authorized data.gov.in feed can replace the local reference dataset; locally generated fallback rates are explicitly labelled illustrative and non-live, with no source URL or source date; the official Kerala Ecostat portal is linked only for manual verification.
- SQLite-backed crop catalogue for all 14 Kerala districts, searchable and category-filterable, with source-attributed agronomic reference profiles and district associations explicitly marked as under review for field suitability.
- Local admin/farmer registration and sign-in using Argon2 password hashes and JWTs. Local admins can review accounts and planted plot counts and add, edit or remove catalogue crops; demo accounts and three demo plots seed only when `LOCAL_DEMO_MODE=true`.
- Camera/upload leaf scanner that uses a cached local MobileNetV2 PlantVillage classifier when its optional dependencies and weights are installed; otherwise it explicitly reports colour-pattern fallback. Results are screening suggestions, not a confirmed diagnosis.
- Local AI Copilot answers crop, district, weather, plot-health, and market questions from SQLite records and reports the sources used; it does not require Ollama or a sign-in.
- Gemini Vision requests for Soil Health Cards and leaf screening are disabled in this build because the current Gemini API terms prohibit use in applications directed towards or likely to be accessed by people under 18. Local fallbacks remain available where supported; a bare soil photo never yields numeric soil measurements. The crop recommender combines the existing crop artifact (when all seven model inputs are available) with Kerala district associations, crop-profile pH/soil ranges, selected soil type, and available weather. It reports high/moderate uncertainty and explains the evidence; the general crop dataset is not independently validated for Kerala.
- Five existing local joblib artifacts are catalogued in model status. The crop artifact is used for recommendations; soil, yield and risk artifacts require feature sets this farmer workflow does not currently collect. The market artifact ends in 2025 and is not substituted for the existing live market API or shown as a current forecast.
- The 3D field and dashboard twin use lightweight Three.js terrain, crop models, plot selection, health overlays and responsive controls; the scene remains schematic and does not represent real surveyed terrain.
- Local Research Assistant searches the SQLite crop references and user-uploaded `.txt`, `.md`, and selectable-text `.pdf` files, returning excerpt citations. Upload, list, search, ask, and delete use the same local SQLite workspace.
- FastAPI service with account registration/sign-in, short-lived JWT access tokens, owner-scoped farm and plot CRUD, database readiness, and a farm/plot dashboard summary.
- A server-allowlisted admin overview for account, farm, catalogue, evidence, integration, and model status. Admin accounts are bootstrapped/reset through a one-time CLI and must change the temporary password before private access.
- Authenticated NASA POWER daily-history queries with bounded caching, explicit gridded-estimate labels, and source attribution. Open-Meteo current conditions, hourly forecasts, and seven-day summaries are enabled locally for qualifying non-commercial use and retain CC BY 4.0 attribution.
- A protected AGMARKNET/data.gov.in daily market-price adapter with crop and Kerala district filters, bounded caching, source dates, and no fabricated values. It remains disabled until an API key is configured and the resource-specific reuse terms are confirmed.
- Private local document upload (PDF/Markdown/text), text extraction, chunked lexical retrieval and cited excerpts; Ollama is optional and never downloaded automatically.
- A user-supplied CSV regression/classification workflow for numeric yield targets or categorical suitability/recommendation labels, with group/time holdouts, measured evaluation metrics, per-account model persistence and prediction history. No model or accuracy result is included until the researcher supplies eligible labeled data.
- PostgreSQL/PostGIS model and initial Alembic migration.
- Approval-gated training scripts remain available as separate research tools. Existing artifacts are reused without startup training; application setup and inference do not download datasets or ERA5-Land archives.
- Offline app-shell caching. API responses and farm data are not stored by the service worker.
- Dockerfiles and Compose deployment for the frontend, API, and PostGIS.

## Explicitly not connected

Sentinel Hub image retrieval/processing, SoilGrids requests, NASA GPM/ERA5-Land ingestion, validated crop-suitability recommendations, disease-risk/Hold-or-Sell models, TreeSHAP explanations, and voice/report generation remain unavailable. The optional leaf image classifier is a 38-class PlantVillage model; it does not cover several Kerala crops, and its repository provides no calibration dataset. Softmax scores are not statistically calibrated unless a temperature is fitted on representative held-out data. Live AGMARKNET prices require an API key and verified reuse terms; without them the farmer dashboard labels its fallback as reference data. Local document retrieval returns cited source excerpts; optional Ollama synthesis is not required.

The digital twin is a **schematic scene**, not a farm survey, satellite image, or real terrain. Its plot names are illustrative identifiers only.

## Real-data discovery

See the [agricultural dataset inventory](./DATASET_INVENTORY.md) and [research data/licence inventory](./RESEARCH_DATA_AND_DEPENDENCY_INVENTORY.md) for source, access, licensing, and quality records. Setup does not download datasets. Existing ERA5-Land archives are excluded and are not read by the research modules.

The five existing machine-learning joblib artifacts are retained and reported individually. Only the crop recommendation artifact currently has a supported farmer-workflow input contract; it is used for indicative ranking, never as a calibrated probability or a stand-alone agronomic decision. The other artifacts are not invoked with fabricated or incomplete inputs. No model is retrained during application startup or regular inference.

## Run locally

Requirements: Node.js 22+ and Python 3.11+. The local farmer workspace does not need Docker, PostgreSQL, an Ollama server, or a paid API key.

### Start the local farmer workspace (Windows PowerShell)

Run these commands from the project folder. Use two PowerShell terminals; the API creates and seeds its SQLite workspace automatically.

Create `.env` from the example once if needed:

```powershell
Set-Location 'D:\agrosensi 360\AgroSense-360'
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

**Terminal 1 — FastAPI backend**

```powershell
Set-Location 'D:\agrosensi 360\AgroSense-360'
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload
```

**Terminal 2 — Vite frontend**

```powershell
Set-Location 'D:\agrosensi 360\AgroSense-360'
npm.cmd ci
npm.cmd run dev -- --host 127.0.0.1
```

Open `http://127.0.0.1:5173`. The frontend connects directly to `http://127.0.0.1:8000` (also configured as a Vite `/api` proxy for relative-URL development). Check `http://127.0.0.1:8000/api/health`. Farm plot data and last-known weather/rate responses are stored under `.agrosense`. Weather uses Open-Meteo; its free service terms and attribution requirements apply. The image scanner sends uploads only to this local FastAPI server.

The example `.env` enables `LOCAL_DEMO_MODE=true` and seeds these local-only accounts on the first API request:

| Role | Email | Password |
| --- | --- | --- |
| Admin | `admin@agrosense.local` | `Admin@123` |
| Farmer | `farmer@agrosense.local` | `Farmer@123` |

Use the sign-in button to enter either account; new registrations are farmer-only. The local JWT signing secret is randomly generated and persisted in SQLite when `JWT_SECRET` is blank. These demo credentials are for loopback development only: do not expose the API or Vite server to an untrusted network. For any non-local deployment, set `LOCAL_DEMO_MODE=false`, remove demo accounts from the local database, and configure a private `JWT_SECRET` of at least 32 characters. To disable the local farmer UI, set `VITE_LOCAL_FARMER_MODE=false` and restart Vite. Existing account-managed `/api/v1` features still require a configured PostgreSQL/PostGIS database and valid JWT secret.

No dataset download, model training, or optional research dependency installation is needed for the local farmer workspace. Existing dependencies and artifacts are reused. Run the current frontend tests with `npm.cmd test` and the backend suite with `Push-Location backend; ..\.venv\Scripts\python.exe -m pytest; Pop-Location`.

```powershell
if (-not (Test-Path .env)) {
  Copy-Item .env.example .env
}
$localEnv = Get-Content .env
if (-not ($localEnv | Where-Object { $_ -match '^POSTGRES_PASSWORD=.+$' })) {
  $dbPassword = [guid]::NewGuid().ToString("N")
  $localEnv = $localEnv -replace '^POSTGRES_PASSWORD=.*$', "POSTGRES_PASSWORD=$dbPassword"
}
if (-not ($localEnv | Where-Object { $_ -match '^JWT_SECRET=.{32,}$' })) {
  $jwtSecret = (& python -c "import secrets; print(secrets.token_urlsafe(48))").Trim()
  $localEnv = $localEnv -replace '^JWT_SECRET=.*$', "JWT_SECRET=$jwtSecret"
}
$localEnv | Set-Content .env -Encoding ascii
docker compose up --build -d
docker compose ps
$apiReady = $false
for ($attempt = 0; $attempt -lt 30; $attempt++) {
  try {
    $health = Invoke-RestMethod -Uri http://localhost:8000/health -TimeoutSec 2
    $apiReady = $true
    break
  } catch {
    Start-Sleep -Seconds 2
  }
}
if (-not $apiReady) {
  docker compose logs api
  throw "The API did not become ready; inspect the logs above."
}
$health
```

Open the frontend at `http://localhost:8080` and API docs at `http://localhost:8000/docs`. The API container runs Alembic migrations on startup. The generated `.env` is local-only; never commit it. If `.env` already exists, preserve it and replace any example secrets with private local values rather than overwriting it. Stop the stack with `docker compose down`; the database volume is retained.

For frontend hot reload, first start only the database and API in the same PowerShell session after creating `.env` as above:

```powershell
docker compose up --build -d db api
```

In another PowerShell terminal:

```powershell
npm.cmd ci
$env:VITE_API_URL = "http://localhost:8000"
$env:VITE_PUBLIC_DEMO = "false"
npm.cmd run dev
```

The development frontend is at `http://localhost:5173`. PostgreSQL/PostGIS and migrations are managed by Compose; the API exposes `/health/database` and `/api/v1/dashboard/summary`. Migrations create or add schema objects; do not run a downgrade against a database containing data without a verified backup.

### Optional local leaf-disease model

The scanner does not need these packages to run: without them or cached model weights it returns the explicitly labelled colour-pattern fallback. To enable the local MobileNetV2 model, install dependencies in the same Python environment that runs FastAPI and download the checkpoint once:

```powershell
Push-Location backend
python -m pip install torch transformers
python -c "from transformers import AutoImageProcessor, AutoModelForImageClassification; model='linkanjarad/mobilenet_v2_1.0_224-plant-disease-identification'; AutoImageProcessor.from_pretrained(model); AutoModelForImageClassification.from_pretrained(model)"
Pop-Location
```

The API loads the model with `local_files_only=True`; image inference makes no network/API calls. Restart the API after installing packages, downloading weights, or changing the model configuration. `PLANT_DISEASE_MODEL_PATH` can point to a local model directory or the cached model ID. Optional `PLANT_DISEASE_TEMPERATURE` applies temperature scaling only when its value is fitted on a representative, held-out labelled set; otherwise the returned score is unscaled softmax and explicitly labelled as such. The checkpoint's model card self-reports 38 PlantVillage classes and 95.41% accuracy, but does not publish calibration data and marks its licence as `other`; review the checkpoint terms before use. Its classes do not include important Kerala crops such as black pepper, banana, coconut, rubber, rice, or cardamom. Treat results as preliminary screening and verify with a local Krishi Bhavan officer.

To fit the temperature on a local held-out image set, place images in subfolders named exactly as the model's class labels (at least five images per class, with at least two classes), then run from `backend`:

```powershell
python -m app.plant_disease_calibration "D:\datasets\plant-disease-validation"
```

The command reports a temperature but does not edit `.env` or transmit validation images. Add the reported value as `PLANT_DISEASE_TEMPERATURE=<value>` in the backend environment and restart the API.

### Local Copilot and Research Assistant

When `VITE_LOCAL_FARMER_MODE=true` (or after local account sign-in), AI Copilot and Research Assistant work without PostgreSQL, Ollama, or an account gate. `POST /api/copilot/ask` grounds responses in crop profiles, district associations, planted plots, cached/live weather and market-rate records, and returns source labels. Copilot is local retrieval and templated guidance, not a generative model or a validated agronomic decision system.

The local Research Assistant uses `GET /api/research/docs`, `POST /api/research/docs`, `DELETE /api/research/docs/{id}`, and `POST /api/research/ask`. Uploaded `.txt`, `.md`, and `.pdf` files are stored with extracted text and original bytes in `.agrosense/farmer_workspace.sqlite3` (10 MiB/file maximum). PDF extraction requires selectable text; scanned-image OCR and password-protected PDFs are not supported. Crop profiles and district associations remain searchable even before a document is uploaded. Local records are stored on the backend host and are not encrypted at rest; do not upload sensitive documents.

### Private research tools

Weather is shown on each saved plot; farmers do not enter coordinates or weather parameters. Select the plot location through the browser's location permission. Current conditions, hourly forecasts, and daily seven-day summaries use Open-Meteo model estimates only when `OPEN_METEO_NONCOMMERCIAL_ENABLED=true` is enabled for qualifying non-commercial use; they are not direct station observations and include CC BY 4.0 attribution. Current and forecast data are cached in process (10 minutes). Optional date/time lookups use the official NASA POWER daily point API for historical estimates through two days ago, or the hourly Open-Meteo forecast for the next seven days. NASA values are gridded estimates, not station observations. The separate monthly climate research endpoint remains available through the API, but is no longer a farmer-facing navigation tab.

Open-Meteo access is disabled by default. This local configuration has `OPEN_METEO_NONCOMMERCIAL_ENABLED=true`; keep it enabled only when the intended use qualifies under the [free API terms](https://open-meteo.com/en/terms); the free service is non-commercial and API data require CC BY 4.0 attribution. The setting is optional in local startup; do not enable it for commercial use. No API key or automatic model download is involved.

Current and forecast condition descriptions are derived from Open-Meteo's WMO weather codes. Daily mean humidity is calculated from that day's hourly forecast estimates; all displayed weather remains model output, not a station observation.

Market prices target the Government of India AGMARKNET daily mandi resource through the [data.gov.in API](https://www.data.gov.in/resource/current-daily-price-various-commodities-various-markets-mandi). Prices are daily reported records, not real-time quotes, and missing values are never estimated. The official [catalog entry](https://www.data.gov.in/catalog/current-daily-price-various-commodities-various-markets-mandi) identifies AGMARKNET as the source and states that the resource is released under NDSAP; the [Government Open Data License](https://data.gov.in/Godl) requires attribution and includes reuse conditions and exclusions. In the latest API check, the locally configured key returned national records and the documented fields (`state`, `district`, `market`, `commodity`, `variety`, `grade`, `arrival_date`, `min_price`, `max_price`, `modal_price`), but a Kerala-filtered request returned zero rows. The API field metadata did not identify the price unit. Therefore `AGMARKNET_REUSE_CONFIRMED` remains false, the live adapter stays disabled, and the UI continues to show illustrative local reference rates without a claimed source date or source URL. The official [Kerala Ecostat Market Intelligence dashboard](https://ecostat.kerala.gov.in/mi-prices-dashboard) is linked for manual checking only; no documented dataset API or dataset-specific reuse permission was found, so its data are not integrated. Recheck Kerala coverage and the source-reported unit before enabling live display.

Install the research dependencies and start the backend from PowerShell:

```powershell
Push-Location backend
..\.venv\Scripts\python.exe -m pip install -r requirements-research.txt
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In another terminal, start the existing frontend:

```powershell
$env:VITE_API_URL = "http://localhost:8000"
npm.cmd run dev -- --host localhost
```

The separate authenticated `/api/v1/research` routes retain their account-scoped document and optional ML workflow. Those routes may store documents under `.agrosense/research_documents`, and are distinct from the local SQLite Research Assistant described above. Any suitability result remains withheld while its sources and measurements are unverified.

The research ML form accepts the user's own labeled CSV (max 20 MiB, 50,000 rows, 30 features). Choose numeric regression (e.g. yield) or classification (e.g. reviewed suitability classes), provide the exact source/licence, and use a group column (e.g. farm) or time column for the leakage-aware holdout. Training requires explicit rights confirmation. Model artifacts and prediction history remain under `.agrosense/research_models`; the CSV itself is not retained. Metrics are computed from the actual holdout and do not establish suitability, causation, or production performance. No synthetic training data are bundled.

Farm and plot routes require a bearer token. Register at `/api/v1/auth/register`, obtain a token at `/api/v1/auth/token`, then use the protected `/api/v1/farms` and nested `/api/v1/farms/{farm_id}/plots` endpoints. Plot records store the crop catalogue ID, area and unit, and location coordinates. Polygon boundaries remain optional for existing API clients; where supplied, they are GeoJSON in WGS84 (longitude/latitude), validated for ring closure, coordinate ranges and PostGIS geometry topology.

### Kerala agricultural catalogue

The agricultural master migration adds districts, crop categories, crops, crop profiles, crop varieties, source references, and district-crop suitability records. It seeds the 14 Kerala districts, the four requested crop categories, and the requested crop names. Initial crop profiles contain no agronomic measurements and are marked `pending`; no district-crop suitability associations are preloaded. A missing association means “not yet assessed,” not unsuitable.

The read APIs are `GET /api/v1/districts`, `GET /api/v1/crop-categories`, `GET /api/v1/crops`, `GET /api/v1/crops/{crop_id}`, `GET /api/v1/crops/{crop_id}/profile`, `GET /api/v1/crops/{crop_id}/varieties`, and `GET /api/v1/districts/{district_id}/crops`. List endpoints return `{items, total, limit, offset}` and cap `limit` at 100.

`GET /api/v1/agricultural-research/idukki-black-pepper` reports the current verified profile/association and missing-evidence blockers. It does not generate a suitability claim or yield estimate. Kerala Ecostat EARAS reports, SoilGrids, IMD gridded rainfall and their rights/access limits are tracked in the [research data/licence inventory](./RESEARCH_DATA_AND_DEPENDENCY_INVENTORY.md).

Catalog administration uses the comma-separated `AGRICULTURAL_ADMIN_EMAILS` environment variable. Only authenticated users whose email is on that allowlist can create/update crops, profiles, varieties, source references, or district-crop associations. Leave the setting empty to disable catalog administration. Marking profile, variety, or district suitability data verified requires at least one source reference. The API records references and does not fetch arbitrary source URLs.

To securely create the initial admin account, add the intended owner's email to `AGRICULTURAL_ADMIN_EMAILS` in the local `.env`, then recreate the API with `docker compose up -d api`. Generate a one-time password from a local PowerShell window; it is printed only by this command and is not stored in `.env` or source:

```powershell
$env:ADMIN_BOOTSTRAP_EMAIL = Read-Host "Admin email (must match AGRICULTURAL_ADMIN_EMAILS)"
docker compose exec -e ADMIN_BOOTSTRAP_EMAIL api python -m app.bootstrap_admin
Remove-Item Env:\ADMIN_BOOTSTRAP_EMAIL
```

Sign in immediately with the printed username and temporary password; the API blocks private/admin routes until a new password is chosen. For an existing allowlisted account, use the same command with `--reset` to issue a fresh temporary password and require another change. Public registration is blocked for allowlisted admin addresses.

```powershell
$env:ADMIN_BOOTSTRAP_EMAIL = Read-Host "Admin email (must match AGRICULTURAL_ADMIN_EMAILS)"
docker compose exec -e ADMIN_BOOTSTRAP_EMAIL api python -m app.bootstrap_admin --reset
Remove-Item Env:\ADMIN_BOOTSTRAP_EMAIL
```

The catalogue UI reads only these APIs. Pending profile fields are left blank and pending district associations are explicitly not recommendations. Source citations and suitability need human verification before publishing any agronomic guidance.

The new plot/admin migration adds optional plot metadata, allows location-only plot records, and adds a first-login password-change flag; existing plot boundaries are preserved. The agricultural catalogue migration has a downgrade for schema rollback, but it drops catalog tables and their contents. Do not downgrade after catalog data has been entered; use a forward-fix migration instead.

Run backend tests without PostgreSQL using an isolated in-memory SQLite test database:

```powershell
Push-Location backend
..\.venv\Scripts\python.exe -m pytest
Pop-Location
```

### Hosted PostgreSQL/PostGIS verification

The local workspace does not currently have PostgreSQL or a running Docker daemon. A free Supabase project is one hosted option: its current Free plan includes a 500 MB database and pauses projects after one week of inactivity. See [Supabase pricing](https://supabase.com/pricing). Enable PostGIS in the project's **Database → Extensions** page and keep it in the `extensions` schema, as described in the [Supabase PostGIS guide](https://supabase.com/docs/guides/database/extensions/postgis).

For an IPv4-only machine, use **Connect → Session pooler** and copy the host and username exactly from the dashboard. Supabase documents the shared session pooler as IPv4 reachable; direct Free-plan connections are IPv6. See [Supabase connection options](https://supabase.com/docs/guides/database/connecting-to-postgres). Store the connection string only in the root `.env` file; do not paste it into chat or commit it. The URL form for this app is:

```text
postgresql+psycopg://<POOLER_USER>:<URL_ENCODED_PASSWORD>@<POOLER_HOST>:5432/postgres?sslmode=require&options=-csearch_path%3Dextensions%2Cpublic
```

Use the pooler values from **Connect**, URL-encode reserved characters in the password, and keep `options` so PostGIS types/functions installed in `extensions` resolve for the app and migrations. Generate a separate `JWT_SECRET` of at least 32 random characters in `.env`.

Before migrating, use Supabase's SQL editor to verify the extension and ensure the new project has no conflicting AgroSense tables:

```sql
SELECT e.extname, e.extversion, n.nspname AS extension_schema
FROM pg_extension AS e
JOIN pg_namespace AS n ON n.oid = e.extnamespace
WHERE e.extname = 'postgis';

SELECT to_regclass('public.alembic_version') AS migration_table,
       to_regclass('public.users') AS users_table,
       to_regclass('public.farms') AS farms_table,
       to_regclass('public.plots') AS plots_table;

SELECT extensions.ST_SRID(
  extensions.ST_SetSRID(extensions.ST_MakePoint(0, 0), 4326)
);
```

Use a fresh project or stop if those table names already belong to existing data. From the backend directory, inspect the current migration revision and apply the additive migrations:

```powershell
..\.venv\Scripts\python.exe -m alembic current
..\.venv\Scripts\python.exe -m alembic upgrade head
```

Then run the same API suite against that migrated database. The test fixture checks the PostGIS extension, spatial function search path, and expected migration revision; it does not create or drop the database schema. It cleans up only its uniquely named test accounts:

```powershell
$env:AGROSENSE_TEST_DATABASE_URL = (& ..\.venv\Scripts\python.exe -c "from app.config import Settings; print(Settings().database_url_value)").Trim()
..\.venv\Scripts\python.exe -m pytest -q
Remove-Item Env:AGROSENSE_TEST_DATABASE_URL
```

The command captures the configured URL into an environment variable without printing it. The SQLite test mode remains the default when `AGROSENSE_TEST_DATABASE_URL` is unset.

## Docker Compose configuration

For local use, keep `.env` secrets private and do not expose the database port. The frontend is served on port 8080 and the API on port 8000.

`VITE_PUBLIC_DEMO` and `PUBLIC_DEMO_MODE` only change technical interface and route behavior; they do not grant source-owner permission or project-owner authorization. Public demonstration, data distribution, and deployment are currently NOT AUTHORIZED. Keep both flags `false` and do not expose endpoints.

## Commercial dataset approval gate

The resource-level commercial review is recorded in `data/metadata/source_inventory.json`; the source findings and status definitions are in `DATASET_INVENTORY.md`. Current commercial candidates are `BLOCKED` or `CONDITIONAL`; **none is approved or acquired**. Portfolio-only statuses are separate. A public URL or a general website license does not constitute resource approval.

The `backend/scripts/dataset_governance.py` gate is called by both ML training entry points. It rejects every status other than `APPROVED`, requires a complete resource/license/rights review signed by an allowlisted reviewer, and requires a separate provenance manifest whose source, version, license, local input path, retrieval timestamp, and SHA-256 digest match the training input. Directory digests are computed in streaming order to limit memory use. There is no `--force` bypass.

For controlled administrative review, configure `DATASET_REVIEWER_EMAILS` and a private `DATASET_APPROVAL_HMAC_KEY` in the local `.env` or secret manager. Keep the signing key private and do not commit `.env`. The review command records a status only for an allowlisted reviewer:

```powershell
python backend\scripts\review_dataset.py --dataset-id "actual-inventory-id" --status CONDITIONAL --reviewer reviewer@example.org --reason "Terms require further verification"
```

Changing a source to `APPROVED` also requires the resource entry to contain the exact resource and download/API URLs, license and evidence links, verified commercial permission, cleared third-party rights, attribution/share-alike/redistribution terms, no unresolved concerns, and known Kerala/crop scope. The HMAC signature makes manual edits to an approved review fail validation; approval changes should be made by an authorized reviewer and committed through the repository's protected review process. An approval does not by itself establish training readiness: acquisition, data-quality review, geographic/crop relevance, and a matching provenance manifest are also required.

No training dataset or validated model is bundled. Open-Meteo remains unsuitable for commercial use on its free service, and is disabled by default; its opt-in is limited to qualifying non-commercial research. FAOSTAT access and licensing, PlantVillage and PlantDoc image rights remain conditional on resource-specific review.

### Local Kerala MobileNetV2 fine-tuning

`backend\scripts\train_kerala_mobilenetv2.py` fine-tunes a local MobileNetV2 classifier from an already acquired and approved image dataset; it does not fetch datasets. Organize exact class labels identically under both splits, for example:

```text
leaf-data\
  train\
    Healthy Mango Plant\
    Mango with Anthracnose\
    Unknown - Unsupported or Non-Leaf\
  val\
    Healthy Mango Plant\
    Mango with Anthracnose\
    Unknown - Unsupported or Non-Leaf\
```

Add any other supported Kerala crops and optional PlantVillage labels as one exact-label folder per class in **both** splits. PlantVillage class names must match the model config labels. Before training, the source must have signed `APPROVED` licensing, provenance, quality, and relevance records in the dataset governance inventory. The explicit `--rights-confirmed` attestation is additionally required and does not bypass that gate. No dataset is currently approved for these project-specific workflows.

After the source is approved and its provenance manifest matches the complete `leaf-data` directory, run:

```powershell
python backend\scripts\train_kerala_mobilenetv2.py --data-dir D:\data\leaf-data --dataset-id "approved-inventory-id" --provenance D:\data\leaf-data.provenance.json --rights-confirmed
```

The default output is `backend\models\agrosense_kerala_v1`. Set `PLANT_DISEASE_MODEL_PATH=./backend/models/agrosense_kerala_v1` in the project `.env`. From the `backend` directory, fit temperature scaling on the held-out split and set the printed value as `PLANT_DISEASE_TEMPERATURE`:

```powershell
python -m app.plant_disease_calibration D:\data\leaf-data\val
```

Training metrics describe that validation split only; they do not establish independent agronomic validation or production readiness. Keep the existing default PlantVillage model configured until an approved model has been evaluated for intended use.

## ML workflow boundaries

The Research assistant's optional CSV workflow accepts user-provided labeled data after the user confirms research-use rights and records the source and licence. It uses a group or temporal holdout and reports measured metrics for that one split. This confirmation is not a project source approval, and the metrics are not independent scientific validation, agronomic evidence, or production readiness. Do not train on the project's existing ERA5-Land archives: the governance and quality assessments reject them for training.

The separate soil and crop-image training scripts are not part of the Research assistant workflow. Do not run them unless their exact datasets have passed the repository's signed approval, provenance, quality, and relevance gates. Their current random split strategies are not leakage-safe; they must be replaced with task-appropriate spatial/group and temporal evaluation before those workflows can be considered for use. No dataset is currently approved for these project-specific training workflows, and no model is claimed to be trained or validated.
