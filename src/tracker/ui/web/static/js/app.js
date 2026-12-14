// Small page behaviors that need the browser: the clock, the quick-log window,
// the settings preview and save bar, and removing a toast once it has faded out.
// No user data is handled here: everything real happens on the server.
"use strict";

// ---------- Digits: the same choice as the server's formatting.py ----------
// The server writes <html data-digits="latin|arabic">. "nu-latn" = 0-9, "nu-arab" = ٠-٩.
function digitLocale() {
  var digits = document.documentElement.dataset.digits === "arabic" ? "arab" : "latn";
  // "ca-gregory": plain "ar" can default to the Hijri calendar.
  return "ar-u-nu-" + digits + "-ca-gregory";
}

// ---------- Clock (in the user's time zone, not the computer's) ----------
function startClock() {
  var clock = document.querySelector(".clock");
  if (!clock) return;
  var timeZone = clock.dataset.timezone;
  var locale = digitLocale(); // the clock uses the user's digits too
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

// ---------- Settings form ----------
// Every change is previewed at once on this page, but only kept after "حفظ".
// The save bar shows only while the form differs from what is saved.
function setupSettingsForm() {
  var form = document.querySelector("[data-settings-form]");
  if (!form) return;
  var saveBar = form.querySelector("[data-save-bar]");
  var root = document.documentElement;
  var deviceTheme = window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";

  // The form as one string, e.g. "theme=dark&font_scale=1&...": easy to compare.
  function snapshot() {
    return new URLSearchParams(new FormData(form)).toString();
  }
  var saved = snapshot();

  // Show this page the way the form says, without saving anything.
  function preview() {
    var data = new FormData(form);
    var theme = data.get("theme");
    root.dataset.theme = theme === "system" ? deviceTheme : theme;
    root.style.setProperty("--font-scale", data.get("font_scale"));
  }

  function updateSaveBar() {
    saveBar.classList.toggle("is-visible", snapshot() !== saved);
  }

  form.addEventListener("input", function () {
    preview();
    updateSaveBar();
  });

  // "تراجع": the browser resets the fields AFTER this event, so we wait one tick.
  form.addEventListener("reset", function () {
    setTimeout(function () {
      preview();
      updateSaveBar();
    }, 0);
  });

  // After a good save (HX-Trigger: settings-saved), what is on screen IS what is saved:
  // it becomes the new starting point, for the bar and for "تراجع".
  document.body.addEventListener("settings-saved", function () {
    form.querySelectorAll("input").forEach(function (input) {
      input.defaultChecked = input.checked;
      input.defaultValue = input.value;
    });
    saved = snapshot();
    updateSaveBar();
  });

  // Leaving the page with unsaved changes asks first, so nothing is lost by mistake.
  window.addEventListener("beforeunload", function (event) {
    if (snapshot() !== saved) event.preventDefault();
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

// ---------- Sun / moon buttons (account pages) ----------
// The theme changes at once here; HTMX (hx-post on the same button) saves it on the server.
function setupThemeToggle() {
  var buttons = document.querySelectorAll("[data-set-theme]");
  if (!buttons.length) return;
  var root = document.documentElement;

  function markCurrent() {
    buttons.forEach(function (button) {
      // aria-pressed tells screen readers (and our CSS) which one is on.
      button.setAttribute("aria-pressed", String(button.dataset.setTheme === root.dataset.theme));
    });
  }

  buttons.forEach(function (button) {
    button.addEventListener("click", function () {
      root.dataset.theme = button.dataset.setTheme;
      markCurrent();
    });
  });
  markCurrent();
}

// ---------- Forms that must be sent only once ----------
// Sign-up takes 2-3 seconds (bcrypt is slow on purpose). Without this, a second click
// sends the form again: the account is created by the first request, the second one
// answers "name taken", and the recovery codes from the first answer are never seen.
document.addEventListener("submit", function (event) {
  var form = event.target;
  if (!form.matches("[data-submit-once]")) return;
  if (form.dataset.sending) {
    event.preventDefault(); // already on its way: ignore the extra click
    return;
  }
  form.dataset.sending = "true";
  var button = form.querySelector("[type=submit]");
  if (button) {
    button.disabled = true; // the form is still sent: the submit event has already fired
    if (button.dataset.busyLabel) button.textContent = button.dataset.busyLabel;
  }
});

// Coming BACK to a page (back button) can show it from the browser's memory, with the
// button still disabled. "pageshow" fires then too, so we make the forms usable again.
window.addEventListener("pageshow", function (event) {
  if (!event.persisted) return; // a fresh load: nothing to undo
  document.querySelectorAll("[data-submit-once]").forEach(function (form) {
    delete form.dataset.sending;
    var button = form.querySelector("[type=submit]");
    if (button) button.disabled = false;
  });
});

// ---------- Toasts remove themselves after fading out ----------
document.addEventListener("animationend", function (event) {
  // Toasts and the welcome message remove themselves once they have faded out.
  if (event.animationName === "toast-out" || event.animationName === "welcome-out") {
    event.target.remove();
  }
});

document.addEventListener("DOMContentLoaded", function () {
  startClock();
  setupQuickLog();
  setupSettingsForm();
  setupThemeToggle();
});
