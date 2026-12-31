# AgroSense-360 LinkedIn post draft

## Post text

Farm decisions often require piecing together plot records, weather, soil notes, crop guidance, and market information from separate places. I built AgroSense-360 to bring those workflows into one Kerala-focused farmer workspace and show where each result comes from and what it can support.

The application combines a responsive React and TypeScript dashboard, a Three.js interactive schematic Digital Twin, FastAPI services, a local SQLite farmer workspace, attributed Open-Meteo weather, and crop recommendations that combine an existing Random Forest artifact with district crop associations and available soil and weather parameters. A local retrieval Copilot answers from cited crop and farm records.

Verified in this release:
- Production frontend build completed successfully.
- Automated tests: 187 passed (157 backend and 30 frontend across 7 frontend test files).
- Direct Open-Meteo response for Ernakulam was verified at 2026-12-31 02:38 UTC (model timestamp 02:30 UTC): 27.3 degrees Celsius, 75% relative humidity, 0.0 mm precipitation, and 3.4 km/h wind. These are model estimates, not station observations, and the app includes CC BY 4.0 attribution.
- Existing crop recommendation artifact returned five ranked candidates for an Ernakulam sample input. The result was explicitly high uncertainty; scores are not calibrated probabilities and are not an accuracy claim.
- Local Copilot returned cited SQLite references in a smoke check.

Market transparency matters: the configured AGMARKNET API key returned national records, but the Kerala filter returned none, and the API response metadata did not identify the price unit. Live Kerala prices remain disabled. Local fallback rates are labelled illustrative and non-live, with no source date or source URL. Kerala Ecostat publishes a market-intelligence dashboard, but I found no documented API or dataset-specific reuse permission, so the project links it only for manual checking and does not scrape it. Sources: [AGMARKNET catalog](https://www.data.gov.in/catalog/current-daily-price-various-commodities-various-markets-mandi), [Government Open Data License](https://data.gov.in/Godl), and [Kerala Ecostat Market Intelligence](https://ecostat.kerala.gov.in/mi-prices-dashboard).

The scope is intentionally clear. The 3D field is schematic, not surveyed terrain. Four other existing ML artifacts are catalogued but are not wired to farmer-facing inference. Gemini Vision calls are disabled under the current provider age and audience terms; no Gemini request was made. Bare soil photos do not yield numeric soil measurements, and no validated disease diagnosis model is deployed. The hosted database is not configured; the local SQLite workspace works.

GitHub: https://github.com/christo-11/AgroSense-360

#AgriTech #DigitalAgriculture #PrecisionAgriculture #FarmerTools #MachineLearning #ExplainableAI #KeralaAgriculture

## Selected media

1. `docs/screenshots/01-dashboard.png` ? fresh 3840 by 2400 dashboard capture with local sample plots and timestamped weather
2. `docs/screenshots/02-digital-twin.png` ? interactive schematic field twin
3. `docs/screenshots/05-ai-copilot.png` ? local answer with source citations
4. `docs/screenshots/08-soil-analysis-form.png` ? soil workflow with review-required handling
5. `docs/screenshots/09-crop-recommendations.png` ? ranked guidance with uncertainty and evidence notes

## Privacy and accuracy review

Selected images were reviewed for visible credentials, contact details, and identifiable farmer records. The fresh dashboard capture uses a separate empty browser profile and non-identifying sample plots. No API-key value, private database, or personal record is included. No accuracy percentage is claimed. The market screenshot is excluded because it predates the corrected source-date labelling.

## Publication state and blockers

The post and selected screenshots are prepared for manual review. LinkedIn browser automation is unavailable in this session, so I could not open the authenticated composer or attach files. The reviewed commits were pushed to the verified public repository `christo-11/AgroSense-360`. LinkedIn remains unpublished; the post is ready for manual review and attachment.
