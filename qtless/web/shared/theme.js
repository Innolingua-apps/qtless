// The page theme: Midnight (the default), Solarized dark or Solarized light, kept per browser in
// localStorage "qtless.theme". A classic script in <head>, so data-theme is set before first paint;
// window.qtlessTheme lets a page read and set it, and a "qtless-theme" event follows each change.
(() => {
  const KEY = "qtless.theme";
  const THEMES = ["midnight", "dark", "light"];
  const root = document.documentElement;
  const read = () => { try { const t = localStorage.getItem(KEY); return THEMES.includes(t) ? t : THEMES[0]; } catch { return THEMES[0]; } };
  root.dataset.theme = read();
  window.qtlessTheme = {
    list: THEMES,
    get: () => root.dataset.theme,
    set(name) {
      if (!THEMES.includes(name)) return root.dataset.theme;
      try { localStorage.setItem(KEY, name); } catch { /* kept for this page only */ }
      root.dataset.theme = name;
      window.dispatchEvent(new CustomEvent("qtless-theme", { detail: name }));
      return name;
    },
  };
})();
