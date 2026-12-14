// Picks the theme BEFORE the page is drawn, so there is no flash of the wrong colors.
// Order: the choice saved on this device, otherwise the system setting (dark or light).
// In step D7 the server will send the user's saved choice instead.
(function () {
  var theme = null;
  try {
    theme = localStorage.getItem("masar-theme"); // can throw in private mode: then we ignore it
  } catch (error) {}
  if (theme !== "dark" && theme !== "light") {
    theme = window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  }
  document.documentElement.dataset.theme = theme; // sets <html data-theme="...">
})();
