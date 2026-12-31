const API_URL = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";
const LOCAL_API_MODE = import.meta.env.MODE !== "test" && import.meta.env.VITE_LOCAL_FARMER_MODE === "true";

export type Integration = {
  configured: boolean;
  status: string;
  detail: string;
};

export type CurrentWeatherResponse = {
  provider: string;
  source_url: string;
  attribution: string;
  data_kind: "current_model_estimate";
  time_standard: "UTC";
  latitude: number;
  longitude: number;
  timestamp: string;
  requested_at: string;
  units: Record<string, string>;
  values: Record<string, number | null>;
  cached_for_seconds: number;
};

export type PlatformStatus = {
  api: "online" | "offline";
  database: "connected" | "unavailable";
  public_demo_mode: boolean;
  integrations: Record<string, Integration>;
  models: Record<string, Integration>;
};

export type AdminSummary = {
  users: number;
  farms: number;
  plots: number;
  districts: number;
  crops: number;
  verified_crop_profiles: number;
  verified_district_associations: number;
  source_references: number;
  integrations: Record<string, Integration>;
  models: Record<string, Integration>;
};

export type GeoJSONPosition = [number, number];
export type GeoJSONPolygonCoordinates = GeoJSONPosition[][];

export type GeoJSONBoundary = {
  type: "Polygon";
  coordinates: GeoJSONPolygonCoordinates;
} | {
  type: "MultiPolygon";
  coordinates: GeoJSONPolygonCoordinates[];
};

export type Farm = {
  id: string;
  name: string;
  location: string | null;
  boundary: GeoJSONBoundary | null;
  created_at: string;
};

export type Plot = {
  id: string;
  farm_id: string;
  name: string;
  crop: string | null;
  crop_id: string | null;
  area_value: number | null;
  area_unit: "acres" | "hectares" | null;
  latitude: number | null;
  longitude: number | null;
  boundary: GeoJSONBoundary | null;
  created_at: string;
};

export type DashboardSummary = {
  farm_count: number;
  plot_count: number;
};

export type WeatherRecord = {
  timestamp: string;
  values: Record<string, number | null>;
};

export type WeatherResponse = {
  provider: string;
  source_url: string;
  attribution: string;
  data_kind: "historical_gridded_estimate" | "forecast_model_estimate";
  time_standard: "UTC";
  latitude: number;
  longitude: number;
  requested_at: string;
  timezone?: string;
  units: Record<string, string>;
  records: WeatherRecord[];
  daily_units?: Record<string, string>;
  daily_records?: Array<{
    date: string;
    values: Record<string, number | null>;
  }>;
  cached_for_seconds: number;
};

export type MarketPriceRecord = {
  commodity: string;
  market: string;
  state: string;
  district: string;
  variety: string | null;
  market_date: string;
  prices: {
    minimum: number | null;
    maximum: number | null;
    modal: number | null;
  };
};

export type MarketPricesResponse = {
  provider: string;
  source_url: string;
  attribution: string;
  license: string;
  data_kind: "daily_market_reported_prices";
  state: string;
  commodity: string;
  district: string | null;
  currency: string;
  price_unit: string;
  requested_at: string;
  source_updated_at: string | null;
  records: MarketPriceRecord[];
  cached_for_seconds: number;
};

export type FarmerPlot = {
  id: string;
  crop: string;
  planted_date: string;
  area: number;
  area_unit: "acres" | "hectares";
  row_info: string;
  grid_slot: number;
  created_at: string;
  district?: string | null;
  block_name?: string | null;
  panchayath?: string | null;
  soil_type?: SoilType | null;
  soil_ph?: number | null;
  soil_notes?: string | null;
};

export type SoilType =
  | "coastal_sandy"
  | "laterite"
  | "alluvial"
  | "loamy"
  | "wetland_clay"
  | "unknown";

export type SoilAnalysisResponse = {
  input_kind: "soil_health_card" | "soil_photo" | "unclear";
  soil_type: SoilType;
  soil_ph: number | null;
  nitrogen_note: string | null;
  phosphorus_note: string | null;
  potassium_note: string | null;
  organic_carbon_note: string | null;
  confidence_note: string;
  requires_review: boolean;
  analysis_mode: "gemini_vision" | "unavailable";
};

export type SoilCropMatch = {
  crop: string;
  fit_level: "best_fit" | "moderate" | "needs_amendment";
  reason: string;
};

export type SoilRecommendationResponse = {
  recommended_crops: string[];
  recommendation_note: string;
  crop_matches: SoilCropMatch[];
  model_name: string;
  confidence: number | null;
  uncertainty: "low" | "moderate" | "high";
  evidence_sources: string[];
};

export type WorkspaceBackup = {
  schema_version: 1;
  exported_at: string;
  settings: {
    storage: "local SQLite";
    scope: "plot records only";
  };
  plots: FarmerPlot[];
};

export type SprayWindow = {
  status: "safe" | "caution" | "delay" | "unavailable";
  note: string;
};

export type LocalAccount = {
  id: string;
  name: string;
  email: string;
  role: "admin" | "farmer";
  district: string;
  created_at: string;
};

export type LocalCropInput = {
  common_name: string;
  category_id: string;
  scientific_name: string | null;
  temperature_min_celsius: number | null;
  temperature_max_celsius: number | null;
  rainfall_min_mm_year: number | null;
  rainfall_max_mm_year: number | null;
};

export type FarmerWeatherResponse = {
  district: string;
  latitude: number;
  longitude: number;
  provider: string;
  source_url: string;
  attribution: string;
  mode: "live" | "unavailable";
  current: {
    temperature_c: number | null;
    humidity_percent: number | null;
    rainfall_mm: number | null;
    wind_speed_kmh: number | null;
  };
  forecast: Array<{
    date: string;
    temperature_max_c: number;
    temperature_min_c: number;
    rainfall_mm: number;
    wind_speed_max_kmh: number;
  }>;
  last_updated: string | null;
  cached: boolean;
  message: string | null;
  plant_health: Array<{ plot_id: string; score: number | null; status: string }>;
  alerts: Array<{ plot_id: string; message: string; level: string }>;
  spray_status?: SprayWindow["status"];
  spray_note?: string;
};

export type FarmerMarketRatesResponse = {
  provider: string;
  source_url: string | null;
  district: string;
  currency: string;
  price_unit: string;
  last_updated: string | null;
  rate_label: string;
  notice: string;
  cached: boolean;
  records: Array<{
    crop: string;
    market: string;
    district: string;
    rate_per_kg: number;
    rate_per_quintal: number;
    trend: "up" | "down" | "stable" | "unknown";
    trend_basis: string;
    last_updated: string | null;
    rate_label: string;
  }>;
};

export type ApplicationStep = {
  step: number;
  timing: "morning" | "evening" | "morning_or_evening" | "as_needed";
  instruction: string;
};

export type BioFertilizerPlan = {
  primary_biofertilizers: string[];
  exact_dosage: string;
  application_steps: ApplicationStep[];
  agronomic_note: string;
};

export type LeafScanPrediction = {
  disease_key: string;
  plant_name: string | null;
  disease_name: string;
  confidence: number;
};

export type LeafScanResponse = {
  analysis_mode: "model" | "color_fallback" | "gemini_vision";
  identification_source:
    | "clip_and_disease_model"
    | "clip_only"
    | "disease_model_only"
    | "color_fallback"
    | "gemini_vision";
  status: "healthy" | "diseased" | "uncertain" | "fallback";
  is_uncertain: boolean;
  is_calibrated: boolean;
  disease_key: string;
  plant_name: string | null;
  plant_part: "leaf" | "fruit" | "stem" | "whole_plant" | "unknown" | null;
  disease_name: string;
  visible_symptoms: string | null;
  confidence: number;
  health_percentage: number | null;
  message: string | null;
  top_predictions: LeafScanPrediction[];
  biofertilizer_plan: BioFertilizerPlan | null;
  spray_window?: SprayWindow | null;
};

export type CropDiagnosis = LeafScanResponse;

export type MonthlyClimateResponse = {
  provider: string;
  source_url: string;
  attribution: string;
  data_kind: "multi_year_monthly_gridded_estimate";
  time_standard: string;
  source_datasets: string[];
  latitude: number;
  longitude: number;
  start_year: number;
  end_year: number;
  units: Record<string, string>;
  records: Array<{
    month: number;
    values: Record<string, number | null>;
    years_with_data: Record<string, number>;
  }>;
  cached_for_seconds: number;
  limitation: string;
};

export type IdukkiPepperReadiness = {
  status: "evidence_incomplete";
  assessment: "not_computed";
  crop: { id: string; name: string; scientific_name: string | null; verification_status: VerificationStatus } | null;
  district: { id: string; name: string } | null;
  crop_profile: {
    verification_status: VerificationStatus;
    temperature_min_celsius: number | null;
    temperature_max_celsius: number | null;
    rainfall_min_mm_year: number | null;
    rainfall_max_mm_year: number | null;
    soil_type: string | null;
    soil_ph_min: number | null;
    soil_ph_max: number | null;
    sources: Array<{ title: string; publisher: string; url: string; license: string | null }>;
  } | null;
  district_associations: Array<{
    suitability_status: "suitable" | "not_suitable" | "under_review";
    verification_status: VerificationStatus;
    variety: string | null;
    sources: Array<{ title: string; publisher: string; url: string; license: string | null }>;
  }>;
  readiness: {
    verified_climate_ranges: boolean;
    verified_district_association: boolean;
    georeferenced_soil_samples: boolean;
    pepper_yield_observations: boolean;
    climate_suitability_result: boolean;
  };
  blockers: string[];
};

export type ResearchDocument = {
  id: string;
  filename: string;
  content_type: string;
  sha256: string;
  uploaded_at: string;
  page_count: number;
  extraction_method: "text" | "text+ocr";
};

export type ResearchCitation = {
  document_id: string;
  filename: string;
  page: number;
  citation: string;
};

export type LocalCopilotResponse = {
  answer: string;
  sources: string[];
  mode: "local-sqlite";
  district: string;
};

export type LocalResearchDocument = ResearchDocument & {
  size_bytes: number;
};

export type LocalResearchCitation = {
  source: string;
  excerpt: string;
  page: number;
  document_id: string | null;
};

export type LocalResearchResponse = {
  answer: string;
  citations: LocalResearchCitation[];
  mode: "local-sqlite";
};

export type ResearchModelStatus = {
  available: boolean;
  model_id?: string;
  model_type?: string;
  feature_columns?: string[];
  target_column?: string;
  split_strategy?: string;
  training_rows?: number;
  holdout_rows?: number;
  metrics?: Record<string, number | null>;
  limitations?: string[];
  detail?: string;
};

export type DataIntelligenceSummary = {
  total_sources: number;
  portfolio_status_counts: Record<string, number>;
  commercial_approval_counts: Record<string, number>;
  inventory_acquisition_counts: Record<string, number>;
  acquisition_status_counts: Record<string, number>;
  archive_integrity_status_counts: Record<string, number>;
  data_quality_status_counts: Record<string, number>;
  manifest_request_count: number;
  manifest_reported_success_count: number;
  training_eligible_count: number;
  weather_decision: string;
  weather_training_status: string;
  metadata_warnings: string[];
  validation_warnings: string[];
};

export type VerificationStatus = "pending" | "verified" | "rejected";
export type Page<T> = {
  items: T[];
  total: number;
  limit: number;
  offset: number;
};

export type District = {
  id: string;
  name: string;
  slug: string;
  state_name: string;
};

export type CropCategory = {
  id: string;
  name: string;
  slug: string;
  display_order: number;
};

export type AgriculturalSource = {
  id: string;
  title: string;
  publisher: string;
  url: string;
  license: string | null;
  accessed_on: string | null;
  notes: string | null;
};

export type Crop = {
  id: string;
  common_name: string;
  slug: string;
  scientific_name: string | null;
  category: CropCategory;
  verification_status: VerificationStatus;
  updated_at: string;
};

export type CropProfile = {
  crop_id: string;
  temperature_min_celsius: number | null;
  temperature_max_celsius: number | null;
  rainfall_min_mm_year: number | null;
  rainfall_max_mm_year: number | null;
  soil_type: string | null;
  soil_ph_min: number | null;
  soil_ph_max: number | null;
  planting_season: string | null;
  irrigation_requirements: string | null;
  fertilizer_recommendations: string | null;
  cultivation_practices: string | null;
  plant_spacing_min_cm: number | null;
  plant_spacing_max_cm: number | null;
  growth_duration_min_days: number | null;
  growth_duration_max_days: number | null;
  harvesting_information: string | null;
  common_pests_diseases: string[];
  expected_yield_min: number | null;
  expected_yield_max: number | null;
  expected_yield_unit: string | null;
  sources: AgriculturalSource[];
  verification_status: VerificationStatus;
  last_updated_at: string;
};

export type CropVariety = {
  id: string;
  crop_id: string;
  name: string;
  scientific_name: string | null;
  description: string | null;
  sources: AgriculturalSource[];
  verification_status: VerificationStatus;
  last_updated_at: string;
};

export type DistrictCropAssociation = {
  id: string;
  district_id: string;
  crop_id: string;
  crop_name: string;
  variety_id: string | null;
  variety_name: string | null;
  suitability_status: "suitable" | "not_suitable" | "under_review";
  verification_status: VerificationStatus;
  notes: string | null;
  sources: AgriculturalSource[];
  last_updated_at: string;
};

export type DataSourceSummary = {
  id: string;
  name: string;
  publisher: string;
  license: string | null;
  dataset_version: string | null;
  version_status: string;
  portfolio_status: string;
  commercial_approval_status: string;
  commercial_use_status: string;
  inventory_acquisition_status: string;
  acquisition_status: string;
  archive_integrity_status: string;
  data_quality_status: string;
  validation_warnings: string[];
  last_checked: string | null;
};

export type DataSourceArtifact = {
  request_number: number;
  filename: string;
  request_status: string;
  retrieved_at: string | null;
  size_bytes: number | null;
  actual_size_bytes: number | null;
  sha256: string | null;
  checksum_verified: boolean;
  content_length_verified: boolean | null;
  zip_crc_valid: boolean | null;
  zip_format_valid: boolean | null;
  acquisition_status: string;
  archive_integrity_status: string;
  data_quality_status: string;
  status_explanation: string;
  validation_warnings: string[];
};

export type DataSourceAcquisition = {
  id: string;
  name: string;
  inventory_status: string;
  acquisition_status: string;
  archive_integrity_status: string;
  data_quality_status: string;
  status_explanation: string;
  validation_warnings: string[];
  artifacts: DataSourceArtifact[];
};

export type DataSourceAcquisitionPage = Page<DataSourceAcquisition> & {
  validation_warnings: string[];
};

export type WeatherArchiveQuality = {
  request_number: number;
  decision: string;
  training_status: string;
  dynamic_timestamp_count: number;
  coverage_start_utc: string | null;
  coverage_end_utc: string | null;
  observed_gap_hours: number[];
  global_grid_missing_fraction: number;
  missingness_scope: string;
  warning: string;
};

export type DataQualityResponse = {
  overall_decision: string;
  overall_training_status: string;
  archives: WeatherArchiveQuality[];
};

export type TrainingEligibilityItem = {
  id: string;
  name: string;
  eligible_for_training: boolean;
  status: string;
  reasons: string[];
};

export type TrainingEligibilityResponse = {
  total_sources: number;
  eligible_count: number;
  items: Page<TrainingEligibilityItem>;
  note: string;
};

export type CatalogueCompletenessResponse = {
  districts_total: number;
  crop_categories_total: number;
  crops_total: number;
  crop_profiles_total: number;
  verified_crop_profiles: number;
  crop_profile_coverage_percent: number | null;
  crop_varieties_total: number;
  districts_with_suitability: number;
  district_crop_associations_total: number;
  district_suitability_coverage_percent: number | null;
};

export type DataProvenanceItem = {
  id: string;
  name: string;
  publisher: string;
  license: string | null;
  dataset_version: string | null;
  version_status: string;
  last_checked: string | null;
  acquisition_status: string;
  archive_integrity_status: string;
  data_quality_status: string;
  validation_warnings: string[];
  artifacts: DataSourceArtifact[];
};

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
    this.name = "ApiError";
  }
}

function token() {
  return sessionStorage.getItem("agrosense_token");
}

function localToken() {
  return sessionStorage.getItem("agrosense_local_token");
}

function localApiMode() {
  return LOCAL_API_MODE || Boolean(localToken());
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (typeof init.body === "string" && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const authToken = path === "/api/auth/me" || path.startsWith("/api/admin/")
    ? localToken()
    : token();
  if (authToken) headers.set("Authorization", `Bearer ${authToken}`);
  const response = await fetch(`${API_URL}${path}`, { ...init, headers });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    const message = typeof detail === "string"
      ? detail
      : Array.isArray(detail)
        ? detail.map((item: { msg?: string }) => item.msg).filter(Boolean).join("; ")
        : `Request failed (${response.status})`;
    throw new ApiError(message, response.status);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export const api = {
  farmerHealth: () => request<{ status: string }>("/api/health"),
  farmerPlots: () => request<FarmerPlot[]>("/api/plots"),
  analyzeSoil: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<SoilAnalysisResponse>("/api/soil/analyze", {
      method: "POST",
      body,
    });
  },
  recommendSoilCrops: (recommendation: {
    district: string;
    block_name: string | null;
    panchayath: string | null;
    soil_type: SoilType | null;
    soil_ph: number | null;
    nitrogen: number | null;
    phosphorus: number | null;
    potassium: number | null;
    temperature_c: number | null;
    humidity_percent: number | null;
    rainfall_mm: number | null;
    language: "en" | "ml";
  }) =>
    request<SoilRecommendationResponse>("/api/soil/recommend", {
      method: "POST",
      body: JSON.stringify(recommendation),
    }),
  exportWorkspaceBackup: () => request<WorkspaceBackup>("/api/workspace/backup"),
  restoreWorkspaceBackup: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<{ restored: number; message: string }>("/api/workspace/restore", {
      method: "POST",
      body,
    });
  },
  createFarmerPlot: (plot: Omit<FarmerPlot, "id" | "grid_slot" | "created_at">) =>
    request<FarmerPlot>("/api/plots", { method: "POST", body: JSON.stringify(plot) }),
  deleteFarmerPlot: (plotId: string) =>
    request<void>(`/api/plots/${encodeURIComponent(plotId)}`, { method: "DELETE" }),
  farmerWeather: (district: string) =>
    request<FarmerWeatherResponse>(`/api/weather?${new URLSearchParams({ district })}`),
  farmerMarketRates: (district: string) =>
    request<FarmerMarketRatesResponse>(`/api/market-rates?${new URLSearchParams({ district })}`),
  askLocalCopilot: (question: string, district?: string, language: "en" | "ml" = "en") =>
    request<LocalCopilotResponse>("/api/copilot/ask", {
      method: "POST",
      body: JSON.stringify({ question, district, language }),
    }),
  localResearchDocuments: (search = "") => {
    const params = new URLSearchParams({ limit: "100", offset: "0" });
    if (search.trim()) params.set("search", search.trim());
    return request<{ items: LocalResearchDocument[]; total: number; limit: number; offset: number }>(
      `/api/research/docs?${params}`,
    );
  },
  uploadLocalResearchDocument: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<LocalResearchDocument>("/api/research/docs", { method: "POST", body });
  },
  deleteLocalResearchDocument: (documentId: string) =>
    request<void>(`/api/research/docs/${encodeURIComponent(documentId)}`, { method: "DELETE" }),
  askLocalResearch: (query: string, limit = 3, language: "en" | "ml" = "en") =>
    request<LocalResearchResponse>("/api/research/ask", {
      method: "POST",
      body: JSON.stringify({ query, limit, language }),
    }),
  diagnoseCrop: (file: File, district = "Ernakulam") => {
    const body = new FormData();
    body.append("file", file);
    body.append("district", district);
    return request<CropDiagnosis>("/api/diagnose", { method: "POST", body });
  },
  status: () => request<PlatformStatus>("/api/v1/status"),
  adminSummary: () => request<AdminSummary>("/api/v1/admin/summary"),
  historicalWeather: (latitude: number, longitude: number, startDate: string, endDate: string) => {
    const params = new URLSearchParams({
      latitude: String(latitude),
      longitude: String(longitude),
      start_date: startDate,
      end_date: endDate,
    });
    return request<WeatherResponse>(`/api/v1/weather/history?${params}`);
  },
  currentWeather: (latitude: number, longitude: number) => {
    const params = new URLSearchParams({ latitude: String(latitude), longitude: String(longitude) });
    return request<CurrentWeatherResponse>(`/api/v1/weather/current?${params}`);
  },
  weatherForecast: (latitude: number, longitude: number) => {
    const params = new URLSearchParams({ latitude: String(latitude), longitude: String(longitude) });
    return request<WeatherResponse>(`/api/v1/weather/forecast?${params}`);
  },
  marketPrices: (commodity: string, district?: string) => {
    const params = new URLSearchParams({ commodity, limit: "20" });
    if (district) params.set("district", district);
    return request<MarketPricesResponse>(`/api/v1/markets/prices?${params}`);
  },
  monthlyClimate: (latitude: number, longitude: number, startYear: number, endYear: number) => {
    const params = new URLSearchParams({
      latitude: String(latitude),
      longitude: String(longitude),
      start_year: String(startYear),
      end_year: String(endYear),
    });
    return request<MonthlyClimateResponse>(`/api/v1/weather/climate-monthly?${params}`);
  },
  idukkiBlackPepperReadiness: () =>
    request<IdukkiPepperReadiness>("/api/v1/agricultural-research/idukki-black-pepper"),
  researchDocuments: (limit = 50, offset = 0) =>
    request<{ items: ResearchDocument[]; total: number; limit: number; offset: number }>(
      `/api/v1/research/documents?limit=${limit}&offset=${offset}`,
    ),
  uploadResearchDocument: (file: File, ocr = false) => {
    const body = new FormData();
    body.append("file", file);
    body.append("ocr", String(ocr));
    return request<ResearchDocument>("/api/v1/research/documents", { method: "POST", body });
  },
  deleteResearchDocument: (documentId: string) =>
    request<void>(`/api/v1/research/documents/${encodeURIComponent(documentId)}`, { method: "DELETE" }),
  answerResearch: (query: string, limit = 5) =>
    request<{
      answer: string;
      mode: string;
      citations: ResearchCitation[];
      warning: string | null;
    }>("/api/v1/research/answer", {
      method: "POST",
      body: JSON.stringify({ query, limit }),
    }),
  researchModelStatus: () => request<ResearchModelStatus>("/api/v1/research/ml/status"),
  trainResearchModel: (form: FormData) =>
    request<ResearchModelStatus>("/api/v1/research/ml/train", { method: "POST", body: form }),
  predictResearchModel: (features: Record<string, number | string | null>) =>
    request<{
      model_id: string;
      target: string;
      prediction: number;
      predicted_at: string;
      warning: string;
    }>("/api/v1/research/ml/predict", {
      method: "POST",
      body: JSON.stringify({ features }),
    }),
  researchPredictionHistory: () =>
    request<{ items: Array<Record<string, unknown>>; total: number }>("/api/v1/research/ml/history"),
  dashboardSummary: () => request<DashboardSummary>("/api/v1/dashboard/summary"),
  dataIntelligenceSummary: () =>
    request<DataIntelligenceSummary>("/api/v1/data-intelligence/summary"),
  dataIntelligenceSources: (limit = 50, offset = 0) =>
    request<Page<DataSourceSummary>>(
      `/api/v1/data-intelligence/sources?limit=${limit}&offset=${offset}`,
    ),
  dataIntelligenceAcquisitions: (limit = 50, offset = 0) =>
    request<DataSourceAcquisitionPage>(
      `/api/v1/data-intelligence/acquisitions?limit=${limit}&offset=${offset}`,
    ),
  dataIntelligenceQuality: () =>
    request<DataQualityResponse>("/api/v1/data-intelligence/quality"),
  dataIntelligenceTrainingEligibility: (limit = 50, offset = 0) =>
    request<TrainingEligibilityResponse>(
      `/api/v1/data-intelligence/training-eligibility?limit=${limit}&offset=${offset}`,
    ),
  dataIntelligenceCatalogue: () =>
    request<CatalogueCompletenessResponse>(
      localApiMode()
        ? "/api/data-intelligence/catalogue-completeness"
        : "/api/v1/data-intelligence/catalogue-completeness",
    ),
  dataIntelligenceProvenance: (limit = 50, offset = 0) =>
    request<Page<DataProvenanceItem>>(
      `/api/v1/data-intelligence/provenance?limit=${limit}&offset=${offset}`,
    ),
  districts: (limit = 50, offset = 0) =>
    request<Page<District>>(`${localApiMode() ? "/api/catalogue/districts" : "/api/v1/districts"}?limit=${limit}&offset=${offset}`),
  cropCategories: (limit = 50, offset = 0) =>
    request<Page<CropCategory>>(`${localApiMode() ? "/api/catalogue/crop-categories" : "/api/v1/crop-categories"}?limit=${limit}&offset=${offset}`),
  crops: (filters: { categoryId?: string; search?: string; limit?: number; offset?: number } = {}) => {
    const params = new URLSearchParams();
    if (filters.categoryId) params.set("category_id", filters.categoryId);
    if (filters.search?.trim()) params.set("search", filters.search.trim());
    params.set("limit", String(filters.limit ?? 50));
    params.set("offset", String(filters.offset ?? 0));
    return request<Page<Crop>>(`${localApiMode() ? "/api/catalogue/crops" : "/api/v1/crops"}?${params.toString()}`);
  },
  localCrops: (filters: { categoryId?: string; search?: string; limit?: number; offset?: number } = {}) => {
    const params = new URLSearchParams();
    if (filters.categoryId) params.set("category_id", filters.categoryId);
    if (filters.search?.trim()) params.set("search", filters.search.trim());
    params.set("limit", String(filters.limit ?? 50));
    params.set("offset", String(filters.offset ?? 0));
    return request<Page<Crop>>(`/api/catalogue/crops?${params.toString()}`);
  },
  crop: (cropId: string) => request<Crop>(`${localApiMode() ? "/api/catalogue/crops" : "/api/v1/crops"}/${encodeURIComponent(cropId)}`),
  cropProfile: (cropId: string) =>
    request<CropProfile>(`${localApiMode() ? "/api/catalogue/crops" : "/api/v1/crops"}/${encodeURIComponent(cropId)}/profile`),
  cropVarieties: (cropId: string, limit = 50, offset = 0) =>
    request<Page<CropVariety>>(
      `${localApiMode() ? "/api/catalogue/crops" : "/api/v1/crops"}/${encodeURIComponent(cropId)}/varieties?limit=${limit}&offset=${offset}`,
    ),
  districtCrops: (districtId: string, limit = 50, offset = 0) =>
    request<Page<DistrictCropAssociation>>(
      `${localApiMode() ? "/api/catalogue/districts" : "/api/v1/districts"}/${encodeURIComponent(districtId)}/crops?limit=${limit}&offset=${offset}`,
    ),
  farms: () => request<Farm[]>("/api/v1/farms"),
  farm: (farmId: string) => request<Farm>(`/api/v1/farms/${encodeURIComponent(farmId)}`),
  createFarm: (name: string, location: string, boundary?: GeoJSONBoundary | null) =>
    request<Farm>("/api/v1/farms", {
      method: "POST",
      body: JSON.stringify({ name, location, boundary }),
    }),
  updateFarm: (farmId: string, changes: { name?: string; location?: string | null; boundary?: GeoJSONBoundary | null }) =>
    request<Farm>(`/api/v1/farms/${encodeURIComponent(farmId)}`, {
      method: "PATCH",
      body: JSON.stringify(changes),
    }),
  deleteFarm: (farmId: string) =>
    request<void>(`/api/v1/farms/${encodeURIComponent(farmId)}`, { method: "DELETE" }),
  plots: (farmId: string) =>
    request<Plot[]>(`/api/v1/farms/${encodeURIComponent(farmId)}/plots`),
  createPlot: (farmId: string, plot: {
    name?: string;
    crop?: string | null;
    crop_id?: string | null;
    area_value?: number | null;
    area_unit?: "acres" | "hectares" | null;
    latitude?: number | null;
    longitude?: number | null;
    boundary?: GeoJSONBoundary | null;
  }) =>
    request<Plot>(`/api/v1/farms/${encodeURIComponent(farmId)}/plots`, {
      method: "POST",
      body: JSON.stringify(plot),
    }),
  updatePlot: (
    farmId: string,
    plotId: string,
    changes: {
      name?: string;
      crop?: string | null;
      crop_id?: string | null;
      area_value?: number | null;
      area_unit?: "acres" | "hectares" | null;
      latitude?: number | null;
      longitude?: number | null;
      boundary?: GeoJSONBoundary | null;
    },
  ) =>
    request<Plot>(
      `/api/v1/farms/${encodeURIComponent(farmId)}/plots/${encodeURIComponent(plotId)}`,
      { method: "PATCH", body: JSON.stringify(changes) },
    ),
  deletePlot: (farmId: string, plotId: string) =>
    request<void>(
      `/api/v1/farms/${encodeURIComponent(farmId)}/plots/${encodeURIComponent(plotId)}`,
      { method: "DELETE" },
    ),
  signIn: async (email: string, password: string) => {
    const result = await request<{ access_token: string; must_change_password: boolean }>("/api/v1/auth/token", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ username: email, password }),
    });
    sessionStorage.setItem("agrosense_token", result.access_token);
    return result.must_change_password;
  },
  changePassword: (newPassword: string) =>
    request<{ status: string }>("/api/v1/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ new_password: newPassword }),
    }),
  register: (email: string, password: string) =>
    request<{ id: string }>("/api/v1/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  localSignIn: async (email: string, password: string) => {
    const result = await request<{ access_token: string; user: LocalAccount }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    sessionStorage.setItem("agrosense_local_token", result.access_token);
    return result.user;
  },
  localRegister: async (name: string, email: string, password: string, district: string) => {
    const result = await request<{ access_token: string; user: LocalAccount }>("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({ name, email, password, district }),
    });
    sessionStorage.setItem("agrosense_local_token", result.access_token);
    return result.user;
  },
  localCurrentUser: () => request<LocalAccount>("/api/auth/me"),
  localAdminUsers: () => request<LocalAccount[]>("/api/admin/users"),
  localCreateCrop: (crop: LocalCropInput) =>
    request<Crop>("/api/admin/crops", { method: "POST", body: JSON.stringify(crop) }),
  localUpdateCrop: (cropId: string, crop: LocalCropInput) =>
    request<Crop>(`/api/admin/crops/${encodeURIComponent(cropId)}`, {
      method: "PATCH",
      body: JSON.stringify(crop),
    }),
  localDeleteCrop: (cropId: string) =>
    request<void>(`/api/admin/crops/${encodeURIComponent(cropId)}`, { method: "DELETE" }),
  localSignOut: () => sessionStorage.removeItem("agrosense_local_token"),
  signOut: () => sessionStorage.removeItem("agrosense_token"),
};
