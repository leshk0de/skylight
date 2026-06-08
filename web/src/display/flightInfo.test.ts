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
