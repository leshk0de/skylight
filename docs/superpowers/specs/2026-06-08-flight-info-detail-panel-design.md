# Flight-info detail panel — design

**Date:** 2026-06-08
**Status:** Approved (pending spec review)

## Summary

Enrich the **focused/nearest aircraft** detail panel (bottom-left hero panel,
`drawDetailPanel`) with richer flight information:

- A **DEP / ARR phase tag** derived from the plane's climb/descent state.
- **Origin and destination as City, Country** (not just airport name/code).
- An **estimated total trip time** (great-circle distance ÷ cruise speed) plus
  total route miles.

All other (non-focused) aircraft keep their existing compact labels unchanged.
Everything is gated so it only appears for plausible routes and degrades
gracefully when data is missing.

## Goals / non-goals

**Goals**
- Show, for the focused plane: `DEP|ARR · ORIGIN → DEST`, `from <City, Country> → to <City, Country>`, and `trip ~Xh Ym · NNNN mi total`.
- Make each new element individually toggleable from the control panel.

**Non-goals**
- No scheduled/real departure or arrival *times* (not available from the free
  adsbdb API). "Trip time" is an estimate, not a schedule.
- No "time since takeoff" / live elapsed (no departure timestamp available).
- No changes to compact labels on non-focused aircraft.
- No new data provider; we reuse the existing adsbdb enrichment.

## Data source note

Routes come from **adsbdb** (`server/src/enrich/routes.ts`). Its airport objects
include `municipality` (city) and `country_name`, which we are not currently
mapping. No schedule/time fields exist — hence trip time is computed, not fetched.

## Design

### 1. Server — add city/country to route data

- **`server/src/enrich/routes.ts`**
  - Extend `RouteInfo` with: `originCity?`, `originCountry?`, `destCity?`,
    `destCountry?`.
  - In the route fetch/parse, read `municipality` → city and `country_name` →
    country for both origin and destination airport objects, alongside the
    existing name/lat/lon mapping.
  - The on-disk route cache (`route-cache.json`) is additive: existing entries
    lacking the new fields simply refetch as their 12 h TTL expires. On deploy
    we delete `route-cache.json` once so city/country populate immediately.
- **`shared/src/aircraft.ts`**
  - Add optional fields to `Aircraft`: `originCity?`, `originCountry?`,
    `destCity?`, `destCountry?`.
- **Server enrich path** (wherever `enrichSync` results are merged onto the
  broadcast `Aircraft`): copy the four new fields through.

### 2. Client — two pure helper functions

Location: `web/src/display/` (pure, unit-testable; no canvas/DOM).

- **`flightPhase(ac: Aircraft): "DEP" | "ARR" | null`**
  - `DEP` when climbing (`baroRate > +300` ft/min) and below ~18,000 ft.
  - `ARR` when descending (`baroRate < -300` ft/min) and below ~18,000 ft.
  - `null` at cruise, on ground, or when `baroRate`/altitude are missing.
  - Thresholds are constants at the top of the module for easy tuning.

- **`tripEstimate(ac: Aircraft): { totalMi: number; label: string } | null`**
  - Requires `originLat/originLon` and `destLat/destLon`; returns `null` otherwise.
  - `totalMi` = great-circle distance origin→dest (reuse existing
    `greatCircleMiles`).
  - Estimated hours = `totalMi / CRUISE_MPH` where `CRUISE_MPH ≈ 540` (≈ 470 kt).
  - `label` formatted as `~5h 30m` (or `~45m` under an hour).

### 3. Render — extend `drawDetailPanelText`

Append up to three lines beneath the existing callsign + stats line, each gated
by its config toggle and by `routePlausible(ac, cfg)`:

1. `${phase ? phase + " · " : ""}${origin} → ${destination}` (phase tag prefix)
2. `from ${originCity, originCountry}  →  to ${destCity, destCountry}`
   - Fallback per endpoint: city+country → airport name → code, whichever exists.
3. `trip ${label} · ${totalMi} mi total`

Reuse the panel's existing fonts, color, shadow, and `withLabelRotation`
treatment. Example:

```
DAL690
United · Boeing 737-9 · 2,400 ft · 197 kt
ARR · SFO → JFK
from San Francisco, United States  →  to New York, United States
trip ~5h 30m · 2,580 mi total
```

### 4. Config / control panel toggles

Follow the existing `showFields` / `showRouteDetail` pattern in
`shared/src/config.ts` and the control UI (`web/src/control/`):

- `showPhaseTag` (DEP/ARR) — default on
- `showCityCountry` — default on
- `showTripEstimate` — default on

Each toggle independently shows/hides its line. Persisted via the existing
config store (so it survives reboots, like other settings).

## Edge cases / error handling

- **No plausible route** → none of the new lines render (existing
  `routePlausible` gate).
- **Missing city/country** → fall back to airport name, then ICAO/IATA code.
- **Missing `baroRate` or altitude** → phase tag omitted (no DEP/ARR).
- **Missing endpoint coordinates** → trip estimate omitted.
- **On ground** → phase tag omitted (ambiguous); route line still shows.

## Testing

- **Unit (`web`):** `flightPhase` across climb / descent / cruise / on-ground /
  missing-data; `tripEstimate` for distance + `~Xh Ym` formatting and the
  null cases.
- **Server:** a test feeding a representative adsbdb route response and asserting
  `originCity/originCountry/destCity/destCountry` map correctly, including an
  airport object missing `municipality`.
- **Manual:** deploy to the Pi, confirm the focused-plane panel shows the new
  lines and that each control-panel toggle hides/shows its line.

## Files touched

- `shared/src/aircraft.ts` — new optional fields
- `shared/src/config.ts` — new toggles
- `server/src/enrich/routes.ts` — map city/country
- server enrich/merge path — pass new fields through
- `web/src/display/renderer.ts` — extend `drawDetailPanelText`
- `web/src/display/` — new `flightInfo.ts` (helpers) + test
- `web/src/control/` — three new toggles
