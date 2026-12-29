/// <reference types="node" />
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { heroes } from "./heroes";

describe("hero catalog", () => {
  it("identifies Dori as Mage 134 with a simulator-only image", () => {
    expect(heroes.filter((hero) => hero.name === "Dori")).toEqual([{
      id: 134, name: "Dori", role: ["Mage"],
      image: `${import.meta.env.BASE_URL}SimulatorHeroIcon/Dori.png`,
    }]);
  });

  it("ships the original Mage placeholder as PNG outside recognition references", () => {
    const icon = readFileSync(resolve("public/SimulatorHeroIcon/Dori.png"));
    expect([...icon.subarray(0, 8)]).toEqual([137, 80, 78, 71, 13, 10, 26, 10]);
    expect(icon.readUInt32BE(16)).toBeGreaterThan(0);
    expect(icon.readUInt32BE(20)).toBeGreaterThan(0);
  });
  it("keeps canonical hero IDs and names unique", () => {
    expect(new Set(heroes.map((hero) => hero.id)).size).toBe(heroes.length);
    expect(new Set(heroes.map((hero) => hero.name)).size).toBe(heroes.length);
    expect(heroes.find((hero) => hero.id === 133)).toEqual({
      id: 133,
      name: "Hirara",
      role: ["Assassin"],
      image: `${import.meta.env.BASE_URL}HeroIcon/Hirara.png`,
    });
  });

  it("ships Hirara's actual PNG icon at the catalog path", () => {
    const icon = readFileSync(resolve("public/HeroIcon/Hirara.png"));
    expect([...icon.subarray(0, 8)]).toEqual([137, 80, 78, 71, 13, 10, 26, 10]);
    expect(icon.readUInt32BE(16)).toBe(128);
    expect(icon.readUInt32BE(20)).toBe(128);
  });
});
