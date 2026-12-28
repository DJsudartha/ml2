/// <reference types="node" />
import { describe, expect, it, vi } from "vitest";
import { heroes } from "./heroes";
import { compareCatalogs, extractSimulatorHeroes, readCommittedSimulatorHeroes } from "../../../test/heroCatalogParity";

describe("catalog parity guard", () => {
  it("compares exact names regardless of order", () => {
    expect(compareCatalogs(["Syn B", "Syn A"], ["Syn A", "Syn B"])).toEqual({
      frontendDuplicates: [], backendDuplicates: [], missingFromFrontend: [], extraInFrontend: [],
    });
  });

  it("reports duplicate identities independently before set comparison", () => {
    expect(compareCatalogs(["Syn A", "Syn A"], ["Syn A", "Syn B", "Syn B"])).toEqual({
      frontendDuplicates: ["Syn A"], backendDuplicates: ["Syn B"],
      missingFromFrontend: ["Syn B"], extraInFrontend: [],
    });
  });

  const spellingVariants = ["Syn alpha", "Syn Alpha ", " Syn Alpha", "Syn-Alpha", "Syn Alhpa"];

  it.each(spellingVariants)(
    "detects a spelling/case/punctuation/spacing difference on the frontend side: %s", (changed) => {
      expect(compareCatalogs([changed], ["Syn Alpha"])).toMatchObject({
        missingFromFrontend: ["Syn Alpha"], extraInFrontend: [changed],
      });
    },
  );

  it.each(spellingVariants)(
    "detects a spelling/case/punctuation/spacing difference on the backend side: %s", (changed) => {
      expect(compareCatalogs(["Syn Alpha"], [changed])).toMatchObject({
        missingFromFrontend: [changed], extraInFrontend: ["Syn Alpha"],
      });
    },
  );

  it("detects independent changes on either side", () => {
    expect(compareCatalogs(["Syn Front"], ["Syn Back"])).toMatchObject({
      missingFromFrontend: ["Syn Back"], extraInFrontend: ["Syn Front"],
    });
    expect(compareCatalogs(["Syn Back"], ["Syn Front"])).toMatchObject({
      missingFromFrontend: ["Syn Front"], extraInFrontend: ["Syn Back"],
    });
  });
});

describe("names-only projection", () => {
  it("selects only the top-level field and ignores nested/quoted decoys", () => {
    const source = '{"unselected":{"simulator_heroes":["decoy"]},"text":"\\"simulator_heroes\\":[decoy]",' +
      '"simulator_heroes":["Syn ] Hero","Syn \\"Quote\\""],"tail":[{"ignored":true}]}';
    const parse = vi.spyOn(JSON, "parse");
    try {
      expect(extractSimulatorHeroes(source)).toEqual(["Syn ] Hero", 'Syn "Quote"']);
      expect(parse).toHaveBeenCalledTimes(1);
      expect(parse).toHaveBeenCalledWith('["Syn ] Hero","Syn \\"Quote\\""]');
    } finally {
      parse.mockRestore();
    }
  });

  it("preserves backend names verbatim, including duplicates, spacing, case and Unicode", () => {
    const source = '{"simulator_heroes":["Syn A","Syn A"," Syn B","Syn C ","syn c","Syn\\u00a0D","\\uff21"]}';
    expect(extractSimulatorHeroes(source)).toEqual([
      "Syn A", "Syn A", " Syn B", "Syn C ", "syn c", "Syn\u00a0D", "\uff21",
    ]);
  });

  it("reads synthetic backend names rather than returning a frontend catalog copy", () => {
    const expected = ["Syn Backend", "Syn Backend", " Syn Spaced", "syn case"];
    const source = '{"simulator_heroes":["Syn Backend","Syn Backend"," Syn Spaced","syn case"]}';
    const readFile = vi.fn(() => source);

    expect(readCommittedSimulatorHeroes(readFile)).toEqual(expected);
    expect(readFile).toHaveBeenCalledTimes(1);
    expect(readFile).toHaveBeenCalledWith(expect.stringMatching(/backend.*contextual-v1-dori\.json$/), "utf8");
  });

  it.each([
    '{}', '{"simulator_heroes":42}', '{"simulator_heroes":[]}',
    '{"simulator_heroes":[42]}', '{"simulator_heroes":["Syn A",]}',
    '{"simulator_heroes":["Syn A"]',
    '{"simulator_heroes":["Syn A"]}x',
    '{"simulator_heroes":["Syn A"],"simulator_heroes":["Syn B"]}',
    '{"simulator_\\u0068eroes":["Syn A"]}',
    '{"simulator_heroes":["Syn A"],"simulator_\\u0068eroes":["Syn B"]}',
  ])("rejects missing, malformed or duplicate selected fields without echoing input", (source) => {
    expect(() => extractSimulatorHeroes(source)).toThrow("Invalid simulator hero catalog");
  });
});

// #140 owner authorization permits ONLY programmatic simulator_heroes extraction from
// this committed artifact. No other artifact field is decoded, logged or asserted.
// The frontend export and artifact field are independent inputs; runtime pool loaders
// and their environment-dependent overrides are deliberately not involved.
describe("committed frontend/backend simulator catalog parity", () => {
  it("matches both actual canonical catalogs exactly, including duplicates", () => {
    expect(compareCatalogs(heroes.map((hero) => hero.name), readCommittedSimulatorHeroes())).toEqual({
      frontendDuplicates: [], backendDuplicates: [], missingFromFrontend: [], extraInFrontend: [],
    });
  });

  it("ignores machine-specific pool and disabled-hero overrides", () => {
    vi.stubEnv("ML2_SIMULATOR_HERO_POOL", "nonexistent-override-must-not-be-read.json");
    vi.stubEnv("ML2_DISABLED_HEROES", heroes[0].name);
    try {
      expect(compareCatalogs(heroes.map((hero) => hero.name), readCommittedSimulatorHeroes())).toEqual({
        frontendDuplicates: [], backendDuplicates: [], missingFromFrontend: [], extraInFrontend: [],
      });
    } finally {
      vi.unstubAllEnvs();
    }
  });
});
