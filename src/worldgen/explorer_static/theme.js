/* Light/dark theme for the World Explorer. Loaded synchronously in <head> so the first paint uses the right theme.
 * Default: the OS preference. Clicking the toggle stores an explicit choice in localStorage. */
(function () {
  "use strict";
  var KEY = "worldgen-explorer-theme";
  var root = document.documentElement;
  var query = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function stored() {
    try {
      var value = window.localStorage.getItem(KEY);
      return value === "dark" || value === "light" ? value : null;
    } catch (err) {
      return null;
    }
  }

  function system() {
    return query && query.matches ? "dark" : "light";
  }

  function apply(theme) {
    root.setAttribute("data-theme", theme);
  }

  apply(stored() || system());

  // Follow OS changes until the user makes an explicit choice.
  if (query) {
    var onChange = function () { if (!stored()) { apply(system()); sync(); } };
    if (query.addEventListener) query.addEventListener("change", onChange);
    else if (query.addListener) query.addListener(onChange);
  }

  var button = null;

  function sync() {
    if (!button) return;
    var dark = root.getAttribute("data-theme") === "dark";
    button.textContent = dark ? "Light mode" : "Dark mode";
    button.setAttribute("aria-pressed", dark ? "true" : "false");
  }

  document.addEventListener("DOMContentLoaded", function () {
    button = document.getElementById("theme-toggle");
    if (!button) return;
    sync();
    button.addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      apply(next);
      try { window.localStorage.setItem(KEY, next); } catch (err) { /* private mode: keep the in-page choice */ }
      sync();
    });
  });
})();
