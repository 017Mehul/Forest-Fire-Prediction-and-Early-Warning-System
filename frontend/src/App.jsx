import DashboardHome from "./pages/DashboardHome";
import FireRiskMap from "./pages/FireRiskMap";
import PredictionPanel from "./pages/PredictionPanel";
import AlertSystem from "./pages/AlertSystem";
import { useState, useCallback, useEffect } from "react";
import { Component } from "react";

class AppErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }
  static getDerivedStateFromError(error) {
    return { hasError: true };
  }
  componentDidCatch(error, errorInfo) {
    // Avoid logging exception objects/stacks that may contain user or request data.
  }
  render() {
    if (this.state.hasError) {
      return (
        <div style={{ padding: 24, fontFamily: "Segoe UI, Arial, sans-serif" }}>
          <h2 style={{ marginTop: 0 }}>UI error detected</h2>
          <p>Refresh the page. If the issue persists, contact the site maintainer.</p>
          
        </div>
      );
    }
    return this.props.children;
  }
}

const BASE_URL = (import.meta.env.VITE_API_URL || (import.meta.env.DEV ? "http://127.0.0.1:8000" : "")).replace(/\/$/, "");

function App() {
  const [activePage,   setActivePage]  = useState("dashboard");
  const [liveAlerts,   setLiveAlerts]  = useState([]);
  const [zoomTarget,   setZoomTarget]  = useState(null);
  const [selectedLocation, setSelectedLocation] = useState(null);
  const [zones,        setZones]       = useState([]);
  const [heatmapData,  setHeatmapData] = useState([]);
  const [satelliteError, setSatelliteError] = useState(false);
  const [dataLoading,  setDataLoading] = useState(true);

  // ── load zones + heatmap once on mount ──────────────────────────
  useEffect(() => {
    if (!BASE_URL) {
      setZones([]);
      setHeatmapData([]);
      setSatelliteError(true);
      setDataLoading(false);
      return;
    }
    // Zones are explicitly baseline data when no live zone provider is configured.
    fetch(`${BASE_URL}/zones`)
      .then(r => r.ok ? r.json() : Promise.reject(new Error("zones unavailable")))
      .then(data => setZones(Array.isArray(data) ? data : (data.zones || [])))
      .catch(() => setZones([]));

    let active = true;
    let request;
    async function refreshDetections() {
      request?.abort();
      request = new AbortController();
      try {
        const result = await fetch(`${BASE_URL}/fires`, { cache: "no-store", signal: request.signal });
        if (!result.ok) throw new Error("Satellite feed unavailable");
        const payload = await result.json();
        if (active) {
          if (!Array.isArray(payload.detections)) throw new Error("Invalid satellite result");
          setHeatmapData(payload.detections);
          setSatelliteError(false);
        }
      } catch (error) {
        if (active && error.name !== "AbortError") {
          setHeatmapData([]);
          setSatelliteError(true);
        }
      } finally {
        if (active) setDataLoading(false);
      }
    }
    refreshDetections();
    const refresh = setInterval(refreshDetections, 5 * 60 * 1000);
    return () => { active = false; clearInterval(refresh); request?.abort(); };
  }, []);

  // ── computed dashboard metrics ───────────────────────────────────
  const highRiskZones  = zones.filter(z => z.risk > 70).length;
  const avgTemp        = zones.length ? (zones.reduce((s, z) => s + z.temperature, 0) / zones.length).toFixed(1) : "—";
  const avgVegetation  = zones.length ? (zones.reduce((s, z) => s + z.vegetation,  0) / zones.length).toFixed(0) : "—";
  const activeHotspots = heatmapData.length;
  const topZone        = zones.length ? zones.reduce((a, b) => a.risk > b.risk ? a : b) : null;
  const avgHumidity    = zones.length ? (zones.reduce((s, z) => s + z.humidity, 0) / zones.length).toFixed(0) : "—";
  const avgWind        = zones.length ? (zones.reduce((s, z) => s + z.wind,     0) / zones.length).toFixed(0) : "—";

  const metrics = {
    highRiskZones,
    avgTemp,
    avgVegetation,
    activeAlerts: liveAlerts.filter(alert => alert.status === "ACTIVE" || alert.status === "ESCALATED").length,
    activeHotspots,
    topZone,
    avgHumidity,
    avgWind,
    loading: dataLoading,
  };

  // Only freshly fetched satellite observations can enter the review queue.
  // Simulations and baseline scores are never shown as incident alerts.
  useEffect(() => {
    const newest = heatmapData.reduce((latest, item) =>
      !latest || item.acquired_at > latest.acquired_at ? item : latest, null);
    if (!newest) {
      setLiveAlerts([]);
      return;
    }
    const id = `firms:${newest.acquired_at}:${newest.latitude}:${newest.longitude}`;
    setLiveAlerts(previous => [{
      id, source: "NASA FIRMS", type: "MEDIUM",
      message: `${heatmapData.length} recent satellite thermal detection(s) for review. Fires are not confirmed.`,
      location: "Configured NASA FIRMS query region",
      score: 0, time: new Date(newest.acquired_at).toLocaleTimeString(),
      status: previous.find(alert => alert.id === id)?.status ?? "ACTIVE",
      zoomTarget: { lat: newest.latitude, lng: newest.longitude },
    }]);
  }, [heatmapData]);

  const acknowledgeAlert = useCallback((id) => {
    setLiveAlerts(prev =>
      prev.map(a => a.id === id ? { ...a, status: "ACKNOWLEDGED" } : a)
    );
  }, []);

  // ── escalate an alert ────────────────────────────────────────────
  const escalateAlert = useCallback((id) => {
    // This UI transition does not send an external notification.
    setLiveAlerts(prev =>
      prev.map(a => a.id === id ? { ...a, status: "ESCALATED" } : a)
    );
  }, []);

  const handleViewOnMap = useCallback((alert) => {
    const target = alert.zoomTarget ?? (alert.lat && alert.lng ? { lat: alert.lat, lng: alert.lng } : null);
    setZoomTarget(target);
    setSelectedLocation(alert);
    setActivePage("fire-risk-map");
  }, []);

  let page;
  switch (activePage) {
    case "fire-risk-map":
      page = <FireRiskMap onNavigate={setActivePage} zoomTarget={zoomTarget} selectedLocation={selectedLocation} onClearLocation={() => setSelectedLocation(null)} />;
      break;
    case "prediction-panel":
      page = <PredictionPanel onNavigate={setActivePage} />;
      break;
    case "alert-system":
      page = <AlertSystem onNavigate={setActivePage} liveAlerts={liveAlerts} onViewOnMap={handleViewOnMap} acknowledgeAlert={acknowledgeAlert} escalateAlert={escalateAlert} satelliteError={satelliteError} />;
      break;
    default:
      page = <DashboardHome onNavigate={setActivePage} liveAlerts={liveAlerts} metrics={metrics} />;
  }

  return (
    <AppErrorBoundary>
      {page}
    </AppErrorBoundary>
  );
}

export default App;
