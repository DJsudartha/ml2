import { describe, expect, it, vi } from "vitest";
import { getHeroImage } from "./HeroImage";

describe("hero image URLs", () => {
  it.each(["/", "/ml2/"])("uses the simulator-only Dori image under %s", (base) => {
    vi.stubEnv("BASE_URL", base);
    try {
      expect(getHeroImage("Dori")).toBe(`${base}SimulatorHeroIcon/Dori.png`);
      expect(getHeroImage("Hirara")).toBe(`${base}/HeroIcon/Hirara.png`);
    } finally {
      vi.unstubAllEnvs();
    }
  });
});
