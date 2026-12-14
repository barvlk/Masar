// Small page behaviors that need the browser: the clock, the theme switch,
// the appearance sliders, and removing a toast once it has faded out.
// No user data is handled here: everything real happens on the server.
"use strict";

// ---------- Clock (in the user's time zone, not the computer's) ----------
function startClock() {
  var clock = document.querySelector(".clock");
  if (!clock) return;
  var timeZone = clock.dataset.timezone;
  // "nu-latn" = Western digits (0-9), "ca-gregory" = the Gregorian calendar,
  // because plain "ar" can default to the Hijri calendar.
  var locale = "ar-u-nu-latn-ca-gregory";
  var timeFormat = new Intl.DateTimeFormat(locale, { timeZone: timeZone, hour: "2-digit", minute: "2-digit" });
  var dateFormat = new Intl.DateTimeFormat(locale, { timeZone: timeZone, weekday: "long", day: "numeric", month: "long" });
  var timeText = clock.querySelector("[data-clock-time]");
  var dateText = clock.querySelector("[data-clock-date]");
  var todayText = document.querySelector("[data-today-date]");

  function tick() {
    var now = new Date();
    timeText.textContent = timeFormat.format(now);
    dateText.textContent = dateFormat.format(now);
    if (todayText) todayText.textContent = dateFormat.format(now);
  }
  tick();
  setInterval(tick, 1000 * 15); // every 15 s is enough for a clock that shows minutes
}

// ---------- Theme switch ----------
function setupThemeSwitch() {
  var current = document.documentElement.dataset.theme;
  document.querySelectorAll("[data-theme-choice]").forEach(function (radio) {
    radio.checked = radio.value === current;
    radio.addEventListener("change", function () {
      document.documentElement.dataset.theme = radio.value;
      try {
        localStorage.setItem("masar-theme", radio.value);
      } catch (error) {} // saving is a convenience: the switch still works without it
    });
  });
}

// ---------- Sliders that change a CSS variable live ----------
function setupSliders() {
  document.querySelectorAll("[data-css-var]").forEach(function (slider) {
    var label = slider.closest(".field").querySelector("[data-slider-value]");
    slider.addEventListener("input", function () {
      var unit = slider.dataset.unit;
      // Only "px" is a real CSS unit. "×" is just for the label (font size 1.125×).
      var cssValue = slider.value + (unit === "px" ? "px" : "");
      document.documentElement.style.setProperty(slider.dataset.cssVar, cssValue);
      label.textContent = slider.value + unit;
    });
  });
}

// ---------- Quick-log window ----------
// HTMX fills the window's body from the server; this code only opens and closes it.
function setupQuickLog() {
  var dialog = document.getElementById("log-dialog");
  if (!dialog) return;

  // htmx:afterSwap fires after HTMX has put new HTML in the page.
  document.body.addEventListener("htmx:afterSwap", function (event) {
    if (event.detail.target.id === "log-dialog-body" && !dialog.open) {
      dialog.showModal(); // modal: on top of the page, focus stays inside, Esc closes
    }
  });

  // The server sends the header "HX-Trigger: log-saved" after a good save.
  // HTMX turns it into this event, and we close the window.
  document.body.addEventListener("log-saved", function () {
    dialog.close();
  });

  dialog.addEventListener("click", function (event) {
    if (event.target.closest("[data-close-dialog]")) {
      dialog.close();
      return;
    }
    // A click on the dimmed area outside the window also closes it. The dimmed
    // area belongs to the <dialog> element itself, so we check the click position.
    var box = dialog.getBoundingClientRect();
    var outside =
      event.clientX < box.left || event.clientX > box.right ||
      event.clientY < box.top || event.clientY > box.bottom;
    if (event.target === dialog && outside) dialog.close();
  });
}

// ---------- Toasts remove themselves after fading out ----------
document.addEventListener("animationend", function (event) {
  if (event.animationName === "toast-out") event.target.remove();
});

document.addEventListener("DOMContentLoaded", function () {
  startClock();
  setupThemeSwitch();
  setupSliders();
  setupQuickLog();
});
