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
