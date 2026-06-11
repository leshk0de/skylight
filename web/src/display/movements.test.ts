import { describe, it, expect } from "vitest";
import type { Aircraft } from "@shared/aircraft";
import { movementKind, activeMovements, shortType, type Movement } from "./movements.js";

describe("shortType", () => {
  it("strips single-word makers", () => {
    expect(shortType("Boeing 737-9")).toBe("737-9");
    expect(shortType("Airbus A321-271")).toBe("A321-271");
    expect(shortType("Gulfstream G650")).toBe("G650");
  });
  it("strips multi-word makers", () => {
    expect(shortType("McDonnell Douglas MD-88")).toBe("MD-88");
    expect(shortType("De Havilland DHC-8-402")).toBe("DHC-8-402");
  });
  it("leaves a bare type code untouched", () => {
    expect(shortType("E75L")).toBe("E75L");
    expect(shortType("")).toBe("");
  });
});

const base: Aircraft = { hex: "abc" };

describe("movementKind", () => {
  it("departure: origin SFO + climbing", () => {
    expect(movementKind({ ...base, origin: "SFO", baroRate: 1800, altBaro: 4000 }, 50)).toBe("dep");
  });
  it("arrival: destination SFO + descending", () => {
    expect(movementKind({ ...base, destination: "SFO", baroRate: -1200, altBaro: 5000 }, 40)).toBe("arr");
  });
  it("departure by proximity (no route) when climbing near SFO", () => {
    expect(movementKind({ ...base, baroRate: 1500, altBaro: 3000 }, 5)).toBe("dep");
  });
  it("arrival by proximity when descending near SFO", () => {
    expect(movementKind({ ...base, baroRate: -900, altBaro: 4000 }, 6)).toBe("arr");
  });
  it("null at cruise", () => {
    expect(movementKind({ ...base, origin: "SFO", baroRate: 20, altBaro: 35000 }, 30)).toBeNull();
  });
  it("null when climbing far away with unrelated route", () => {
    expect(movementKind({ ...base, origin: "LAX", baroRate: 1500, altBaro: 4000 }, 40)).toBeNull();
  });
  it("about-to-take-off: on ground at SFO, origin SFO, taxiing", () => {
    expect(movementKind({ ...base, origin: "SFO", onGround: true, gs: 12 }, 1)).toBe("dep");
  });
  it("null for a parked plane (on ground, not moving)", () => {
    expect(movementKind({ ...base, origin: "SFO", onGround: true, gs: 0 }, 1)).toBeNull();
  });
  it("a landed arrival taxiing in (dest SFO) is not a new departure", () => {
    expect(movementKind({ ...base, destination: "SFO", onGround: true, gs: 12 }, 1)).toBeNull();
  });
});

describe("activeMovements", () => {
  const mk = (hex: string, kind: "dep" | "arr", t: number): Movement => ({
    hex, kind, id: hex, place: "X", type: "", pending: false, t, liveSeen: t,
  });
  it("keeps within window and sorts most-recent first", () => {
    const now = 1_000_000;
    const win = 60_000; // 60s
    const all = [mk("a", "dep", now - 10_000), mk("b", "arr", now - 70_000), mk("c", "dep", now - 1_000)];
    const out = activeMovements(all, now, win);
    expect(out.map((m) => m.hex)).toEqual(["c", "a"]); // b expired, sorted newest first
  });
});
