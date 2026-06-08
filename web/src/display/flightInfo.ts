// Pure helpers for the focused-aircraft detail panel. No DOM/canvas.
import type { Aircraft } from "@shared/aircraft";
import { greatCircleMiles } from "@shared/geo.js";

/** ft/min beyond which we treat the plane as climbing/descending. */
const PHASE_RATE_FPM = 300;
/** Above this altitude we consider it cruising, not departing/arriving. */
const PHASE_CEILING_FT = 18000;

/** Assumed cruise speed for the rough total-trip estimate (~470 kt). */
const CRUISE_MPH = 540;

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
