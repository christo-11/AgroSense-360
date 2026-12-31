import { useEffect, useState } from "react";
import { RefreshCw, TrendingDown, TrendingUp } from "lucide-react";
import { api, ApiError, type Crop, type District, type FarmerMarketRatesResponse, type MarketPricesResponse } from "../api";

type Props = {
  authenticated: boolean;
  fixedCommodity?: string;
  compact?: boolean;
  onRequestSignIn?: () => void;
};

function formatPrice(value: number | null, currency: string) {
  if (value === null) return "Not reported";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency,
    maximumFractionDigits: 0,
  }).format(value);
}

function formatDate(value: string) {
  const parsed = new Date(`${value}T00:00:00Z`);
  return Number.isNaN(parsed.getTime())
    ? value
    : new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeZone: "UTC" }).format(parsed);
}

function marketErrorMessage(reason: unknown, fallback: string) {
  return reason instanceof ApiError ? reason.message : fallback;
}

function LegacyMarketWorkspace({
  authenticated,
  fixedCommodity,
  compact = false,
  onRequestSignIn,
}: Props) {
  const [crops, setCrops] = useState<Crop[]>([]);
  const [districts, setDistricts] = useState<District[]>([]);
  const [commodity, setCommodity] = useState(fixedCommodity ?? "");
  const [district, setDistrict] = useState("");
  const [catalogueError, setCatalogueError] = useState("");
  const [result, setResult] = useState<MarketPricesResponse | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let active = true;
    setCatalogueError("");
    const cropRequest = fixedCommodity ? Promise.resolve(null) : api.crops({ limit: 100 });
    void Promise.all([cropRequest, api.districts(100)])
      .then(([cropPage, districtPage]) => {
        if (!active) return;
        if (cropPage) setCrops(cropPage.items);
        setDistricts(districtPage.items);
      })
      .catch((reason: unknown) => {
        if (active) {
          setCatalogueError(marketErrorMessage(reason, "Market filters could not be loaded. Check the API connection and retry."));
        }
      });
    return () => { active = false; };
  }, [fixedCommodity]);

  async function loadPrices() {
    if (!authenticated) {
      onRequestSignIn?.();
      return;
    }
    if (!commodity.trim()) {
      setError("Choose a crop to search for market prices.");
      return;
    }
    setLoading(true);
    setError("");
    setResult(null);
    try {
      setResult(await api.marketPrices(commodity.trim(), district || undefined));
    } catch (reason) {
      setError(marketErrorMessage(reason, "Market prices could not be loaded. Check the API connection and retry."));
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className={`market-workspace ${compact ? "market-workspace-compact" : ""}`}>
      {!authenticated && (
        <div className="market-unavailable">
          <strong>Sign in to view market prices</strong>
          <span>Market requests are available to signed-in farmers.</span>
          {onRequestSignIn && <button className="text-link" type="button" onClick={onRequestSignIn}>Sign in</button>}
        </div>
      )}
      {catalogueError && <p className="market-error" role="alert">{catalogueError}</p>}
      <div className="market-filters">
        {!fixedCommodity ? (
          <label>
            Crop
            <select value={commodity} onChange={(event) => setCommodity(event.target.value)} disabled={crops.length === 0}>
              <option value="">{crops.length ? "Choose a crop" : "Crop catalogue unavailable"}</option>
              {crops.map((crop) => <option key={crop.id} value={crop.common_name}>{crop.common_name}</option>)}
            </select>
          </label>
        ) : (
          <div className="market-selected-crop"><span>Crop</span><strong>{fixedCommodity}</strong></div>
        )}
        <label>
          Market district
          <select value={district} onChange={(event) => setDistrict(event.target.value)}>
            <option value="">All Kerala markets</option>
            {districts.map((item) => <option key={item.id} value={item.name}>{item.name}</option>)}
          </select>
        </label>
        <button className="button button-secondary" type="button" onClick={() => void loadPrices()} disabled={loading || !authenticated || !commodity.trim()}>
          <RefreshCw size={14} className={loading ? "spin" : ""} />
          {loading ? "Checking daily prices…" : "Find market prices"}
        </button>
      </div>

      {loading && <p className="market-state" role="status">Checking the daily market-price feed…</p>}
      {error && (
        <div className="market-error" role="alert">
          <span>{error}</span>
          <button className="text-link" type="button" onClick={() => void loadPrices()} disabled={loading}>Retry</button>
        </div>
      )}
      {result && (
        <>
          <p className="market-attribution">
            {result.provider} · Daily reported prices, not real-time quotes · Retrieved {new Date(result.requested_at).toLocaleString()}
            {result.source_updated_at ? ` · Source updated ${result.source_updated_at}` : " · Source update time not provided"}
            {" · "}<a href={result.source_url} target="_blank" rel="noreferrer">Source</a>
          </p>
          <div className="market-price-list">
            {result.records.map((record) => (
              <article className="market-price-card" key={`${record.district}-${record.market}-${record.market_date}`}>
                <div className="market-price-heading">
                  <strong>{record.market}</strong>
                  <span>{record.district}, {record.state}</span>
                </div>
                <p>Market date: {formatDate(record.market_date)}{record.variety ? ` · ${record.variety}` : ""}</p>
                <dl>
                  <div><dt>Minimum</dt><dd>{formatPrice(record.prices.minimum, result.currency)}</dd></div>
                  <div><dt>Maximum</dt><dd>{formatPrice(record.prices.maximum, result.currency)}</dd></div>
                  <div><dt>Modal</dt><dd>{formatPrice(record.prices.modal, result.currency)}</dd></div>
                </dl>
                <small>Reported in {result.currency} {result.price_unit}</small>
              </article>
            ))}
            {result.records.length === 0 && (
              <div className="market-unavailable">
                <TrendingUp size={18} />
                <strong>No daily records returned for this crop and market selection.</strong>
                <span>Try another district or check again later; no prices are estimated.</span>
              </div>
            )}
          </div>
          <p className="market-attribution">{result.attribution} {result.license}</p>
        </>
      )}
      {!result && !error && !loading && authenticated && (
        <p className="market-state">Prices are shown only when the government feed returns records for the selected crop and market.</p>
      )}
      {!compact && (
        <p className="market-attribution">
          Market dates follow the source’s daily reporting cadence. Prices are displayed as reported; missing values are not estimated.
        </p>
      )}
    </section>
  );
}

const LOCAL_MARKET_MODE = import.meta.env.MODE !== "test" && import.meta.env.VITE_LOCAL_FARMER_MODE === "true";
const LOCAL_MARKET_DISTRICTS = ["Ernakulam", "Idukki", "Wayanad", "Thrissur", "Kottayam"];

function LocalMarketWorkspace({ fixedCommodity, compact = false }: Pick<Props, "fixedCommodity" | "compact">) {
  const [crops, setCrops] = useState<Crop[]>([]);
  const [commodity, setCommodity] = useState(fixedCommodity ?? "");
  const [district, setDistrict] = useState("Ernakulam");
  const [result, setResult] = useState<FarmerMarketRatesResponse | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let active = true;
    void api.localCrops({ limit: 100 }).then((page) => {
      if (active) setCrops(page.items);
    }).catch((reason: unknown) => {
      if (active) setError(marketErrorMessage(reason, "The local crop catalogue could not be loaded."));
    });
    return () => { active = false; };
  }, []);

  async function loadPrices() {
    setLoading(true);
    setError("");
    setResult(null);
    try {
      setResult(await api.farmerMarketRates(district));
    } catch (reason) {
      setError(marketErrorMessage(reason, "Cached market rates could not be loaded."));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void loadPrices(); }, [district]);

  const records = (result?.records ?? []).filter((item) => !commodity || item.crop === commodity);
  const bestByCrop = new Map<string, number>();
  for (const record of records) {
    bestByCrop.set(record.crop, Math.max(bestByCrop.get(record.crop) ?? 0, record.rate_per_kg));
  }

  return (
    <section className={`market-workspace ${compact ? "market-workspace-compact" : ""}`}>
      <div className="market-filters">
        {!fixedCommodity ? (
          <label>
            Crop
            <select value={commodity} onChange={(event) => setCommodity(event.target.value)}>
              <option value="">All listed crops</option>
              {crops.map((crop) => <option key={crop.id} value={crop.common_name}>{crop.common_name}</option>)}
            </select>
          </label>
        ) : (
          <div className="market-selected-crop"><span>Crop</span><strong>{fixedCommodity}</strong></div>
        )}
        <label>
          Market district
          <select value={district} onChange={(event) => setDistrict(event.target.value)}>
            {LOCAL_MARKET_DISTRICTS.map((name) => <option key={name}>{name}</option>)}
          </select>
        </label>
        <button className="button button-secondary" type="button" onClick={() => void loadPrices()} disabled={loading}>
          <RefreshCw size={14} className={loading ? "spin" : ""} />
          {loading ? "Loading cached rates…" : "Refresh market rates"}
        </button>
      </div>
      {loading && !result && <p className="market-state" role="status">Loading district reference rates…</p>}
      {error && <p className="market-error" role="alert">{error}</p>}
      {result && (
        <>
          <p className="market-attribution">
            <strong>{result.rate_label}</strong> · {result.district}
            {result.last_updated ? ` · Last updated ${new Date(result.last_updated).toLocaleString()}` : " · No source date"}
            {" · "}{result.source_url ? <a href={result.source_url} target="_blank" rel="noreferrer">Source context</a> : <a href="https://ecostat.kerala.gov.in/mi-prices-dashboard" target="_blank" rel="noreferrer">Manual Kerala price check</a>}
          </p>
          <div className="farmer-table-wrap">
            <table className="farmer-market-table">
              <thead><tr><th>Crop</th><th>Nearby market</th><th>₹ / kg</th><th>₹ / quintal</th><th>Trend</th></tr></thead>
              <tbody>
                {records.map((record) => (
                  <tr key={`${record.crop}-${record.market}`}>
                    <td><strong>{record.crop}</strong>{record.rate_per_kg === bestByCrop.get(record.crop) && <span className="best-market-badge">Best nearby</span>}</td>
                    <td>{record.market}</td>
                    <td>₹{record.rate_per_kg.toLocaleString("en-IN", { maximumFractionDigits: 2 })}</td>
                    <td>₹{record.rate_per_quintal.toLocaleString("en-IN")}</td>
                    <td className={`market-trend trend-${record.trend}`} title={record.trend_basis}>
                      {record.trend === "up" ? <TrendingUp size={14} /> : record.trend === "down" ? <TrendingDown size={14} /> : <span>—</span>}
                      {record.trend === "unknown" ? "Not reported" : record.trend}
                    </td>
                  </tr>
                ))}
                {records.length === 0 && <tr><td colSpan={5}>No reference rates are listed for this crop selection.</td></tr>}
              </tbody>
            </table>
          </div>
          <p className="market-attribution">{result.notice}</p>
        </>
      )}
    </section>
  );
}

export default function MarketWorkspace(props: Props) {
  const hasLocalSession = typeof sessionStorage !== "undefined"
    && Boolean(sessionStorage.getItem("agrosense_local_token"));
  return LOCAL_MARKET_MODE || hasLocalSession
    ? <LocalMarketWorkspace fixedCommodity={props.fixedCommodity} compact={props.compact} />
    : <LegacyMarketWorkspace {...props} />;
}
