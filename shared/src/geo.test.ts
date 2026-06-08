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
