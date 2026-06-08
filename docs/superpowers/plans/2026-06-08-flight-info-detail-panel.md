# Flight-info Detail Panel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a DEP/ARR phase tag, origin/destination City + Country, and an estimated total trip time to the focused-aircraft detail panel on the Skylight display.

**Architecture:** The server maps adsbdb's `country_name` onto the aircraft model (city/`municipality` is already mapped as `originName`/`destName`). Two pure client helpers derive the live bits (phase, trip estimate). The existing `drawDetailPanelText` renderer is extended to show the new lines, each gated by a control-panel toggle. All non-focused labels are untouched.

**Tech Stack:** TypeScript, pnpm workspace (`shared` / `server` / `web`), Vite (web), tsx (server), adsbdb API. Tests via **vitest** (added in this plan — the repo currently has none).

---

## File structure

- `shared/src/geo.ts` — add pure `greatCircleMiles()` (used by helper + renderer)
- `shared/src/aircraft.ts` — add `originCountry?` / `destCountry?` fields
- `shared/src/config.ts` — add `showPhaseTag` / `showCityCountry` / `showTripEstimate` toggles
- `server/src/enrich/routes.ts` — extract pure `parseFlightRoute()`, map country
- `server/src/datasource.ts` — thread `originCountry`/`destCountry` through sticky merge
- `web/src/display/flightInfo.ts` — **new**: `flightPhase()` + `tripEstimate()`
- `web/src/display/renderer.ts` — extend `drawDetailPanelText()`
- `web/src/control/Control.tsx` — three new toggles
- `vitest.config.ts` — **new**: root test config with `@shared` alias
- test files alongside the code under test

---

### Task 1: Test infra + `greatCircleMiles`

**Files:**
- Create: `vitest.config.ts`
- Modify: `package.json` (root) — add `test` script + vitest dev dep
- Modify: `shared/src/geo.ts`
- Test: `shared/src/geo.test.ts`

- [ ] **Step 1: Add vitest dev dependency and test script**

Run:
```bash
pnpm add -D -w vitest
```
Then edit root `package.json` `scripts` to add:
```json
"test": "vitest run"
```

- [ ] **Step 2: Create `vitest.config.ts` with the `@shared` alias**

```ts
import { defineConfig } from "vitest/config";
import { resolve } from "node:path";

export default defineConfig({
  resolve: {
    alias: { "@shared": resolve(__dirname, "shared/src") },
  },
  test: {
    include: ["**/*.test.ts"],
    exclude: ["**/node_modules/**", "**/dist/**"],
  },
});
```

- [ ] **Step 3: Write the failing test**

Create `shared/src/geo.test.ts`:
```ts
import { describe, it, expect } from "vitest";
import { greatCircleMiles } from "./geo.js";

describe("greatCircleMiles", () => {
  it("computes SFO -> JFK ~2580 statute miles", () => {
    const mi = greatCircleMiles(37.6189, -122.375, 40.6413, -73.7781);
    expect(mi).toBeGreaterThan(2540);
    expect(mi).toBeLessThan(2620);
  });
  it("is zero for identical points", () => {
    expect(greatCircleMiles(37, -122, 37, -122)).toBeCloseTo(0, 5);
  });
});
```

- [ ] **Step 4: Run test to verify it fails**

Run: `pnpm test -- geo`
Expected: FAIL — `greatCircleMiles is not exported` / not a function.

- [ ] **Step 5: Implement `greatCircleMiles` in `shared/src/geo.ts`**

Add (the `DEG` constant already exists at the top of the file):
```ts
/** Great-circle distance between two lat/lon points, in statute miles. */
export function greatCircleMiles(
  lat1: number,
  lon1: number,
  lat2: number,
  lon2: number,
): number {
  const R = 3958.7613; // earth radius, statute miles
  const dLat = (lat2 - lat1) * DEG;
  const dLon = (lon2 - lon1) * DEG;
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(lat1 * DEG) * Math.cos(lat2 * DEG) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
}
```

- [ ] **Step 6: Run test to verify it passes**

Run: `pnpm test -- geo`
Expected: PASS (2 tests).

- [ ] **Step 7: Commit**

```bash
git add package.json pnpm-lock.yaml vitest.config.ts shared/src/geo.ts shared/src/geo.test.ts
git commit -m "test: add vitest + greatCircleMiles in shared/geo"
```

---

### Task 2: `flightPhase` helper

**Files:**
- Create: `web/src/display/flightInfo.ts`
- Test: `web/src/display/flightInfo.test.ts`

- [ ] **Step 1: Write the failing test**

Create `web/src/display/flightInfo.test.ts`:
```ts
import { describe, it, expect } from "vitest";
import type { Aircraft } from "@shared/aircraft";
import { flightPhase } from "./flightInfo.js";

const base: Aircraft = { hex: "abc123" };

describe("flightPhase", () => {
  it("returns DEP when climbing at low altitude", () => {
    expect(flightPhase({ ...base, baroRate: 1800, altBaro: 4000 })).toBe("DEP");
  });
  it("returns ARR when descending at low altitude", () => {
    expect(flightPhase({ ...base, baroRate: -1200, altBaro: 6000 })).toBe("ARR");
  });
  it("returns null at cruise (level)", () => {
    expect(flightPhase({ ...base, baroRate: 50, altBaro: 36000 })).toBeNull();
  });
  it("returns null when high even if climbing", () => {
    expect(flightPhase({ ...base, baroRate: 1500, altBaro: 33000 })).toBeNull();
  });
  it("returns null on the ground", () => {
    expect(flightPhase({ ...base, onGround: true, baroRate: 0, altBaro: null })).toBeNull();
  });
  it("returns null when vertical rate is missing", () => {
    expect(flightPhase({ ...base, altBaro: 5000 })).toBeNull();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pnpm test -- flightInfo`
Expected: FAIL — cannot find module `./flightInfo.js`.

- [ ] **Step 3: Implement `flightInfo.ts` with `flightPhase`**

```ts
// Pure helpers for the focused-aircraft detail panel. No DOM/canvas.
import type { Aircraft } from "@shared/aircraft";

/** ft/min beyond which we treat the plane as climbing/descending. */
const PHASE_RATE_FPM = 300;
/** Above this altitude we consider it cruising, not departing/arriving. */
const PHASE_CEILING_FT = 18000;

/** "DEP" if climbing low, "ARR" if descending low, else null. */
export function flightPhase(ac: Aircraft): "DEP" | "ARR" | null {
  if (ac.onGround) return null;
  const rate = ac.baroRate;
  const alt = ac.altBaro ?? ac.altGeom;
  if (rate == null || alt == null || alt > PHASE_CEILING_FT) return null;
  if (rate > PHASE_RATE_FPM) return "DEP";
  if (rate < -PHASE_RATE_FPM) return "ARR";
  return null;
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pnpm test -- flightInfo`
Expected: PASS (6 tests).

- [ ] **Step 5: Commit**

```bash
git add web/src/display/flightInfo.ts web/src/display/flightInfo.test.ts
git commit -m "feat: add flightPhase helper (DEP/ARR from climb/descent)"
```

---

### Task 3: `tripEstimate` helper

**Files:**
- Modify: `web/src/display/flightInfo.ts`
- Test: `web/src/display/flightInfo.test.ts`

- [ ] **Step 1: Add the failing test**

Append to `web/src/display/flightInfo.test.ts`:
```ts
import { tripEstimate } from "./flightInfo.js";

describe("tripEstimate", () => {
  const route: Aircraft = {
    hex: "d1",
    originLat: 37.6189,
    originLon: -122.375,
    destLat: 40.6413,
    destLon: -73.7781,
  };
  it("estimates total miles and a ~Xh Ym label for SFO->JFK", () => {
    const est = tripEstimate(route)!;
    expect(est.totalMi).toBeGreaterThan(2540);
    expect(est.totalMi).toBeLessThan(2620);
    expect(est.label).toMatch(/^~\d+h \d+m$/);
  });
  it("uses ~Xm form for trips under an hour", () => {
    const est = tripEstimate({
      hex: "d2",
      originLat: 37.6189,
      originLon: -122.375,
      destLat: 38.0,
      destLon: -122.0,
    })!;
    expect(est.label).toMatch(/^~\d+m$/);
  });
  it("returns null when an endpoint coordinate is missing", () => {
    expect(tripEstimate({ hex: "d3", originLat: 37, originLon: -122 })).toBeNull();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pnpm test -- flightInfo`
Expected: FAIL — `tripEstimate is not exported`.

- [ ] **Step 3: Implement `tripEstimate`**

Append to `web/src/display/flightInfo.ts`:
```ts
import { greatCircleMiles } from "@shared/geo";

/** Assumed cruise speed for the rough total-trip estimate (~470 kt). */
const CRUISE_MPH = 540;

/** Estimated total trip distance + a coarse `~Xh Ym` time label, or null. */
export function tripEstimate(ac: Aircraft): { totalMi: number; label: string } | null {
  if (
    ac.originLat == null ||
    ac.originLon == null ||
    ac.destLat == null ||
    ac.destLon == null
  ) {
    return null;
  }
  const totalMi = Math.round(
    greatCircleMiles(ac.originLat, ac.originLon, ac.destLat, ac.destLon),
  );
  const hours = totalMi / CRUISE_MPH;
  const h = Math.floor(hours);
  const m = Math.round((hours - h) * 60);
  const label = h > 0 ? `~${h}h ${m}m` : `~${m}m`;
  return { totalMi, label };
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pnpm test -- flightInfo`
Expected: PASS (9 tests total in the file).

- [ ] **Step 5: Commit**

```bash
git add web/src/display/flightInfo.ts web/src/display/flightInfo.test.ts
git commit -m "feat: add tripEstimate helper (great-circle / cruise speed)"
```

---

### Task 4: Server — map origin/destination country

**Files:**
- Modify: `server/src/enrich/routes.ts`
- Test: `server/src/enrich/routes.test.ts`

- [ ] **Step 1: Write the failing test**

Create `server/src/enrich/routes.test.ts`:
```ts
import { describe, it, expect } from "vitest";
import { parseFlightRoute } from "./routes.js";

const sample = {
  response: {
    flightroute: {
      airline: { name: "United Airlines" },
      origin: {
        iata_code: "SFO",
        icao_code: "KSFO",
        municipality: "San Francisco",
        country_name: "United States",
        latitude: 37.6189,
        longitude: -122.375,
      },
      destination: {
        iata_code: "JFK",
        icao_code: "KJFK",
        municipality: "New York",
        country_name: "United States",
        latitude: 40.6413,
        longitude: -73.7781,
      },
    },
  },
};

describe("parseFlightRoute", () => {
  it("maps city (municipality) and country for both ends", () => {
    const r = parseFlightRoute(sample)!;
    expect(r.origin).toBe("SFO");
    expect(r.originName).toBe("San Francisco");
    expect(r.originCountry).toBe("United States");
    expect(r.destName).toBe("New York");
    expect(r.destCountry).toBe("United States");
  });
  it("returns null when there is no flightroute", () => {
    expect(parseFlightRoute({ response: {} })).toBeNull();
  });
  it("leaves country undefined when the field is absent", () => {
    const r = parseFlightRoute({
      response: { flightroute: { origin: { iata_code: "X" }, destination: { iata_code: "Y" } } },
    })!;
    expect(r.originCountry).toBeUndefined();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pnpm test -- routes`
Expected: FAIL — `parseFlightRoute is not exported`.

- [ ] **Step 3: Add country fields to `RouteInfo`**

In `server/src/enrich/routes.ts`, extend the `RouteInfo` interface:
```ts
interface RouteInfo {
  airline?: string;
  origin?: string;
  destination?: string;
  originName?: string;
  destName?: string;
  originCountry?: string;
  destCountry?: string;
  originLat?: number;
  originLon?: number;
  destLat?: number;
  destLon?: number;
}
```

- [ ] **Step 4: Extract and export `parseFlightRoute`**

In `server/src/enrich/routes.ts`, add this exported function (above the class):
```ts
/** Map an adsbdb /callsign response into RouteInfo, or null if no route. */
export function parseFlightRoute(json: any): RouteInfo | null {
  const fr = json?.response?.flightroute;
  if (!fr) return null;
  return {
    airline: fr.airline?.name,
    origin: fr.origin?.iata_code ?? fr.origin?.icao_code,
    destination: fr.destination?.iata_code ?? fr.destination?.icao_code,
    originName: fr.origin?.municipality,
    destName: fr.destination?.municipality,
    originCountry: fr.origin?.country_name,
    destCountry: fr.destination?.country_name,
    originLat: fr.origin?.latitude,
    originLon: fr.origin?.longitude,
    destLat: fr.destination?.latitude,
    destLon: fr.destination?.longitude,
  };
}
```
Then replace the inline mapping inside `fetchRoute` so it uses the helper:
```ts
        let data: RouteInfo | null = null;
        if (res.ok) {
          const json: any = await res.json();
          data = parseFlightRoute(json);
        }
```

- [ ] **Step 5: Run test to verify it passes**

Run: `pnpm test -- routes`
Expected: PASS (3 tests).

- [ ] **Step 6: Commit**

```bash
git add server/src/enrich/routes.ts server/src/enrich/routes.test.ts
git commit -m "feat: map origin/destination country from adsbdb"
```

---

### Task 5: Thread country through the model + sticky merge

**Files:**
- Modify: `shared/src/aircraft.ts`
- Modify: `server/src/datasource.ts`

- [ ] **Step 1: Add fields to the `Aircraft` model**

In `shared/src/aircraft.ts`, in the enrichment section (after `destName?: string;`):
```ts
  originCountry?: string;
  destCountry?: string;
```

- [ ] **Step 2: Add fields to `StickyEnrichment`**

In `server/src/datasource.ts`, in the `StickyEnrichment` interface (after `destName?: string;`):
```ts
  originCountry?: string;
  destCountry?: string;
```

- [ ] **Step 3: Merge the new fields in `enrich()` — three spots**

In `server/src/datasource.ts` `enrich()`:

In the `if (e.route)` block, after the `ac.destName = ...` line:
```ts
      ac.originCountry = e.route.originCountry ?? ac.originCountry;
      ac.destCountry = e.route.destCountry ?? ac.destCountry;
```

In the sticky-merge block, after the `ac.destName = ac.destName ?? prev?.destName;` line:
```ts
    ac.originCountry = ac.originCountry ?? prev?.originCountry;
    ac.destCountry = ac.destCountry ?? prev?.destCountry;
```

In the `this.sticky.set(ac.hex, { ... })` object, after `destName: ac.destName,`:
```ts
      originCountry: ac.originCountry,
      destCountry: ac.destCountry,
```

- [ ] **Step 4: Typecheck**

Run: `pnpm typecheck`
Expected: PASS (no type errors).

- [ ] **Step 5: Commit**

```bash
git add shared/src/aircraft.ts server/src/datasource.ts
git commit -m "feat: thread origin/destination country through poller"
```

---

### Task 6: Config toggles + control panel

**Files:**
- Modify: `shared/src/config.ts`
- Modify: `web/src/control/Control.tsx`

- [ ] **Step 1: Add the toggles to the `Config` interface**

In `shared/src/config.ts`, after `showRouteDetail: boolean;`:
```ts
  /** DEP/ARR tag on the focused-plane detail panel. */
  showPhaseTag: boolean;
  /** Origin/destination City, Country on the detail panel. */
  showCityCountry: boolean;
  /** Estimated total trip time + miles on the detail panel. */
  showTripEstimate: boolean;
```

- [ ] **Step 2: Add defaults**

In `shared/src/config.ts`, in the default config object, after `showRouteDetail: true,`:
```ts
  showPhaseTag: true,
  showCityCountry: true,
  showTripEstimate: true,
```

- [ ] **Step 3: Add three toggles in the control panel**

In `web/src/control/Control.tsx`, inside the `<Section title="Window to elsewhere">` block, immediately after the `showRouteDetail` row:
```tsx
          <Row label="Local time & distance">
            <Toggle value={cfg.showRouteDetail} onChange={(v) => set({ showRouteDetail: v })} />
          </Row>
```
add these three rows (the `Row` component signature is `{ label: string; hint?: string; children }`):
```tsx
          <Row label="Phase tag" hint="DEP / ARR">
            <Toggle value={cfg.showPhaseTag} onChange={(v) => set({ showPhaseTag: v })} />
          </Row>
          <Row label="City & country">
            <Toggle value={cfg.showCityCountry} onChange={(v) => set({ showCityCountry: v })} />
          </Row>
          <Row label="Trip estimate" hint="est. total time & miles">
            <Toggle value={cfg.showTripEstimate} onChange={(v) => set({ showTripEstimate: v })} />
          </Row>
```

- [ ] **Step 4: Typecheck**

Run: `pnpm typecheck`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add shared/src/config.ts web/src/control/Control.tsx
git commit -m "feat: control-panel toggles for phase/city-country/trip estimate"
```

---

### Task 7: Render the new lines in the detail panel

**Files:**
- Modify: `web/src/display/renderer.ts`

- [ ] **Step 1: Import the helpers**

At the top of `web/src/display/renderer.ts`, add to the imports:
```ts
import { flightPhase, tripEstimate } from "./flightInfo.js";
```

- [ ] **Step 2: Extend `drawDetailPanelText`**

In `web/src/display/renderer.ts`, the method currently ends after drawing the `bits` line at `y + 26`. Replace the tail of the method (from the `ctx.fillText(bits.join(...), x, y + 26);` line through the closing `ctx.restore();`) with:
```ts
    ctx.fillText(bits.join("    ·    "), x, y + 26);

    // Extra detail lines (focused plane only), each gated by its toggle.
    const plausible = !!(ac.origin && ac.destination && routePlausible(ac, cfg));
    if (plausible) {
      const lines: string[] = [];

      const phase = cfg.showPhaseTag ? flightPhase(ac) : null;
      const route = `${ac.origin} → ${ac.destination}`;
      lines.push(phase ? `${phase} · ${route}` : route);

      if (cfg.showCityCountry) {
        const fromTxt = locLabel(ac.originName, ac.originCountry, ac.origin);
        const toTxt = locLabel(ac.destName, ac.destCountry, ac.destination);
        if (fromTxt || toTxt) lines.push(`from ${fromTxt}   →   to ${toTxt}`);
      }

      if (cfg.showTripEstimate) {
        const est = tripEstimate(ac);
        if (est) lines.push(`trip ${est.label} · ${est.totalMi.toLocaleString("en-US")} mi total`);
      }

      let yy = y + 26;
      for (const line of lines) {
        yy += 22;
        ctx.fillText(line, x, yy);
      }
    }

    try {
      ctx.letterSpacing = "0px";
    } catch {
      /* noop */
    }
    ctx.restore();
  }
```
Note: the previous final `bits` line already showed `origin → dest`; that is now superseded by the dedicated route line, so remove `origin → dest` from the `bits` array to avoid duplication — change the `bits` array's last entry from:
```ts
      ac.origin && ac.destination && routePlausible(ac, cfg) ? `${ac.origin} → ${ac.destination}` : null,
```
to simply drop that entry (delete the line).

- [ ] **Step 3: Add the `locLabel` helper**

At the bottom of `web/src/display/renderer.ts` (near the other module-scope helpers like `clamp01`), add:
```ts
/** "City, Country" with graceful fallback to city, then airport code. */
function locLabel(city?: string, country?: string, code?: string): string {
  if (city && country) return `${city}, ${country}`;
  if (city) return city;
  return code ?? "";
}
```

- [ ] **Step 4: Typecheck + build**

Run: `pnpm typecheck && pnpm build`
Expected: PASS, web build succeeds.

- [ ] **Step 5: Run the full test suite**

Run: `pnpm test`
Expected: PASS (all geo/flightInfo/routes tests green).

- [ ] **Step 6: Commit**

```bash
git add web/src/display/renderer.ts
git commit -m "feat: show phase, city/country, trip estimate on detail panel"
```

---

### Task 8: Deploy to the Pi and verify live

**Files:** none (deploy + manual verification)

- [ ] **Step 1: Deploy to the Pi (clears route cache so country populates immediately)**

Run:
```bash
PI_HOST=flycatcher PI_USER=alex PI_APPDIR=/home/alex/skylight \
  SSH_KEY=~/.ssh/id_ed25519 ./scripts/deploy-to-pi.sh
ssh alex@flycatcher 'rm -f /home/alex/skylight/server/data/route-cache.json; sudo systemctl restart skylight-server'
```
Expected: rsync + build succeed, server restarts.

- [ ] **Step 2: Confirm the server emits country fields**

Run:
```bash
ssh alex@flycatcher 'curl -fsS http://localhost:3000/api/aircraft | grep -o "destCountry" | head -1'
```
Expected: prints `destCountry` (present on at least one routed aircraft after a minute).

- [ ] **Step 3: Verify on the projector**

Visually confirm the focused (nearest) plane's bottom-left panel now shows the
`DEP|ARR · ORIGIN → DEST`, `from City, Country → to City, Country`, and
`trip ~Xh Ym · NNNN mi total` lines. Toggle each from
`http://flycatcher:3000/control` and confirm the corresponding line hides/shows.

- [ ] **Step 4: Commit nothing (verification only); note results**

If issues appear, capture them and iterate; otherwise the feature is complete.

---

## Notes for the implementer

- **`@shared/*` alias:** runtime imports of `@shared/geo` resolve via `vitest.config.ts` (tests), Vite (web build), and the web `tsconfig.json` path. Type-only imports (`import type { Aircraft }`) are erased and need no resolution.
- **adsbdb city is already mapped** as `originName`/`destName` (the `municipality` field); this plan only adds `country`. Do not rename the existing fields.
- **Detail panel font/size** is inherited from the existing `drawDetailPanelText` setup; new lines reuse the same `ctx` state, so no font changes are needed. Line spacing of 22px matches the 15px font with headroom.
