export const getHeroImage = (name: string) =>
  name === "Dori"
    ? `${import.meta.env.BASE_URL}SimulatorHeroIcon/Dori.png`
    : `${import.meta.env.BASE_URL}/HeroIcon/${name}.png`;
