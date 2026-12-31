import {
  AlertTriangle,
  Camera,
  Check,
  CloudRain,
  Download,
  LoaderCircle,
  MapPin,
  RefreshCw,
  Sprout,
  Trash2,
  TrendingDown,
  TrendingUp,
  Upload,
  Wind,
  Volume2,
  X,
} from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ChangeEvent, FormEvent } from "react";
import {
  api,
  ApiError,
  type CropDiagnosis,
  type FarmerMarketRatesResponse,
  type FarmerPlot,
  type FarmerWeatherResponse,
  type Crop,
  type LocalAccount,
  type SoilAnalysisResponse,
  type SoilType,
} from "../api";
import { useLanguage } from "../i18n/LanguageContext";
import { useVoiceAssistant } from "../hooks/useVoiceAssistant";
import type { TranslationKey } from "../i18n/translations";

const DISTRICTS = ["Ernakulam", "Idukki", "Wayanad", "Thrissur", "Kottayam"];
const KERALA_DISTRICTS = [
  "Alappuzha", "Ernakulam", "Idukki", "Kannur", "Kasaragod", "Kollam",
  "Kottayam", "Kozhikode", "Malappuram", "Palakkad", "Pathanamthitta",
  "Thiruvananthapuram", "Thrissur", "Wayanad",
];
const FieldScene = lazy(() => import("./FarmerFieldScene"));

function messageOf(error: unknown, fallback: string) {
  return error instanceof ApiError || error instanceof Error ? error.message : fallback;
}

function soilTypeLabel(soilType: SoilType, t: (key: TranslationKey) => string) {
  const labels: Record<SoilType, TranslationKey> = {
    coastal_sandy: "coastalSandy",
    laterite: "laterite",
    alluvial: "alluvial",
    loamy: "loamy",
    wetland_clay: "wetlandClay",
    unknown: "notTested",
  };
  return t(labels[soilType]);
}

const SOIL_FARMING_KEYS: Record<
  SoilType,
  readonly [TranslationKey, TranslationKey, TranslationKey]
> = {
  coastal_sandy: ["coastalSandyFarming1", "coastalSandyFarming2", "coastalSandyFarming3"],
  laterite: ["lateriteFarming1", "lateriteFarming2", "lateriteFarming3"],
  alluvial: ["alluvialFarming1", "alluvialFarming2", "alluvialFarming3"],
  loamy: ["loamyFarming1", "loamyFarming2", "loamyFarming3"],
  wetland_clay: ["wetlandClayFarming1", "wetlandClayFarming2", "wetlandClayFarming3"],
  unknown: ["unknownSoilFarming1", "unknownSoilFarming2", "unknownSoilFarming3"],
};

function plotLocation(plot: FarmerPlot) {
  return [plot.panchayath, plot.block_name, plot.district].filter(Boolean).join(" · ");
}

function FieldPanel({
  plots,
  weather,
  crops,
  district,
  onRefresh,
}: {
  plots: FarmerPlot[];
  weather: FarmerWeatherResponse | null;
  crops: Crop[];
  district: string;
  onRefresh: () => void;
}) {
  const { language, t } = useLanguage();
  const [selectedSlot, setSelectedSlot] = useState<number | null>(null);
  const [crop, setCrop] = useState("");
  const [plantedDate, setPlantedDate] = useState(new Date().toISOString().slice(0, 10));
  const [area, setArea] = useState("0.25");
  const [areaUnit, setAreaUnit] = useState<"acres" | "hectares">("acres");
  const [rowInfo, setRowInfo] = useState("Row 1");
  const [plotDistrict, setPlotDistrict] = useState(district);
  const [blockName, setBlockName] = useState("");
  const [panchayath, setPanchayath] = useState("");
  const [soilType, setSoilType] = useState<SoilType | "">("");
  const [soilPh, setSoilPh] = useState("");
  const [soilNitrogen, setSoilNitrogen] = useState("");
  const [soilPhosphorus, setSoilPhosphorus] = useState("");
  const [soilPotassium, setSoilPotassium] = useState("");
  const [soilRecommendation, setSoilRecommendation] = useState<Awaited<ReturnType<typeof api.recommendSoilCrops>> | null>(null);
  const [soilRecommendationLoading, setSoilRecommendationLoading] = useState(false);
  const [soilRecommendationError, setSoilRecommendationError] = useState("");
  const recommendationRequestId = useRef(0);
  const [soilNotes, setSoilNotes] = useState("");
  const [soilAnalysis, setSoilAnalysis] = useState<SoilAnalysisResponse | null>(null);
  const [soilAnalysisLoading, setSoilAnalysisLoading] = useState(false);
  const [soilAnalysisError, setSoilAnalysisError] = useState("");
  const [soilRecommendationRefresh, setSoilRecommendationRefresh] = useState(0);
  const autoCropSelectionPending = useRef(false);
  const soilFileInputRef = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const selectedPlot = plots.find((plot) => plot.grid_slot === selectedSlot);
  const selectedHealth = selectedPlot && weather?.plant_health.find((item) => item.plot_id === selectedPlot.id);
  const healthLabel = selectedHealth?.status ?? "unavailable";

  useEffect(() => {
    if (!crops.some((item) => item.common_name === crop)) {
      setCrop(crops[0]?.common_name ?? "");
    }
  }, [crop, crops]);

  useEffect(() => {
    setPlotDistrict(district);
  }, [district]);

  useEffect(() => {
    const requestId = ++recommendationRequestId.current;
    if (selectedSlot === null) {
      setSoilRecommendation(null);
      setSoilRecommendationLoading(false);
      return;
    }

    const enteredPh = soilPh.trim() ? Number(soilPh) : null;
    setSoilRecommendation(null);
    setSoilRecommendationLoading(true);
    setSoilRecommendationError("");
    const timer = window.setTimeout(() => {
      void api.recommendSoilCrops({
        district: plotDistrict,
        block_name: blockName.trim() || null,
        panchayath: panchayath.trim() || null,
        soil_type: soilType || null,
        soil_ph: enteredPh !== null && Number.isFinite(enteredPh) ? enteredPh : null,
        nitrogen: soilNitrogen.trim() ? Number(soilNitrogen) : null,
        phosphorus: soilPhosphorus.trim() ? Number(soilPhosphorus) : null,
        potassium: soilPotassium.trim() ? Number(soilPotassium) : null,
        temperature_c: weather?.current.temperature_c ?? null,
        humidity_percent: weather?.current.humidity_percent ?? null,
        rainfall_mm: weather?.current.rainfall_mm ?? null,
        language,
      }).then((result) => {
        if (recommendationRequestId.current === requestId) {
          setSoilRecommendation(result);
          if (autoCropSelectionPending.current) {
            const recommendedCrop = result.recommended_crops[0];
            if (recommendedCrop && crops.some((item) => item.common_name === recommendedCrop)) {
              setCrop(recommendedCrop);
            }
            autoCropSelectionPending.current = false;
          }
        }
      }).catch(() => {
        if (recommendationRequestId.current === requestId) {
          setSoilRecommendationError(t("soilRecommendationUnavailable"));
        }
      }).finally(() => {
        if (recommendationRequestId.current === requestId) {
          autoCropSelectionPending.current = false;
          setSoilRecommendationLoading(false);
        }
      });
    }, 250);
    return () => window.clearTimeout(timer);
  }, [blockName, crops, language, panchayath, plotDistrict, selectedSlot, soilNitrogen, soilPh, soilPhosphorus, soilPotassium, soilRecommendationRefresh, soilType, t, weather]);

  async function savePlot(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api.createFarmerPlot({
        crop,
        planted_date: plantedDate,
        area: Number(area),
        area_unit: areaUnit,
        row_info: rowInfo.trim(),
        district: plotDistrict,
        block_name: blockName.trim() || null,
        panchayath: panchayath.trim() || null,
        soil_type: soilType || null,
        soil_ph: soilPh ? Number(soilPh) : null,
        soil_notes: soilNotes.trim() || null,
      });
      setSelectedSlot(null);
      onRefresh();
    } catch (reason) {
      setError(messageOf(reason, "The crop plot could not be saved."));
    } finally {
      setBusy(false);
    }
  }

  async function analyzeSoilFile(event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget;
    const file = input.files?.[0] ?? null;
    input.value = "";
    if (!file) return;
    setSoilAnalysisLoading(true);
    setSoilAnalysisError("");
    try {
      const result = await api.analyzeSoil(file);
      setSoilAnalysis(result);
      autoCropSelectionPending.current = result.soil_type !== "unknown";
      setSoilType(result.soil_type);
      if (result.soil_type !== "unknown") {
        setSoilRecommendationRefresh((refresh) => refresh + 1);
      }
      if (result.input_kind === "soil_health_card" && result.soil_ph !== null) {
        setSoilPh(String(result.soil_ph));
      }
      const nutrientNotes = [
        ["N", result.nitrogen_note],
        ["P", result.phosphorus_note],
        ["K", result.potassium_note],
        ["Organic carbon", result.organic_carbon_note],
      ]
        .filter((entry): entry is [string, string] => Boolean(entry[1]))
        .map(([label, note]) => `${label}: ${note}`);
      setSoilNotes(nutrientNotes.join("\n"));
    } catch (reason) {
      setSoilAnalysisError(messageOf(reason, "The soil file could not be analyzed. Enter values manually."));
    } finally {
      setSoilAnalysisLoading(false);
    }
  }

  function skipSoilAnalysis() {
    setSoilAnalysis(null);
    setSoilAnalysisError("");
    setSoilType("");
    setSoilPh("");
    setSoilNitrogen("");
    setSoilPhosphorus("");
    setSoilPotassium("");
    setSoilNotes("");
  }

  async function removePlot() {
    if (!selectedPlot) return;
    setBusy(true);
    setError("");
    try {
      await api.deleteFarmerPlot(selectedPlot.id);
      setSelectedSlot(null);
      onRefresh();
    } catch (reason) {
      setError(messageOf(reason, "The crop plot could not be removed."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <article id="farmer-field" className="farmer-card farmer-field-card">
      <div className="farmer-card-heading">
        <div>
          <span className="farmer-kicker"><MapPin size={14} /> {t("fieldIntelligence")}</span>
          <h2>{t("selectedPlotPrompt")}</h2>
          <p>{t("fieldLocalSave")}</p>
        </div>
        <button className="farmer-icon-button" type="button" aria-label={t("refreshFieldPlots")} onClick={onRefresh}>
          <RefreshCw size={16} />
        </button>
      </div>
      <div className="farmer-field-layout">
        <div className="farmer-scene">
          <Suspense fallback={<div className="farmer-scene-loading" role="status">{t("loading3dField")}</div>}>
            <FieldScene plots={plots} weather={weather} selectedSlot={selectedSlot} onSelect={setSelectedSlot} />
          </Suspense>
          <div className="farmer-scene-note">{t("schematicField")}</div>
        </div>
        <div className="farmer-plot-details" aria-live="polite">
          <div className="farmer-legend">
            <span><i className="health-cyan" /> Healthy</span>
            <span><i className="health-amber" /> {t("watch")}</span>
            <span><i className="health-red" /> {t("stress")}</span>
          </div>
          {selectedPlot ? (
            <div className="farmer-plot-summary">
              <span className="farmer-kicker">PLOT {String(selectedPlot.grid_slot + 1).padStart(2, "0")}</span>
              <h3>{selectedPlot.crop}</h3>
              <p>{t("planted")} {selectedPlot.planted_date} · {selectedPlot.area} {selectedPlot.area_unit === "acres" ? t("acres") : t("hectares")}</p>
              <p>{selectedPlot.row_info}</p>
              {plotLocation(selectedPlot) && <p className="farmer-plot-location">{plotLocation(selectedPlot)}</p>}
              {(selectedPlot.soil_type || selectedPlot.soil_ph !== null && selectedPlot.soil_ph !== undefined) && (
                <div className="farmer-soil-badges">
                  {selectedPlot.soil_type && (
                    <span>{soilTypeLabel(selectedPlot.soil_type, t)}</span>
                  )}
                  {selectedPlot.soil_ph !== null && selectedPlot.soil_ph !== undefined && (
                    <span>pH {selectedPlot.soil_ph.toFixed(1)}</span>
                  )}
                </div>
              )}
              {selectedPlot.soil_notes && (
                <p className="farmer-soil-plot-notes">{selectedPlot.soil_notes}</p>
              )}
              {selectedHealth?.score !== null && selectedHealth?.score !== undefined ? (
                <div className={`health-score health-${healthLabel}`}>
                  <strong>{selectedHealth.score}</strong><span> / 100 {t("indicativePlantHealth")}</span>
                </div>
              ) : (
                <p className="farmer-muted">{t("healthWeatherAvailable")}</p>
              )}
              <button className="farmer-button farmer-danger-button" type="button" onClick={() => void removePlot()} disabled={busy}>
                <Trash2 size={15} /> {t("removeCrop")}
              </button>
            </div>
          ) : selectedSlot !== null ? (
            <form className="farmer-form" onSubmit={(event) => void savePlot(event)}>
              <span className="farmer-kicker">{t("newPlot")} {String(selectedSlot + 1).padStart(2, "0")}</span>
              <div className="farmer-form-location">
                <label>{t("district")}
                  <select value={plotDistrict} onChange={(event) => setPlotDistrict(event.target.value)}>
                    {KERALA_DISTRICTS.map((name) => <option key={name}>{name}</option>)}
                  </select>
                </label>
                <label>{t("blockName")}
                  <input maxLength={100} value={blockName} onChange={(event) => setBlockName(event.target.value)} placeholder={t("blockPlaceholder")} />
                </label>
                <label>{t("panchayath")}
                  <input maxLength={100} value={panchayath} onChange={(event) => setPanchayath(event.target.value)} placeholder={t("panchayathPlaceholder")} />
                </label>
              </div>
              <section className="farmer-soil-assist" aria-label={t("soilCardUpload")}>
                <div>
                  <strong>{t("soilCardUpload")}</strong>
                  <p>{t("soilPhotoIntro")}</p>
                </div>
                <input
                  ref={soilFileInputRef}
                  className="farmer-soil-file-input"
                  type="file"
                  accept="image/jpeg,image/png,image/webp,application/pdf,.jpg,.jpeg,.png,.webp,.pdf"
                  capture="environment"
                  aria-label={t("soilCardUpload")}
                  onChange={(event) => void analyzeSoilFile(event)}
                />
                <button
                  className="farmer-button farmer-secondary-button"
                  type="button"
                  onClick={() => soilFileInputRef.current?.click()}
                  disabled={soilAnalysisLoading}
                >
                  {soilAnalysisLoading
                    ? <LoaderCircle className="farmer-spin" size={14} />
                    : <Upload size={14} />}
                  {t("soilCardUpload")}
                </button>
                <button className="farmer-link-button farmer-soil-skip" type="button" onClick={skipSoilAnalysis}>
                  {t("skipManual")}
                </button>
                {soilAnalysisLoading && (
                  <p className="farmer-state" role="status">
                    <LoaderCircle className="farmer-spin" size={14} /> {t("checkingPhoto")}
                  </p>
                )}
                {soilAnalysisError && <p className="farmer-error" role="alert">{soilAnalysisError}</p>}
              </section>
              <section className="farmer-soil-result" aria-live="polite">
                <div className="farmer-soil-result-header">
                  <strong>{t("detectedSoilType")}</strong>
                  <span className="farmer-soil-type-badge">{soilTypeLabel(soilType || "unknown", t)}</span>
                </div>
                {soilAnalysis ? (
                  <div
                    className={`farmer-soil-review ${soilAnalysis.analysis_mode === "unavailable" ? "farmer-soil-review-unavailable" : ""}`}
                    role="status"
                  >
                    {soilAnalysis.analysis_mode === "unavailable" ? (
                      <strong>{t("soilAnalysisUnavailable")}</strong>
                    ) : soilAnalysis.input_kind === "soil_health_card" ? (
                      <strong>{t("extractedCardReview")}</strong>
                    ) : soilAnalysis.input_kind === "soil_photo" ? (
                      <strong>{t("visualSoilEstimate")}</strong>
                    ) : (
                      <strong>{t("soilInputUnclear")}</strong>
                    )}
                    <span>{soilAnalysis.confidence_note}</span>
                  </div>
                ) : (
                  <p className="farmer-soil-source">{t("manualSoilEntry")}</p>
                )}
                <div className="farmer-crop-recommendations">
                  <strong>{t("recommendedCrops")}</strong>
                  {soilRecommendationLoading ? (
                    <span className="farmer-soil-hint">{t("soilRecommendationLoading")}</span>
                  ) : soilRecommendationError ? (
                    <span className="farmer-soil-hint" role="status">{soilRecommendationError}</span>
                  ) : soilRecommendation?.crop_matches.length ? (
                    <>
                      <div className="farmer-crop-chips">
                        {soilRecommendation.crop_matches.map((match) => (
                          <button
                            className={`farmer-crop-chip farmer-crop-chip-${match.fit_level}${crop === match.crop ? " farmer-crop-chip-selected" : ""}`}
                            type="button"
                            key={match.crop}
                            title={match.reason}
                            aria-label={`${match.crop}. ${match.reason}`}
                            onClick={() => setCrop(match.crop)}
                          >
                            <span>{match.crop}</span>
                            <small>{t(match.fit_level === "best_fit" ? "bestFit" : match.fit_level === "moderate" ? "moderateFit" : "needsPhCheck")}</small>
                          </button>
                        ))}
                      </div>
                      <p className="farmer-recommendation-note">{soilRecommendation.recommendation_note}</p>
                      <div className={`farmer-model-confidence farmer-model-${soilRecommendation.uncertainty}`}>
                        <strong>Model signal: {soilRecommendation.uncertainty}</strong>
                        {soilRecommendation.confidence !== null && (
                          <span title="Raw classifier score; not calibrated probability">Score {Math.round(soilRecommendation.confidence * 100)}%</span>
                        )}
                      </div>
                      <p className="farmer-soil-hint">{soilRecommendation.evidence_sources.join(" · ")}</p>
                    </>
                  ) : null}
                </div>
                <div className="farmer-soil-farming-list">
                  <strong>{t("quickFarmingList")}</strong>
                  <ul>
                    {SOIL_FARMING_KEYS[soilType || "unknown"].map((key) => (
                      <li key={key}>{t(key)}</li>
                    ))}
                  </ul>
                </div>
              </section>
              <label>{t("crop")}
                <select value={crop} onChange={(event) => setCrop(event.target.value)}>
                  {crops.map((item) => <option key={item.id} value={item.common_name}>{item.common_name}</option>)}
                </select>
              </label>
              <label>{t("plantedDate")}<input type="date" required value={plantedDate} onChange={(event) => setPlantedDate(event.target.value)} /></label>
              <div className="farmer-form-inline">
                <label>{t("area")}<input type="number" min="0.01" step="0.01" required value={area} onChange={(event) => setArea(event.target.value)} /></label>
                <label>{t("unit")}
                  <select value={areaUnit} onChange={(event) => setAreaUnit(event.target.value as "acres" | "hectares")}>
                    <option value="acres">{t("acres")}</option><option value="hectares">{t("hectares")}</option>
                  </select>
                </label>
              </div>
              <label>{t("soilType")}
                <select
                  value={soilType}
                  onChange={(event) => setSoilType(event.target.value as SoilType | "")}
                >
                  <option value="">{t("notTested")}</option>
                  <option value="coastal_sandy">{t("coastalSandy")}</option>
                  <option value="laterite">{t("laterite")}</option>
                  <option value="alluvial">{t("alluvial")}</option>
                  <option value="loamy">{t("loamy")}</option>
                  <option value="wetland_clay">{t("wetlandClay")}</option>
                  <option value="unknown">{t("notTested")}</option>
                </select>
              </label>
              <label>{t("soilPh")}
                <input
                  type="number"
                  min="3"
                  max="9.5"
                  step="0.1"
                  value={soilPh}
                  onChange={(event) => setSoilPh(event.target.value)}
                  placeholder={t("optional")}
                />
                <small className="farmer-soil-hint">{t("soilTypeHelp")}</small>
              </label>
              <div className="farmer-form-inline farmer-nutrient-row">
                <label>N
                  <input type="number" min="0" max="300" step="1" value={soilNitrogen} onChange={(event) => setSoilNitrogen(event.target.value)} placeholder="N" />
                </label>
                <label>P
                  <input type="number" min="0" max="300" step="1" value={soilPhosphorus} onChange={(event) => setSoilPhosphorus(event.target.value)} placeholder="P" />
                </label>
                <label>K
                  <input type="number" min="0" max="300" step="1" value={soilPotassium} onChange={(event) => setSoilPotassium(event.target.value)} placeholder="K" />
                </label>
              </div>
              <label>{t("extractedNutrientNotes")}
                <textarea
                  rows={3}
                  maxLength={2000}
                  value={soilNotes}
                  onChange={(event) => setSoilNotes(event.target.value)}
                  placeholder={t("soilNotesPlaceholder")}
                />
              </label>
              <label>{t("rowSection")}<input maxLength={120} required value={rowInfo} onChange={(event) => setRowInfo(event.target.value)} /></label>
              {error && <p className="farmer-error" role="alert">{error}</p>}
              <button className="farmer-button farmer-primary-button" type="submit" disabled={busy || soilAnalysisLoading || crops.length === 0}>
                {busy ? <LoaderCircle className="farmer-spin" size={15} /> : <Check size={15} />} {t("saveCrop")}
              </button>
            </form>
          ) : (
            <div className="farmer-field-empty">
              <Sprout size={24} />
              <strong>{plots.length ? t("plotsPlanted", { count: plots.length }) : t("fieldReady")}</strong>
              <span>{t("selectSquare")}</span>
            </div>
          )}
          {error && selectedPlot && <p className="farmer-error" role="alert">{error}</p>}
        </div>
      </div>
    </article>
  );
}

function WeatherPanel({
  district,
  setDistrict,
  plots,
  weather,
  loading,
  error,
  onRefresh,
}: {
  district: string;
  setDistrict: (value: string) => void;
  plots: FarmerPlot[];
  weather: FarmerWeatherResponse | null;
  loading: boolean;
  error: string;
  onRefresh: () => void;
}) {
  const { language, t } = useLanguage();
  const current = weather?.current;
  const fmt = (value: number | null | undefined, unit: string) => value === null || value === undefined ? "—" : `${Math.round(value)}${unit}`;
  return (
    <article className="farmer-card">
      <div className="farmer-card-heading">
        <div><span className="farmer-kicker"><CloudRain size={14} /> {t("weatherCropHealth")}</span><h2>{t("todayOnFarm")}</h2></div>
        <label className="farmer-district-select" aria-label={t("selectDistrict")}>
          <MapPin size={14} />
          <select value={district} onChange={(event) => setDistrict(event.target.value)}>
            {DISTRICTS.map((name) => <option key={name}>{name}</option>)}
          </select>
        </label>
      </div>
      {loading && <p className="farmer-state" role="status"><LoaderCircle className="farmer-spin" size={15} /> {t("fetchingWeather")}</p>}
      {error && <p className="farmer-error" role="alert">{error} <button type="button" className="farmer-link-button" onClick={onRefresh}>{t("tryAgain")}</button></p>}
      {weather && (
        <>
          <div className="weather-metrics">
            <div><span>{t("temperature")}</span><strong>{fmt(current?.temperature_c, "°")}</strong><small>°C</small></div>
            <div><span>{t("humidity")}</span><strong>{fmt(current?.humidity_percent, "%")}</strong></div>
            <div><span>{t("rainfall")}</span><strong>{fmt(current?.rainfall_mm, " mm")}</strong></div>
            <div><span><Wind size={13} /> {t("wind")}</span><strong>{fmt(current?.wind_speed_kmh, " km/h")}</strong></div>
          </div>
          {weather.last_updated && (
            <p className="farmer-updated">
              {weather.district} · {weather.cached ? t("cachedReading") : t("lastUpdated")} · {new Date(weather.last_updated).toLocaleString(language === "ml" ? "ml-IN" : "en-IN")}
              {" · "}<a href={weather.source_url} target="_blank" rel="noreferrer">Open-Meteo</a>
            </p>
          )}
          {weather.message && <p className="farmer-muted">{weather.message}</p>}
          {weather.forecast.length > 0 && (
            <div className="farmer-forecast">
              {weather.forecast.map((day) => (
                <div key={day.date}>
                  <strong>{new Intl.DateTimeFormat(language === "ml" ? "ml-IN" : "en-IN", { weekday: "short", timeZone: "UTC" }).format(new Date(`${day.date}T00:00:00Z`))}</strong>
                  <span>{Math.round(day.temperature_min_c)}°–{Math.round(day.temperature_max_c)}°</span>
                  <small><CloudRain size={12} /> {Math.round(day.rainfall_mm)} mm</small>
                </div>
              ))}
            </div>
          )}
          <p className="farmer-screening-note">{t("weatherScreening")}</p>
          {weather.alerts.length > 0 && (
            <div className="farmer-alerts" role="status">
              {weather.alerts.map((alert, index) => <p key={`${alert.plot_id}-${index}`}><AlertTriangle size={14} /> {alert.message}</p>)}
            </div>
          )}
          {weather.plant_health.length > 0 && (
            <div className="farmer-health-list">
              {weather.plant_health.map((item) => {
                const plot = plots.find((candidate) => candidate.id === item.plot_id);
                return plot ? (
                  <div key={item.plot_id}>
                    <span>{plot.crop}</span>
                    <strong className={`health-${item.status}`}>{item.score === null ? t("unavailable") : `${item.score}/100`}</strong>
                  </div>
                ) : null;
              })}
            </div>
          )}
        </>
      )}
    </article>
  );
}

export function LocalOverviewWorkspace({ onOpenField }: { onOpenField: () => void }) {
  const { t } = useLanguage();
  const [account, setAccount] = useState<LocalAccount | null>(null);
  const [apiStatus, setApiStatus] = useState("");
  const [plots, setPlots] = useState<FarmerPlot[]>([]);
  const [weather, setWeather] = useState<FarmerWeatherResponse | null>(null);
  const [district, setDistrict] = useState("Ernakulam");
  const [loading, setLoading] = useState(true);
  const [weatherLoading, setWeatherLoading] = useState(false);
  const [apiError, setApiError] = useState("");
  const [plotsError, setPlotsError] = useState("");
  const [weatherError, setWeatherError] = useState("");

  const refreshLocalData = useCallback(async () => {
    setLoading(true);
    setApiError("");
    setPlotsError("");
    const [healthResult, plotsResult, accountResult] = await Promise.allSettled([
      api.farmerHealth(),
      api.farmerPlots(),
      api.localCurrentUser(),
    ]);

    if (healthResult.status === "fulfilled" && healthResult.value.status === "ok") {
      setApiStatus("connected");
    } else {
      setApiStatus("unavailable");
      setApiError(healthResult.status === "rejected"
        ? messageOf(healthResult.reason, "The local API health check failed.")
        : "The local API returned an unexpected health status.");
    }

    if (plotsResult.status === "fulfilled") {
      setPlots(plotsResult.value);
    } else {
      setPlotsError(messageOf(plotsResult.reason, "Saved plots could not be loaded from SQLite."));
    }

    if (accountResult.status === "fulfilled") {
      setAccount(accountResult.value);
      if (DISTRICTS.includes(accountResult.value.district)) setDistrict(accountResult.value.district);
    } else if (accountResult.reason instanceof ApiError && accountResult.reason.status === 401) {
      setAccount(null);
    } else {
      setAccount(null);
      setApiError((current) => current || messageOf(accountResult.reason, "The local account could not be checked."));
    }
    setLoading(false);
  }, []);

  const refreshWeather = useCallback(async () => {
    setWeatherLoading(true);
    setWeatherError("");
    try {
      setWeather(await api.farmerWeather(district));
    } catch (reason) {
      setWeatherError(messageOf(reason, "Weather data could not be loaded."));
    } finally {
      setWeatherLoading(false);
    }
  }, [district]);

  useEffect(() => { void refreshLocalData(); }, [refreshLocalData]);
  useEffect(() => { void refreshWeather(); }, [refreshWeather]);

  return (
    <section className="farmer-dashboard local-overview">
      <div className="farmer-welcome">
        <div>
          <span className="farmer-kicker">LOCAL SQLITE FARM WORKSPACE · KERALA</span>
          <h2>{t("localOverviewTitle")}</h2>
          <p>{t("localOverviewDescription")}</p>
        </div>
        <div className={`farmer-local-badge ${apiStatus === "connected" ? "" : "local-api-unavailable"}`}>
          <span /> {apiStatus === "connected" ? t("localApiConnected") : apiStatus === "unavailable" ? t("localApiUnavailable") : t("checkingLocalApi")}
        </div>
      </div>
      {apiError && <p className="farmer-error" role="alert">{apiError}</p>}
      <div className="local-overview-stats">
        <article className="farmer-card">
          <span className="farmer-kicker">{t("savedFarms")}</span>
          <strong>{account ? 1 : 0}</strong>
          <small>{account ? t("oneLocalFarm") : t("noLocalAccount")}</small>
        </article>
        <article className="farmer-card">
          <span className="farmer-kicker">{t("recordedPlots")}</span>
          <strong>{loading ? "…" : plots.length}</strong>
          <small>{t("plotsStoredLocally")}</small>
        </article>
        <button className="button button-primary local-overview-field-link" type="button" onClick={onOpenField}>
          <MapPin size={16} /> {t("open3dField")}
        </button>
      </div>
      <div className="farmer-two-column local-overview-grid">
        <article className="farmer-card">
          <div className="farmer-card-heading">
            <div><span className="farmer-kicker"><Sprout size={14} /> {t("activePlots")}</span><h2>{t("plantedCrops")}</h2></div>
            <button className="farmer-icon-button" type="button" aria-label={t("refreshOverview")} onClick={() => void refreshLocalData()} disabled={loading}>
              <RefreshCw size={16} />
            </button>
          </div>
          {plotsError && <p className="farmer-error" role="alert">{plotsError}</p>}
          {loading ? (
            <p className="farmer-state" role="status"><LoaderCircle className="farmer-spin" size={15} /> {t("loadingPlots")}</p>
          ) : plots.length ? (
            <ul className="local-overview-plots">
              {plots.map((plot) => (
                <li key={plot.id}>
                  <span>
                    <strong>{plot.crop}</strong>
                    <small>Plot {String(plot.grid_slot + 1).padStart(2, "0")} · {plot.row_info}</small>
                    {plotLocation(plot) && <small>{plotLocation(plot)}</small>}
                  </span>
                  <span>{plot.area} {plot.area_unit}<small>Planted {plot.planted_date}</small></span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="farmer-muted">{t("noPlotsYet")}</p>
          )}
        </article>
        <WeatherPanel
          district={district}
          setDistrict={setDistrict}
          plots={plots}
          weather={weather}
          loading={weatherLoading}
          error={weatherError}
          onRefresh={() => void refreshWeather()}
        />
      </div>
    </section>
  );
}

function MarketPanel({ district }: { district: string }) {
  const { t } = useLanguage();
  const requestId = useRef(0);
  const [result, setResult] = useState<FarmerMarketRatesResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    const currentRequestId = ++requestId.current;
    setLoading(true);
    setError("");
    setResult(null);
    try {
      const response = await api.farmerMarketRates(district);
      if (currentRequestId === requestId.current) setResult(response);
    } catch (reason) {
      if (currentRequestId === requestId.current) setError(messageOf(reason, "Market prices could not be loaded."));
    } finally {
      if (currentRequestId === requestId.current) setLoading(false);
    }
  }, [district]);
  useEffect(() => { void load(); }, [load]);
  const bestMarket = useMemo(() => {
    const best = new Map<string, number>();
    for (const item of result?.records ?? []) {
      best.set(item.crop, Math.max(best.get(item.crop) ?? 0, item.rate_per_kg));
    }
    return best;
  }, [result]);
  return (
    <article className="farmer-card farmer-market-card">
      <div className="farmer-card-heading">
        <div><span className="farmer-kicker"><TrendingUp size={14} /> {t("nearbyMarketRates")}</span><h2>{t("comparePrices")}</h2></div>
        <button className="farmer-icon-button" type="button" aria-label={t("refreshMarketRates")} onClick={() => void load()} disabled={loading}>
          <RefreshCw className={loading ? "farmer-spin" : ""} size={16} />
        </button>
      </div>
      {result && (
        <>
          <p className="farmer-updated">{result.rate_label} · {district}{result.last_updated ? ` · Last updated ${new Date(result.last_updated).toLocaleString()}` : " · No source date"}</p>
          <div className="farmer-table-wrap">
            <table className="farmer-market-table">
              <thead><tr><th>{t("crop")}</th><th>{t("market")}</th><th>{t("pricePerKg")}</th><th>{t("pricePerQuintal")}</th><th>{t("trend")}</th></tr></thead>
              <tbody>
                {result.records.map((item) => {
                  const best = item.rate_per_kg === bestMarket.get(item.crop);
                  return (
                    <tr key={`${item.crop}-${item.market}`}>
                      <td><strong>{item.crop}</strong>{best && <span className="best-market-badge">{t("bestNearby")}</span>}</td>
                      <td>{item.market}</td>
                      <td>₹{item.rate_per_kg.toLocaleString("en-IN", { maximumFractionDigits: 2 })}</td>
                      <td>₹{item.rate_per_quintal.toLocaleString("en-IN")}</td>
                      <td title={item.trend_basis} className={`market-trend trend-${item.trend}`}>
                        {item.trend === "up" ? <TrendingUp size={14} /> : item.trend === "down" ? <TrendingDown size={14} /> : <span>—</span>}
                        {item.trend === "unknown" ? t("notReported") : item.trend}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="farmer-screening-note">{result.notice} {result.source_url ? <a href={result.source_url} target="_blank" rel="noreferrer">Check market source</a> : <a href="https://ecostat.kerala.gov.in/mi-prices-dashboard" target="_blank" rel="noreferrer">Open Kerala Ecostat for manual price checking</a>}</p>
        </>
      )}
      {loading && !result && <p className="farmer-state" role="status"><LoaderCircle className="farmer-spin" size={15} /> {t("loadingDistrictPrices")}</p>}
      {error && <p className="farmer-error" role="alert">{error} <button type="button" className="farmer-link-button" onClick={() => void load()}>{t("tryAgain")}</button></p>}
    </article>
  );
}

export function DiseaseScanner({ district }: { district: string }) {
  const { t } = useLanguage();
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const [cameraOpen, setCameraOpen] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [diagnosis, setDiagnosis] = useState<CropDiagnosis | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [cameraError, setCameraError] = useState("");
  const voice = useVoiceAssistant();
  const analysisRequestId = useRef(0);

  useEffect(() => () => {
    analysisRequestId.current += 1;
    streamRef.current?.getTracks().forEach((track) => track.stop());
  }, []);

  useEffect(() => {
    if (cameraOpen && videoRef.current && streamRef.current) {
      videoRef.current.srcObject = streamRef.current;
    }
  }, [cameraOpen]);

  async function startCamera() {
    setCameraError("");
    if (!navigator.mediaDevices?.getUserMedia) {
      setCameraError(t("cameraUnavailable"));
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
      streamRef.current = stream;
      setCameraOpen(true);
    } catch (reason) {
      setCameraError(messageOf(reason, t("cameraPermissionError")));
    }
  }

  function stopCamera() {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    setCameraOpen(false);
  }

  async function capturePhoto() {
    const video = videoRef.current;
    if (!video || !video.videoWidth || !video.videoHeight) {
      setCameraError(t("cameraPreviewWait"));
      return;
    }
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const context = canvas.getContext("2d");
    if (!context) {
      setCameraError(t("cameraCaptureUnsupported"));
      return;
    }
    context.drawImage(video, 0, 0);
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9));
    if (!blob) {
      setCameraError(t("cameraPhotoFailed"));
      return;
    }
    analysisRequestId.current += 1;
    setFile(new File([blob], `leaf-${Date.now()}.jpg`, { type: "image/jpeg" }));
    setDiagnosis(null);
    setError("");
    setLoading(false);
    stopCamera();
  }

  function onFileChange(event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget;
    const selectedFile = event.target.files?.[0] ?? null;
    input.value = "";
    analysisRequestId.current += 1;
    setFile(selectedFile);
    setDiagnosis(null);
    setError("");
    setLoading(false);
  }

  async function analyze() {
    if (!file) {
      setError(t("plantPhotoFirst"));
      return;
    }
    const requestId = ++analysisRequestId.current;
    const selectedFile = file;
    setLoading(true);
    setError("");
    setDiagnosis(null);
    try {
      const result = await api.diagnoseCrop(selectedFile, district);
      if (requestId === analysisRequestId.current) setDiagnosis(result);
    } catch (reason) {
      if (requestId === analysisRequestId.current) {
        setError(messageOf(reason, t("leafScreenError")));
      }
    } finally {
      if (requestId === analysisRequestId.current) setLoading(false);
    }
  }

  return (
    <article className="farmer-card">
      <div className="farmer-card-heading">
        <div>        <span className="farmer-kicker"><Camera size={14} /> {t("cropPhotoCheck")}</span><h2>{t("scanCropPhoto")}</h2></div>
      </div>
      <p className="farmer-muted">{t("cropPhotoDescription")}</p>
      <div className="scanner-actions">
        {!cameraOpen ? (
          <button className="farmer-button farmer-secondary-button" type="button" onClick={() => void startCamera()}><Camera size={15} /> {t("useCamera")}</button>
        ) : (
          <button className="farmer-button farmer-secondary-button" type="button" onClick={stopCamera}><X size={15} /> {t("closeCamera")}</button>
        )}
        <label className="farmer-button farmer-secondary-button scanner-upload">
          {t("choosePhoto")}<input type="file" accept="image/jpeg,image/png,image/webp" onChange={onFileChange} />
        </label>
      </div>
      {cameraOpen && (
        <div className="scanner-camera">
          <video ref={videoRef} autoPlay playsInline muted aria-label={t("liveCameraPreview")} />
          <button className="farmer-button farmer-primary-button" type="button" onClick={() => void capturePhoto()}><Camera size={15} /> {t("capturePhoto")}</button>
        </div>
      )}
      {cameraError && <p className="farmer-error" role="alert">{cameraError}</p>}
      {file && <p className="scanner-file"><Check size={14} /> {file.name}</p>}
      <button className="farmer-button farmer-primary-button" type="button" onClick={() => void analyze()} disabled={!file || loading}>
        {loading ? <LoaderCircle className="farmer-spin" size={15} /> : <Sprout size={15} />}
        {loading ? t("checkingPhoto") : t("screenLeaf")}
      </button>
      {error && <p className="farmer-error" role="alert">{error}</p>}
      {diagnosis && (
        <div className="diagnosis-results" aria-live="polite">
          <div className="diagnosis-health-header">
            {!diagnosis.is_uncertain &&
              (diagnosis.status === "healthy" || diagnosis.status === "diseased") && (
              <div className={`diagnosis-verdict diagnosis-verdict-${diagnosis.status}`}>
                <strong>
                  {diagnosis.status === "healthy" ? t("healthy") : t("notHealthyDiseased")}
                </strong>
                {diagnosis.health_percentage !== null ? (
              <div
                className={`diagnosis-health-progress diagnosis-health-progress-${diagnosis.status}`}
                role="progressbar"
                aria-label={t("estimatedHealth")}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={Math.round(diagnosis.health_percentage)}
              >
                <span style={{ width: `${diagnosis.health_percentage}%` }} />
                <strong>{diagnosis.health_percentage.toFixed(1)}%</strong>
              </div>
                ) : (
                  <span className="diagnosis-health-unavailable">{t("healthEstimateUnavailable")}</span>
                )}
              </div>
            )}
            <div className="diagnosis-pills">
              {diagnosis.is_uncertain && <span className="diagnosis-mode-pill">{t("uncertain")}</span>}
              <span className="diagnosis-mode-pill">
                {diagnosis.identification_source === "clip_and_disease_model"
                  ? "CLIP + PlantVillage"
                  : diagnosis.identification_source === "gemini_vision"
                    ? "Gemini Vision"
                  : diagnosis.identification_source === "clip_only"
                    ? "Local CLIP"
                    : diagnosis.identification_source === "disease_model_only"
                      ? "Disease Model Only"
                      : "Colour-Pattern Fallback"}
              </span>
              {(diagnosis.identification_source === "clip_and_disease_model" ||
                diagnosis.identification_source === "gemini_vision") && (
                <span className="diagnosis-mode-pill">
                  {diagnosis.identification_source === "gemini_vision"
                    ? t("visualEstimate")
                    : diagnosis.is_calibrated
                      ? t("temperatureCalibrated")
                      : t("unscaledScore")}
                </span>
              )}
              {diagnosis.identification_source === "clip_only" && (
                <span className="diagnosis-mode-pill">{t("clipConfidence")}</span>
              )}
            </div>
          </div>

          <section className="diagnosis-identification" aria-label={t("diseaseIdentification")}>
            <p className="diagnosis-kicker">
              {diagnosis.identification_source === "gemini_vision"
                ? t("geminiIdentification")
                : t("localPlantIdentification")}
            </p>
            <div className="diagnosis-subject">
              <strong>{t("cropLabel")} {diagnosis.plant_name ?? t("notIdentified")}</strong>
              {diagnosis.plant_part && (
                <span>{t(
                  diagnosis.plant_part === "leaf"
                    ? "leafPart"
                    : diagnosis.plant_part === "fruit"
                      ? "fruitPart"
                      : diagnosis.plant_part === "stem"
                        ? "stemPart"
                        : "wholePlantPart",
                )}</span>
              )}
            </div>
            <p className="diagnosis-condition"><span>{t("condition")}:</span> <strong>{diagnosis.disease_name}</strong></p>
            <strong className="diagnosis-confidence">{diagnosis.confidence.toFixed(1)}% {t("confidence")}</strong>
            {diagnosis.visible_symptoms && (
              <p className="diagnosis-visible-symptoms">{diagnosis.visible_symptoms}</p>
            )}
            {(diagnosis.message || diagnosis.is_uncertain) && (
              <p className={diagnosis.is_uncertain ? "diagnosis-warning" : "diagnosis-info"} role="status">
                <AlertTriangle size={15} />
                {diagnosis.message ?? t("uncertainScanMessage")}
              </p>
            )}
          </section>

          {!diagnosis.is_uncertain &&
            (diagnosis.status === "healthy" || diagnosis.status === "diseased") && (
            <section
              className={`diagnosis-bio-plan diagnosis-bio-plan-${diagnosis.status}`}
              aria-label={diagnosis.status === "diseased"
                ? t("recommendedTreatmentLabel")
                : t("preventiveCareLabel")}
            >
              <h4 className="diagnosis-plan-title">
                {diagnosis.status === "diseased"
                  ? t("recommendedBiofertilizer")
                  : t("preventiveCare")}
              </h4>
              {diagnosis.status === "healthy" && (
                <p className="diagnosis-care-note">{t("noTreatmentNeeded")}</p>
              )}
              {diagnosis.biofertilizer_plan ? (
                <>
                  <div className="diagnosis-agent-list" aria-label={t("recommendedBioAgents")}>
                    {diagnosis.biofertilizer_plan.primary_biofertilizers.map((agent) => (
                      <span key={agent}>{agent}</span>
                    ))}
                  </div>
                  <div className="diagnosis-dosage">
                    <span>{t("exactDosage")}</span>
                    <strong>{diagnosis.biofertilizer_plan.exact_dosage}</strong>
                  </div>
                  <ol className="diagnosis-steps">
                    {diagnosis.biofertilizer_plan.application_steps.map((step) => (
                      <li key={step.step}>
                        <span>{step.step}</span>
                        <p>{step.instruction}</p>
                      </li>
                    ))}
                  </ol>
                  <p className="diagnosis-safety">{diagnosis.biofertilizer_plan.agronomic_note}</p>
                  {diagnosis.spray_window && (
                    <div className={`diagnosis-spray-window diagnosis-spray-${diagnosis.spray_window.status}`}>
                      <strong>
                        {diagnosis.spray_window.status === "safe"
                          ? t("rainSafeSpray")
                          : diagnosis.spray_window.status === "delay"
                            ? t("delaySpray")
                            : diagnosis.spray_window.status === "caution"
                              ? t("sprayCaution")
                              : t("weatherUnavailableSpray")}
                      </strong>
                      <small>{t("openMeteoGuidance")}</small>
                      <span>{diagnosis.spray_window.note}</span>
                    </div>
                  )}
                </>
              ) : (
                <p className="diagnosis-care-note">
                  {t("verifyWithKrishiBhavan")}
                </p>
              )}
            </section>
          )}

          {diagnosis.top_predictions.length > 0 && (
            <details className="diagnosis-transparency">
              <summary>
                {diagnosis.identification_source === "gemini_vision"
                  ? t("geminiAssessment")
                  : t("topCandidates")}
              </summary>
              {diagnosis.top_predictions.map((prediction) => (
                <div key={prediction.disease_key}>
                  <span>{prediction.plant_name ? `${prediction.plant_name} - ` : ""}{prediction.disease_name}</span>
                  <strong>{prediction.confidence.toFixed(1)}%</strong>
                </div>
              ))}
            </details>
          )}
          <div className="voice-controls">
            <button
              className="button button-secondary"
              type="button"
              disabled={voice.speaking}
              onClick={() => voice.speak(
                `${diagnosis.status === "healthy" ? t("healthy") : diagnosis.status === "diseased" ? t("notHealthyDiseased") : t("uncertain")}. `
                + `${t("crop")}: ${diagnosis.plant_name ?? t("notIdentified")}. `
                + `${t("condition")}: ${diagnosis.disease_name}. `
                + `${diagnosis.visible_symptoms ?? ""} `
                + `${diagnosis.biofertilizer_plan?.exact_dosage ?? ""}`,
              )}
            >
              <Volume2 size={14} /> {t("listen")}
            </button>
            {voice.speaking && <button className="button button-secondary" type="button" onClick={voice.stopSpeaking}>{t("stop")}</button>}
          </div>
          {(voice.voiceError || voice.speechNote) && <p className={voice.voiceError ? "voice-note voice-error" : "voice-note"} role={voice.voiceError ? "alert" : "status"}>{voice.voiceError || voice.speechNote}</p>}
          <p className="diagnosis-footer-note">{t("scannerFooter")}</p>
        </div>
      )}
    </article>
  );
}

function useLocalFieldSnapshot(district: string) {
  const [plots, setPlots] = useState<FarmerPlot[]>([]);
  const [weather, setWeather] = useState<FarmerWeatherResponse | null>(null);
  const [plotsLoading, setPlotsLoading] = useState(true);
  const [weatherLoading, setWeatherLoading] = useState(true);
  const [plotsError, setPlotsError] = useState("");
  const [weatherError, setWeatherError] = useState("");
  const weatherRequestId = useRef(0);

  const refreshPlots = useCallback(async () => {
    setPlotsLoading(true);
    setPlotsError("");
    try {
      setPlots(await api.farmerPlots());
    } catch (reason) {
      setPlotsError(messageOf(reason, "Planted plots could not be loaded from local SQLite."));
    } finally {
      setPlotsLoading(false);
    }
  }, []);

  const refreshWeather = useCallback(async () => {
    const requestId = ++weatherRequestId.current;
    setWeatherLoading(true);
    setWeatherError("");
    try {
      const response = await api.farmerWeather(district);
      if (requestId === weatherRequestId.current) setWeather(response);
    } catch (reason) {
      if (requestId === weatherRequestId.current) {
        setWeatherError(messageOf(reason, "Weather and plant health could not be loaded."));
      }
    } finally {
      if (requestId === weatherRequestId.current) setWeatherLoading(false);
    }
  }, [district]);

  const refresh = useCallback(() => {
    void refreshPlots();
    void refreshWeather();
  }, [refreshPlots, refreshWeather]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  return {
    plots,
    weather,
    plotsLoading,
    weatherLoading,
    plotsError,
    weatherError,
    refreshPlots,
    refreshWeather,
  };
}

export function CropHealthWorkspace() {
  const { t } = useLanguage();
  const [district, setDistrict] = useState("Ernakulam");
  const snapshot = useLocalFieldSnapshot(district);

  return (
    <section className="farmer-dashboard local-feature-workspace">
      <div className="farmer-welcome">
        <div>
          <span className="farmer-kicker">LOCAL WEATHER SCREENING · KERALA</span>
          <h2>{t("cropHealthTitle")}</h2>
          <p>{t("cropHealthDescription")}</p>
        </div>
        <div className="farmer-local-badge"><span /> {t("localWeatherScanner")}</div>
      </div>
      {snapshot.plotsError && <p className="farmer-error" role="alert">{snapshot.plotsError} <button type="button" className="farmer-link-button" onClick={() => void snapshot.refreshPlots()}>Retry</button></p>}
      <div className="farmer-two-column">
        <WeatherPanel
          district={district}
          setDistrict={setDistrict}
          plots={snapshot.plots}
          weather={snapshot.weather}
          loading={snapshot.weatherLoading}
          error={snapshot.weatherError}
          onRefresh={() => void snapshot.refreshWeather()}
        />
        <DiseaseScanner district={district} />
      </div>
    </section>
  );
}

export function FieldIntelligenceWorkspace() {
  const { t } = useLanguage();
  const [district, setDistrict] = useState("Ernakulam");
  const [selectedSlot, setSelectedSlot] = useState<number | null>(null);
  const snapshot = useLocalFieldSnapshot(district);
  const selectedPlot = snapshot.plots.find((plot) => plot.grid_slot === selectedSlot);
  const selectedHealth = selectedPlot
    ? snapshot.weather?.plant_health.find((item) => item.plot_id === selectedPlot.id)
    : undefined;
  const selectedAlerts = selectedPlot
    ? snapshot.weather?.alerts.filter((alert) => alert.plot_id === selectedPlot.id || alert.plot_id === "all") ?? []
    : [];

  useEffect(() => {
    if (selectedSlot === null && snapshot.plots.length > 0) {
      setSelectedSlot(snapshot.plots[0].grid_slot);
    }
  }, [selectedSlot, snapshot.plots]);

  return (
    <section className="farmer-dashboard local-feature-workspace">
      <div className="farmer-welcome">
        <div>
          <span className="farmer-kicker">LOCAL SQLITE FIELD · SCHEMATIC 3D VIEW</span>
          <h2>{t("fieldIntelligenceTitle")}</h2>
          <p>{t("fieldIntelligenceDescription")}</p>
        </div>
        <div className="farmer-local-badge"><span /> {snapshot.plots.length} planted plots</div>
      </div>
      <article className="farmer-card farmer-field-card field-intelligence-card">
        <div className="farmer-card-heading">
          <div>
            <span className="farmer-kicker"><MapPin size={14} /> INTERACTIVE FIELD</span>
            <h2>{t("tapPlotToInspect")}</h2>
            <p>{t("plotRecordsLocally")}</p>
          </div>
          <div className="field-intelligence-controls">
            <label className="farmer-district-select" aria-label={t("selectDistrict")}>
              <MapPin size={14} />
              <select value={district} onChange={(event) => setDistrict(event.target.value)}>
                {DISTRICTS.map((name) => <option key={name}>{name}</option>)}
              </select>
            </label>
            <button className="farmer-icon-button" type="button" aria-label="Refresh field data" onClick={() => { void snapshot.refreshPlots(); void snapshot.refreshWeather(); }}>
              <RefreshCw size={16} />
            </button>
          </div>
        </div>
        {snapshot.plotsError && <p className="farmer-error" role="alert">{snapshot.plotsError} <button type="button" className="farmer-link-button" onClick={() => void snapshot.refreshPlots()}>Retry</button></p>}
        {snapshot.weatherError && <p className="farmer-error" role="alert">{snapshot.weatherError} <button type="button" className="farmer-link-button" onClick={() => void snapshot.refreshWeather()}>Retry</button></p>}
        <div className="farmer-field-layout field-intelligence-layout">
          <div className="farmer-scene">
            <Suspense fallback={<div className="farmer-scene-loading" role="status">{t("loading3dField")}</div>}>
              <FieldScene
                plots={snapshot.plots}
                weather={snapshot.weather}
                selectedSlot={selectedSlot}
                onSelect={setSelectedSlot}
              />
            </Suspense>
            <div className="farmer-scene-note">{t("schematicField")}</div>
          </div>
          <aside className="farmer-plot-details field-intelligence-details" aria-live="polite">
            <div className="farmer-legend">
              <span><i className="health-cyan" /> Healthy</span>
              <span><i className="health-amber" /> {t("watch")}</span>
              <span><i className="health-red" /> {t("stress")}</span>
            </div>
            {snapshot.plotsLoading ? (
              <p className="farmer-state" role="status"><LoaderCircle className="farmer-spin" size={15} /> {t("loadingPlots")}</p>
            ) : selectedPlot ? (
              <div className="farmer-plot-summary">
                <span className="farmer-kicker">PLOT {String(selectedPlot.grid_slot + 1).padStart(2, "0")}</span>
                <h3>{selectedPlot.crop}</h3>
                <p>{t("planted")} {selectedPlot.planted_date} · {selectedPlot.area} {selectedPlot.area_unit === "acres" ? t("acres") : t("hectares")}</p>
                <p>{selectedPlot.row_info}</p>
                {plotLocation(selectedPlot) && <p className="farmer-plot-location">{plotLocation(selectedPlot)}</p>}
                {selectedHealth?.score !== null && selectedHealth?.score !== undefined ? (
                  <div className={`health-score health-${selectedHealth.status}`}>
                    <strong>{selectedHealth.score}</strong><span> / 100 {t("indicativePlantHealth")}</span>
                  </div>
                ) : (
                  <p className="farmer-muted">{t("healthUnavailableWeather")}</p>
                )}
                {snapshot.weather?.last_updated && (
                  <p className="farmer-updated">{snapshot.weather.cached ? t("cachedReading") : t("lastUpdated")} · {new Date(snapshot.weather.last_updated).toLocaleString()}</p>
                )}
                <div className="field-plot-alerts">
                  <strong>{t("weatherAlerts")}</strong>
                  {selectedAlerts.length > 0
                    ? selectedAlerts.map((alert, index) => <p key={`${alert.plot_id}-${index}`}><AlertTriangle size={14} />{alert.message}</p>)
                    : <p>{t("noWeatherAlerts")}</p>}
                </div>
              </div>
            ) : selectedSlot !== null ? (
              <div className="farmer-field-empty">
                <Sprout size={24} />
                <strong>{t("emptyPlot")}</strong>
                <span>{t("emptyPlotSelect")}</span>
              </div>
            ) : (
              <div className="farmer-field-empty">
                <Sprout size={24} />
                <strong>{snapshot.plots.length ? t("selectFieldPlot") : t("noPlantedPlots")}</strong>
                <span>{snapshot.plots.length ? t("chooseSquare3d") : t("addPlotToStart")}</span>
              </div>
            )}
          </aside>
        </div>
        <p className="farmer-screening-note">
          Sentinel-2 imagery and SoilGrids layers are planned integrations and are not displayed here. This schematic and weather screening are not satellite measurements or agronomic diagnosis.
        </p>
      </article>
    </section>
  );
}

export default function FarmerDashboard() {
  const { t } = useLanguage();
  const [plots, setPlots] = useState<FarmerPlot[]>([]);
  const [crops, setCrops] = useState<Crop[]>([]);
  const [district, setDistrict] = useState("Ernakulam");
  const [weather, setWeather] = useState<FarmerWeatherResponse | null>(null);
  const [plotsError, setPlotsError] = useState("");
  const [weatherError, setWeatherError] = useState("");
  const [weatherLoading, setWeatherLoading] = useState(false);
  const [backupBusy, setBackupBusy] = useState(false);
  const [backupNotice, setBackupNotice] = useState<{ kind: "success" | "error"; message: string } | null>(null);
  const backupInputRef = useRef<HTMLInputElement>(null);
  const weatherRequestId = useRef(0);

  const refreshPlots = useCallback(async () => {
    setPlotsError("");
    try {
      setPlots(await api.farmerPlots());
    } catch (reason) {
      setPlotsError(messageOf(reason, "The field could not be loaded. Check that the local API is running."));
    }
  }, []);

  const refreshWeather = useCallback(async () => {
    const currentRequestId = ++weatherRequestId.current;
    setWeatherLoading(true);
    setWeatherError("");
    try {
      const response = await api.farmerWeather(district);
      if (currentRequestId === weatherRequestId.current) setWeather(response);
    } catch (reason) {
      if (currentRequestId === weatherRequestId.current) {
        setWeatherError(messageOf(reason, "Weather could not be loaded. Check the API connection."));
      }
    } finally {
      if (currentRequestId === weatherRequestId.current) setWeatherLoading(false);
    }
  }, [district]);

  const refreshWorkspace = useCallback(async () => {
    await Promise.all([refreshPlots(), refreshWeather()]);
  }, [refreshPlots, refreshWeather]);

  useEffect(() => { void refreshPlots(); }, [refreshPlots]);
  useEffect(() => { void refreshWeather(); }, [refreshWeather]);
  useEffect(() => {
    let active = true;
    void api.crops({ limit: 100 }).then((page) => {
      if (active) setCrops(page.items);
    }).catch((reason: unknown) => {
      if (active) setPlotsError((current) => current || messageOf(reason, "The crop catalogue could not be loaded."));
    });
    return () => { active = false; };
  }, []);

  async function exportBackup() {
    setBackupBusy(true);
    setBackupNotice(null);
    try {
      const backup = await api.exportWorkspaceBackup();
      const blob = new Blob([JSON.stringify(backup, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      const now = new Date();
      const localDate = [
        now.getFullYear(),
        String(now.getMonth() + 1).padStart(2, "0"),
        String(now.getDate()).padStart(2, "0"),
      ].join("-");
      anchor.href = url;
      anchor.download = `agrosense-backup-${localDate}.json`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 0);
      setBackupNotice({ kind: "success", message: t("backupDownloaded") });
    } catch (reason) {
      setBackupNotice({
        kind: "error",
        message: messageOf(reason, "The workspace backup could not be exported."),
      });
    } finally {
      setBackupBusy(false);
    }
  }

  async function restoreBackup(event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget;
    const file = input.files?.[0] ?? null;
    input.value = "";
    if (!file) return;
    setBackupBusy(true);
    setBackupNotice(null);
    try {
      const result = await api.restoreWorkspaceBackup(file);
      await refreshPlots();
      setBackupNotice({
        kind: "success",
        message: t("backupRestored", { count: result.restored }),
      });
    } catch (reason) {
      setBackupNotice({
        kind: "error",
        message: messageOf(reason, "The workspace backup could not be restored."),
      });
    } finally {
      setBackupBusy(false);
    }
  }

  return (
    <section className="farmer-dashboard">
      <div className="farmer-welcome">
        <div>
          <span className="farmer-kicker">LOCAL FARMER WORKSPACE · KERALA</span>
          <h2>{t("farmWelcome")}</h2>
          <p>{t("farmWelcomeDescription")}</p>
        </div>
        <div className="farmer-welcome-actions">
          <div className="farmer-backup-actions">
            <button
              className="farmer-button farmer-secondary-button"
              type="button"
              onClick={() => void exportBackup()}
              disabled={backupBusy}
            >
              {backupBusy ? <LoaderCircle className="farmer-spin" size={14} /> : <Download size={14} />}
              {t("exportBackup")}
            </button>
            <button
              className="farmer-button farmer-secondary-button"
              type="button"
              onClick={() => backupInputRef.current?.click()}
              disabled={backupBusy}
            >
              <Upload size={14} />               {t("restoreBackup")}
            </button>
            <input
              ref={backupInputRef}
              className="farmer-backup-input"
              type="file"
              accept="application/json,.json"
              aria-label="Select AgroSense workspace backup JSON"
              onChange={(event) => void restoreBackup(event)}
            />
          </div>
          <div className="farmer-local-badge"><span /> Your plots are saved on this computer</div>
          <p className="farmer-backup-note">{t("backupNote")}</p>
          {backupNotice && (
            <p className={backupNotice.kind === "error" ? "farmer-error" : "farmer-backup-success"} role={backupNotice.kind === "error" ? "alert" : "status"}>
              {backupNotice.message}
            </p>
          )}
        </div>
      </div>

      <FieldPanel plots={plots} weather={weather} crops={crops} district={district} onRefresh={() => void refreshWorkspace()} />
      {plotsError && <p className="farmer-error" role="alert">{plotsError}</p>}

      <div className="farmer-two-column">
        <WeatherPanel
          district={district}
          setDistrict={setDistrict}
          plots={plots}
          weather={weather}
          loading={weatherLoading}
          error={weatherError}
          onRefresh={() => void refreshWeather()}
        />
        <DiseaseScanner district={district} />
      </div>
      <MarketPanel district={district} />
    </section>
  );
}
