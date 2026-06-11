// Pure home-airport arrival/departure classification from a live aircraft snapshot.
// No DOM/canvas. The renderer keeps the timestamped/dedup state.
import type { Aircraft } from "@shared/aircraft";
import { flightPhase } from "./flightInfo.js";

/** Airport codes (IATA/ICAO) that count as "home" (SFO). */
const HOME_CODES = new Set(["SFO", "KSFO"]);
/** Within this range of the airport, treat a climb/descent as a local movement. */
const NEAR_MI = 8;
/** Groundspeed (kt) above which a grounded aircraft counts as actively taxiing. */
const TAXI_KT = 5;

export type MovementKind = "dep" | "arr";

// Manufacturer words to drop from a model label so the board shows just the
// type ("737-9", "A321-271", "G650") — multi-word makers must come first.
const MAKER_PREFIX =
  /^(mcdonnell douglas|de ?havilland|gulfstream aerospace|hawker beechcraft|boeing|airbus|embraer|bombardier|gulfstream|cessna|dassault|cirrus|pilatus|beechcraft|raytheon|canadair|saab|fokker|honda|hondajet|tupolev|sukhoi|antonov|piper|learjet|hawker)\s+/i;

/** Strip the manufacturer prefix from a model label: "Boeing 737-9" -> "737-9". */
export function shortType(t: string): string {
  return t.replace(MAKER_PREFIX, "").trim();
}

/** A recorded SFO movement, kept on the board until it ages past the window. */
export interface Movement {
  hex: string;
  kind: MovementKind;
  id: string; // callsign or hex
  place: string; // destination (dep) or origin (arr), city if known
  type: string; // aircraft model, e.g. "Boeing 737-800" (or type code, or "")
  pending: boolean; // dep still on the ground (taxiing out, about to take off)
  t: number; // render-clock ms when first detected
  liveSeen: number; // render-clock ms last still tracked live
}

/** Is this live aircraft departing from / arriving at the home airport right now? */
export function movementKind(ac: Aircraft, distMi: number): MovementKind | null {
  const fromHome = ac.origin != null && HOME_CODES.has(ac.origin.toUpperCase());
  const toHome = ac.destination != null && HOME_CODES.has(ac.destination.toUpperCase());
  // About to take off: taxiing out from SFO on the ground (before it's airborne).
  if (ac.onGround) {
    return fromHome && (ac.gs ?? 0) >= TAXI_KT && distMi <= NEAR_MI ? "dep" : null;
  }
  const phase = flightPhase(ac);
  if (!phase) return null;
  if (phase === "DEP" && (fromHome || distMi <= NEAR_MI)) return "dep";
  if (phase === "ARR" && (toHome || distMi <= NEAR_MI)) return "arr";
  return null;
}

/** Active movements within the window, most-recent first. */
export function activeMovements(
  movements: Iterable<Movement>,
  now: number,
  windowMs: number,
): Movement[] {
  const out: Movement[] = [];
  for (const m of movements) {
    if (now - m.t <= windowMs) out.push(m);
  }
  out.sort((a, b) => b.t - a.t);
  return out;
}
