"use client";
/**
 * Real basemap for the deployment region: satellite imagery (Esri World Imagery) with roads and place labels
 * on top, or OpenStreetMap streets. No API key. The region outline comes from /v1/region.
 */
import { useEffect, useRef, useState } from "react";
import maplibregl, { type GeoJSONSource, type Map as MLMap, type StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import type { Region } from "@/lib/api";

export interface MapPoint {
  id: string;
  lon: number;
  lat: number;
  color: string;
  /** Larger ring for things that need attention. */
  emphasis?: boolean;
  title: string;
  subtitle?: string;
}

export interface RegionMapProps {
  region: Region;
  points?: MapPoint[];
  /** Translucent circles (e.g. blind spots), radius in metres. */
  zones?: { id: string; lon: number; lat: number; color: string; radius_m: number }[];
  onMapClick?: (p: { lon: number; lat: number }) => void;
  onPointClick?: (id: string) => void;
  /** Shows a draggable pin at this place. */
  pin?: { lon: number; lat: number } | null;
  height?: string;
  crosshair?: boolean;
}

const ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services";

function style(base: "satellite" | "streets"): StyleSpecification {
  const raster = (tiles: string[], attribution: string, maxzoom = 19) =>
    ({ type: "raster", tiles, tileSize: 256, attribution, maxzoom }) as const;
  return {
    version: 8,
    sources: {
      sat: raster([`${ESRI}/World_Imagery/MapServer/tile/{z}/{y}/{x}`],
        "Imagery © Esri, Maxar, Earthstar Geographics"),
      roads: raster([`${ESRI}/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}`], "Roads © Esri"),
      labels: raster([`${ESRI}/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}`], "Labels © Esri"),
      osm: raster(["https://tile.openstreetmap.org/{z}/{x}/{y}.png"], "© OpenStreetMap contributors"),
    },
    layers:
      base === "satellite"
        ? [
            { id: "sat", type: "raster", source: "sat" },
            { id: "roads", type: "raster", source: "roads", paint: { "raster-opacity": 0.9 } },
            { id: "labels", type: "raster", source: "labels" },
          ]
        : [{ id: "osm", type: "raster", source: "osm" }],
  };
}

function circlePolygon(lon: number, lat: number, r: number): number[][] {
  const out: number[][] = [];
  const dLat = r / 111320;
  const dLon = r / (111320 * Math.cos((lat * Math.PI) / 180));
  for (let i = 0; i <= 40; i++) {
    const a = (i / 40) * 2 * Math.PI;
    out.push([lon + dLon * Math.cos(a), lat + dLat * Math.sin(a)]);
  }
  return out;
}

export function RegionMap({
  region, points = [], zones = [], onMapClick, onPointClick, pin, height = "560px", crosshair,
}: RegionMapProps) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<MLMap | null>(null);
  const pinMarker = useRef<maplibregl.Marker | null>(null);
  const [base, setBase] = useState<"satellite" | "streets">("satellite");
  const [ready, setReady] = useState(0);
  const handlers = useRef({ onMapClick, onPointClick });
  handlers.current = { onMapClick, onPointClick };

  // create once per basemap
  useEffect(() => {
    if (!el.current) return;
    const m = new maplibregl.Map({
      container: el.current, style: style(base), maxZoom: 19, attributionControl: { compact: true },
      bounds: region.bbox, fitBoundsOptions: { padding: 24 },
    });
    m.addControl(new maplibregl.NavigationControl({ visualizePitch: false }), "top-right");
    m.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
    m.on("load", () => {
      m.addSource("boundary", { type: "geojson", data: { type: "Feature", properties: {}, geometry: region.boundary } });
      m.addLayer({ id: "boundary-halo", type: "line", source: "boundary", paint: { "line-color": "#ffffff", "line-width": 4 } });
      m.addLayer({
        id: "boundary", type: "line", source: "boundary",
        paint: { "line-color": "#d6332a", "line-width": 2.5, "line-dasharray": [2, 1.5] },
      });
      m.addSource("zones", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      m.addLayer({ id: "zones", type: "fill", source: "zones", paint: { "fill-color": ["get", "color"], "fill-opacity": 0.28 } });
      m.addLayer({ id: "zones-line", type: "line", source: "zones", paint: { "line-color": ["get", "color"], "line-width": 1.5 } });
      m.addSource("pts", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      m.addLayer({
        id: "pts-ring", type: "circle", source: "pts", filter: ["==", ["get", "emphasis"], true],
        paint: { "circle-radius": 14, "circle-color": ["get", "color"], "circle-opacity": 0.25 },
      });
      m.addLayer({
        id: "pts", type: "circle", source: "pts",
        paint: {
          "circle-radius": 7.5, "circle-color": ["get", "color"],
          "circle-stroke-color": "#ffffff", "circle-stroke-width": 2,
        },
      });
      m.on("click", "pts", (e) => {
        const id = e.features?.[0]?.properties?.id as string | undefined;
        if (id && handlers.current.onPointClick) {
          e.preventDefault();
          handlers.current.onPointClick(id);
        }
      });
      const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 12 });
      m.on("mouseenter", "pts", (e) => {
        m.getCanvas().style.cursor = "pointer";
        const f = e.features?.[0];
        if (!f || f.geometry.type !== "Point") return;
        const p = f.properties as { title: string; subtitle?: string };
        const div = document.createElement("div");
        const b = document.createElement("strong");
        b.textContent = p.title;
        div.appendChild(b);
        if (p.subtitle) {
          const s = document.createElement("div");
          s.textContent = p.subtitle;
          s.style.fontSize = "12px";
          div.appendChild(s);
        }
        popup.setLngLat(f.geometry.coordinates as [number, number]).setDOMContent(div).addTo(m);
      });
      m.on("mouseleave", "pts", () => {
        m.getCanvas().style.cursor = "";
        popup.remove();
      });
      m.on("click", (e) => {
        if (e.defaultPrevented) return;
        handlers.current.onMapClick?.({ lon: e.lngLat.lng, lat: e.lngLat.lat });
      });
      el.current?.setAttribute("data-map-ready", "1");
      setReady((n) => n + 1);
    });
    map.current = m;
    return () => {
      m.remove();
      map.current = null;
      pinMarker.current = null;
    };
    // region identity is stable for a deployment
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [base, region.id]);

  useEffect(() => {
    const src = map.current?.getSource("pts") as GeoJSONSource | undefined;
    src?.setData({
      type: "FeatureCollection",
      features: points.map((p) => ({
        type: "Feature",
        properties: { id: p.id, color: p.color, title: p.title, subtitle: p.subtitle ?? "", emphasis: !!p.emphasis },
        geometry: { type: "Point", coordinates: [p.lon, p.lat] },
      })),
    });
  }, [points, ready]);

  useEffect(() => {
    const src = map.current?.getSource("zones") as GeoJSONSource | undefined;
    src?.setData({
      type: "FeatureCollection",
      features: zones.map((z) => ({
        type: "Feature",
        properties: { id: z.id, color: z.color },
        geometry: { type: "Polygon", coordinates: [circlePolygon(z.lon, z.lat, z.radius_m)] },
      })),
    });
  }, [zones, ready]);

  useEffect(() => {
    const m = map.current;
    if (!m) return;
    if (!pin) {
      pinMarker.current?.remove();
      pinMarker.current = null;
      return;
    }
    if (!pinMarker.current) {
      pinMarker.current = new maplibregl.Marker({ color: "#1d4ed8", draggable: true }).setLngLat([pin.lon, pin.lat]).addTo(m);
      pinMarker.current.on("dragend", () => {
        const ll = pinMarker.current!.getLngLat();
        handlers.current.onMapClick?.({ lon: ll.lng, lat: ll.lat });
      });
    } else {
      pinMarker.current.setLngLat([pin.lon, pin.lat]);
    }
  }, [pin, ready]);

  useEffect(() => {
    const c = map.current?.getCanvas();
    if (c) c.style.cursor = crosshair ? "crosshair" : "";
  }, [crosshair, ready]);

  return (
    <div className="relative overflow-hidden rounded-[var(--radius-panel)] border border-[var(--rule)]" style={{ height }}>
      {/* explicit size: maplibre-gl.css sets .maplibregl-map { position: relative }, which would collapse inset-0 */}
      <div ref={el} style={{ width: "100%", height: "100%" }} />
      <div className="absolute left-2 top-2 z-10 flex overflow-hidden rounded-md border border-black/10 bg-white text-xs font-semibold shadow">
        {(["satellite", "streets"] as const).map((b) => (
          <button
            key={b}
            type="button"
            onClick={() => setBase(b)}
            className={`px-3 py-1.5 capitalize ${base === b ? "bg-slate-900 text-white" : "text-slate-700 hover:bg-slate-100"}`}
          >
            {b}
          </button>
        ))}
      </div>
    </div>
  );
}

export const COLORS = {
  ok: "#16a34a",
  open: "#dc2626",
  working: "#f59e0b",
  verifying: "#7c3aed",
  closed: "#64748b",
  asset: "#2563eb",
} as const;

export function stateColor(state?: string | null): string {
  switch (state) {
    case "REPORTED":
    case "TRIAGED":
    case "REOPENED":
      return COLORS.open;
    case "ASSIGNED":
    case "IN_REPAIR":
      return COLORS.working;
    case "CLAIMED_FIXED":
    case "VERIFYING":
      return COLORS.verifying;
    default:
      return COLORS.ok;
  }
}
