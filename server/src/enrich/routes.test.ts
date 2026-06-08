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
