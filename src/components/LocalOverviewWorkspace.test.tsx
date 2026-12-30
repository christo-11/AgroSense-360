import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { api } from "../api";
import { LocalOverviewWorkspace } from "./FarmerDashboard";

vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      farmerHealth: vi.fn(),
      farmerPlots: vi.fn(),
      farmerWeather: vi.fn(),
      localCurrentUser: vi.fn(),
    },
  };
});

describe("LocalOverviewWorkspace", () => {
  beforeEach(() => {
    sessionStorage.setItem("agrosense_local_token", "local-test-token");
    vi.mocked(api.farmerHealth).mockResolvedValue({ status: "ok" });
    vi.mocked(api.farmerPlots).mockResolvedValue([{
      id: "plot-1",
      crop: "Black Pepper",
      planted_date: "2026-06-01",
      area: 0.5,
      area_unit: "acres",
      row_info: "North vines",
      grid_slot: 0,
      created_at: "2026-06-01T00:00:00Z",
    }]);
    vi.mocked(api.localCurrentUser).mockResolvedValue({
      id: "farmer-1",
      name: "Demo Farmer",
      email: "farmer@agrosense.local",
      role: "farmer",
      district: "Ernakulam",
      created_at: "2026-01-01T00:00:00Z",
    });
    vi.mocked(api.farmerWeather).mockResolvedValue({
      district: "Ernakulam",
      latitude: 9.9312,
      longitude: 76.2673,
      provider: "Open-Meteo",
      source_url: "https://open-meteo.com/",
      attribution: "Weather data by Open-Meteo.com.",
      mode: "live",
      current: {
        temperature_c: 29,
        humidity_percent: 70,
        rainfall_mm: 0,
        wind_speed_kmh: 8,
      },
      forecast: [],
      last_updated: "2026-06-01T00:00:00Z",
      cached: false,
      message: null,
      plant_health: [{ plot_id: "plot-1", score: 88, status: "healthy" }],
      alerts: [],
    });
  });

  afterEach(() => {
    cleanup();
    sessionStorage.clear();
    vi.clearAllMocks();
  });

  it("uses local health, account, plot and weather APIs without legacy sign-in states", async () => {
    const onOpenField = vi.fn();
    render(<LocalOverviewWorkspace onOpenField={onOpenField} />);

    expect(await screen.findByText("Local API connected")).toBeTruthy();
    expect(screen.getAllByText("Black Pepper")).toHaveLength(2);
    expect(screen.getByText("88/100")).toBeTruthy();
    expect(screen.getByText("29°")).toBeTruthy();
    expect(screen.queryByText("Backend not detected")).toBeNull();
    expect(screen.queryByText("Sign in to manage your plots")).toBeNull();
    expect(api.farmerHealth).toHaveBeenCalledOnce();
    expect(api.farmerPlots).toHaveBeenCalledOnce();
    expect(api.localCurrentUser).toHaveBeenCalledOnce();
    expect(api.farmerWeather).toHaveBeenCalledWith("Ernakulam");

    fireEvent.click(screen.getByRole("button", { name: "Open 3D field" }));
    expect(onOpenField).toHaveBeenCalledOnce();
  });
});
