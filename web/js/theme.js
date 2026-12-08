// Runs before first paint (loaded in <head>) so the page never flashes the wrong theme.
(() => {
  const saved = localStorage.getItem("ns-theme");
  const dark = saved ? saved === "dark" : !window.matchMedia("(prefers-color-scheme: light)").matches;
  document.documentElement.dataset.theme = dark ? "dark" : "light";
})();
