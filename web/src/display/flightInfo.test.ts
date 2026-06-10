import { describe, it, expect } from "vitest";
import type { Aircraft } from "@shared/aircraft";
import { flightPhase, tripEstimate } from "./flightInfo.js";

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
