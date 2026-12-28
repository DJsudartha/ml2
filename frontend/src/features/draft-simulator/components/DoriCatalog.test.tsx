import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { heroes } from "../data/heroes";
import { HeroGrid } from "./HeroGrid";
import { PickSlotsColumn } from "./PickSlotsColumn";
import { BanSlotsRow } from "./BanSlotsRow";

describe("Dori simulator integration", () => {
  it("lets users filter and select Dori as a Mage and excludes picked heroes", () => {
    const select = vi.fn();
    const props = { heroes: heroes.filter((hero) => hero.id === 134 || hero.id === 1),
      onHeroSelect: select, bannedHeroIds: new Set<number>(),
      pickedHeroIds: new Set<number>(), currentAction: "pick" };
    const { rerender } = render(<HeroGrid {...props} />);
    fireEvent.click(screen.getByRole("button", { name: "Mage" }));
    fireEvent.click(screen.getByRole("button", { name: /Dori/ }));
    expect(select).toHaveBeenCalledWith(expect.objectContaining({ id: 134, name: "Dori" }));
    fireEvent.click(screen.getByRole("button", { name: "Tank" }));
    expect(screen.queryByRole("button", { name: /Dori/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "All" }));
    rerender(<HeroGrid {...props} pickedHeroIds={new Set([134])} />);
    expect(screen.getByRole("button", { name: /Dori/ })).toBeDisabled();
  });

  it("renders Dori's isolated image in both pick and ban slots", () => {
    const dori = heroes.find((hero) => hero.id === 134)!;
    render(<>
      <PickSlotsColumn heroes={[dori]} currentAction="pick" currentTeam="blue" side="blue" />
      <BanSlotsRow heroes={[dori]} activeIndex={1} side="red" align="right" />
    </>);
    expect(screen.getAllByRole("img", { name: "Dori" })).toHaveLength(2);
    for (const image of screen.getAllByRole("img", { name: "Dori" })) {
      expect(image).toHaveAttribute("src", `${import.meta.env.BASE_URL}SimulatorHeroIcon/Dori.png`);
    }
  });
});
