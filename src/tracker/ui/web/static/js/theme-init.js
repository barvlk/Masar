// Picks the theme BEFORE the page is drawn, so there is no flash of the wrong colors.
// If the user chose dark or light in Settings, the server already wrote
// <html data-theme="..."> and there is nothing to do. For "system" (the default),
// we follow the device: its dark/light setting decides.
(function () {
  var root = document.documentElement;
  if (root.dataset.theme) return;
  root.dataset.theme = window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
})();
