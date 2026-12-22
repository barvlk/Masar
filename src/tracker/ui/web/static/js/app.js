// Small page behaviors that need the browser: the clock, the quick-log window,
// the settings preview and save bar, and removing a toast once it has faded out.
// No user data is handled here: everything real happens on the server.
"use strict";

// ---------- Old copies of pages left in localStorage ----------
// Older versions let HTMX keep copies of the last pages (notes, names, the CSRF token)
// in localStorage, where they stayed even after logging out. HTMX keeps none now
// (htmx-config in skeleton.html), and logging out wipes storage (Clear-Site-Data);
// this removes, on the next visit, whatever an older version already left there.
// try: the browser can refuse storage (private mode, blocked site data).
// "masar-theme" is from an old version too: the theme now lives only in the
// appearance cookie and the account (the server writes it in <html data-theme>
// before the first paint), so a second copy here could only disagree with them.
try {
  localStorage.removeItem("htmx-history-cache");
  localStorage.removeItem("masar-theme");
} catch (error) {}

// ---------- Language for dates and times ----------
// The server writes <html lang="ar|en">. Western digits (0-9) in both languages, and
// the Gregorian calendar ("ca-gregory"), because plain "ar" can default to the Hijri one.
function pageLocale() {
  return document.documentElement.lang === "en" ? "en-GB-u-ca-gregory" : "ar-u-nu-latn-ca-gregory";
}

// ---------- Clock (in the user's time zone, not the computer's) ----------
function startClock() {
  var clock = document.querySelector(".clock");
  if (!clock) return;
  var timeZone = clock.dataset.timezone;
  var locale = pageLocale(); // the clock speaks the page's language too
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
    previewAccent();
  }

  // The chosen swatch holds its three colors for each theme ("fill text soft"):
  // use the ones of the theme now on screen.
  function previewAccent() {
    var chosen = form.querySelector("input[name=accent]:checked");
    if (!chosen) return;
    var colors = chosen.dataset[root.dataset.theme === "light" ? "light" : "dark"].split(" ");
    root.style.setProperty("--accent", colors[0]);
    root.style.setProperty("--accent-text", colors[1]);
    root.style.setProperty("--accent-soft", colors[2]);
  }

  function updateSaveBar() {
    saveBar.classList.toggle("is-visible", snapshot() !== saved);
  }

  form.addEventListener("input", function () {
    preview();
    updateSaveBar();
  });

  // "Undo": the browser resets the fields AFTER this event, so we wait one tick.
  // Going back to the old text size changes the height of everything, which made the
  // page jump: we remember where the page was and put it back there.
  form.addEventListener("reset", function () {
    var scrollTop = window.scrollY;
    setTimeout(function () {
      preview();
      updateSaveBar();
      window.scrollTo({ top: scrollTop, behavior: "instant" });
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

  // ---- Leaving with unsaved changes ----
  // A link in the menu: our own window asks "save and go / discard and go / stay".
  // (Before, only the browser's "beforeunload" guarded the page: the click seemed to do
  // nothing, with no word about the unsaved changes.)
  var unsavedDialog = document.getElementById("unsaved-dialog");
  var leavingTo = null; // where the user wanted to go
  var leaving = false; // true once they chose to go: don't ask a second time

  function isDirty() {
    return snapshot() !== saved;
  }

  // Shake the save bar and bring it into view: "this is what is waiting".
  function callSaveBar() {
    var still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    saveBar.scrollIntoView({ block: "center", behavior: still ? "auto" : "smooth" });
    saveBar.classList.add("is-calling");
    setTimeout(function () {
      saveBar.classList.remove("is-calling");
    }, 1500);
    if (still) return; // no shaking for people who asked for less motion
    // The Web Animations API: a one-time shake that doesn't touch the bar's CSS animation.
    saveBar.animate(
      [
        { transform: "translateX(0)" },
        { transform: "translateX(-6px)" },
        { transform: "translateX(6px)" },
        { transform: "translateX(-4px)" },
        { transform: "translateX(0)" },
      ],
      { duration: 400, easing: "ease-in-out" }
    );
  }

  document.addEventListener("click", function (event) {
    var link = event.target.closest("a[href]");
    if (!link || leaving || !isDirty() || !unsavedDialog) return;
    // Opening in a new tab (Ctrl / Cmd / Shift / middle click) keeps this page as it is.
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    if (link.target === "_blank") return;
    event.preventDefault(); // stay here until the user chooses
    leavingTo = link.href;
    callSaveBar();
    unsavedDialog.showModal();
  });

  if (unsavedDialog) {
    unsavedDialog.addEventListener("close", function () {
      if (!leaving) leavingTo = null; // "stay" (or Esc): forget the link
    });

    unsavedDialog.querySelector("[data-unsaved-discard]").addEventListener("click", function () {
      leaving = true; // so beforeunload doesn't ask again
      window.location.assign(leavingTo);
    });

    unsavedDialog.querySelector("[data-unsaved-save]").addEventListener("click", function () {
      leaving = true;
      unsavedDialog.close();
      form.requestSubmit(); // the normal save (HTMX), with its CSRF token
    });

    // When that save answers OK, go where the user wanted, before HTMX reloads the page
    // (a language change answers with HX-Refresh, which would keep us here).
    form.addEventListener("htmx:beforeOnLoad", function (event) {
      if (!leavingTo) return;
      if (event.detail.xhr.status === 200) {
        event.preventDefault(); // skip the toast and the refresh: we are leaving anyway
        window.location.assign(leavingTo);
      } else {
        leaving = false; // the save failed: stay, and let the page show why
        leavingTo = null;
      }
    });
  }

  // Closing the tab or reloading: only the browser can ask then (its own box).
  window.addEventListener("beforeunload", function (event) {
    if (!leaving && isDirty()) event.preventDefault();
  });
}

// ---------- Windows (<dialog>): quick log, custom category ----------
// HTMX fills a window's body from the server; this code only opens and closes it.
// It works for EVERY <dialog> on the page, so a new window needs no new code.
function setupDialogs() {
  // htmx:afterSwap fires after HTMX has put new HTML in the page. If that HTML
  // landed inside a closed <dialog>, open it.
  document.body.addEventListener("htmx:afterSwap", function (event) {
    var dialog = event.detail.target.closest("dialog");
    if (dialog && !dialog.open) dialog.showModal(); // on top, focus stays inside, Esc closes
  });

  // After a good save the server sends "HX-Trigger: log-saved" or "close-dialog".
  // HTMX turns the header into an event, and we close whatever window is open.
  function closeAll() {
    document.querySelectorAll("dialog[open]").forEach(function (dialog) {
      dialog.close();
    });
  }
  document.body.addEventListener("log-saved", closeAll);
  document.body.addEventListener("close-dialog", closeAll);

  document.querySelectorAll("dialog").forEach(function (dialog) {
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
  });
}

// ---------- Custom category: add / remove field rows ----------
// One listener on the document ("event delegation"): it also works for rows and
// buttons that HTMX adds later, which didn't exist when the page loaded.
document.addEventListener("click", function (event) {
  var add = event.target.closest("[data-add-field]");
  if (add) {
    var form = add.closest("form");
    var rows = form.querySelector("[data-field-rows]");
    var max = Number(rows.dataset.max);
    if (rows.children.length >= max) return; // the server checks the limit too
    // <template> content is never shown; we copy it to make a new empty row.
    var template = form.querySelector("[data-field-row-template]");
    rows.appendChild(template.content.cloneNode(true));
    rows.lastElementChild.querySelector("input").focus();
    syncRemoveButtons(rows);
    return;
  }
  var remove = event.target.closest("[data-remove-field]");
  if (remove) {
    var list = remove.closest("[data-field-rows]");
    // Keep at least one row: a category needs a field.
    if (list.children.length > 1) remove.closest(".field-row").remove();
    syncRemoveButtons(list);
  }
});

// The trash button of the ONLY row is disabled (and says why on hover): before, it
// looked usable but did nothing, while the message said "or remove the field".
function syncRemoveButtons(list) {
  var only = list.children.length === 1;
  list.querySelectorAll("[data-remove-field]").forEach(function (button) {
    button.disabled = only;
    if (only) button.title = button.dataset.onlyTitle;
    else button.removeAttribute("title");
  });
}

// ---------- After HTMX brings back a mistake, go to it ----------
// The first box marked aria-invalid gets the focus and is scrolled into view, so the
// message next to it is seen (it used to be out of sight, at the top of the window).
document.addEventListener("htmx:afterSwap", function (event) {
  var target = event.detail.target;
  target.querySelectorAll("[data-field-rows]").forEach(syncRemoveButtons);
  var wrong = target.querySelector('[aria-invalid="true"]');
  if (!wrong) return;
  var still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  wrong.focus({ preventScroll: true });
  wrong.scrollIntoView({ block: "center", behavior: still ? "auto" : "smooth" });
});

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

// ---------- "Save" waits for a value (quick log) ----------
// A form marked data-needs-value keeps its save button disabled until it has a value:
// "main" = the main field (adding), "any" = any field (editing).
// Comfort only: the server refuses an empty entry anyway.
function updateSaveButton(form) {
  var button = form.querySelector("[data-save]");
  if (!button) return;
  var scope = form.dataset.needsValue === "main" ? form.querySelector(".quick-log__main") : form;
  var inputs = scope.querySelectorAll("input, select, textarea");
  var filled = Array.prototype.some.call(inputs, function (input) {
    if (input.type === "hidden" || input.tagName === "BUTTON") return false;
    if (input.type === "radio" || input.type === "checkbox") {
      // "other" alone isn't a value: its number box must be filled too.
      return input.checked && input.value !== "other";
    }
    return input.value.trim() !== "";
  });
  button.disabled = !filled;
}

document.addEventListener("input", function (event) {
  var form = event.target.closest("[data-needs-value]");
  if (form) updateSaveButton(form);
});
document.addEventListener("change", function (event) {
  var form = event.target.closest("[data-needs-value]");
  if (form) updateSaveButton(form);
});
// When HTMX puts a new window in, set its button right away (an edit starts filled).
document.addEventListener("htmx:afterSwap", function (event) {
  event.detail.target.querySelectorAll("[data-needs-value]").forEach(updateSaveButton);
});

// ---------- A fixed mistake clears its message at once ----------
// A message is about the value that was sent, not the one being typed now. So as soon
// as the user changes a box, the messages about it go, in EVERY form:
// 1. the box's own message, linked by aria-describedby (the accessible link: a screen
//    reader reads the message together with the box), and its red mark (aria-invalid);
// 2. a message shared by a group of boxes: the quick log's main field (its chips and
//    its "other" box share one message, under the group) or one field's label box;
// 3. the form's general message at the top: it was about the last try as a whole.
// "input" fires for typing, for radio chips and for select boxes alike.
document.addEventListener("input", function (event) {
  var box = event.target;
  var form = box.form; // only real form boxes (input, select, textarea) have .form
  if (!form) return;
  dropOwnMessages(box);
  var group = box.closest("fieldset, .field");
  if (group && form.contains(group)) {
    group.querySelectorAll(".field-error").forEach(removeElement);
    group.querySelectorAll('[aria-invalid="true"]').forEach(dropOwnMessages);
  }
  form.querySelectorAll(".form-error:not(.field-error)").forEach(removeElement);
});

// Remove a box's red mark and the error messages linked to it, keeping its other
// descriptions (a hint under the box stays linked).
function dropOwnMessages(box) {
  if (box.getAttribute("aria-invalid") !== "true") return;
  box.removeAttribute("aria-invalid");
  var kept = (box.getAttribute("aria-describedby") || "").split(/\s+/).filter(function (id) {
    var message = id && document.getElementById(id);
    if (message && message.classList.contains("field-error")) {
      message.remove();
      return false;
    }
    return Boolean(id);
  });
  if (kept.length) box.setAttribute("aria-describedby", kept.join(" "));
  else box.removeAttribute("aria-describedby");
}

function removeElement(element) {
  element.remove();
}

// ---------- "Undo" in a toast ----------
// HTMX sends the undo request on click; this only hides the toast so it can't be
// pressed twice. (Hidden, not removed: HTMX still needs the button for its request.)
document.addEventListener("click", function (event) {
  var undo = event.target.closest("[data-toast-undo]");
  if (undo) undo.closest(".toast").classList.add("toast--gone");
});

// ---------- Goal form: the unit, "per day/week" and the limit follow the choices ----------
// The server draws them for the current choice; when the user picks another field or
// period, we update them here so the form never says "hours per day" for a weekly
// minutes goal. Only words and the browser's max change: the server checks again.
function syncGoalForm(form) {
  var field = form.querySelector("[data-goal-field]");
  var chosen = field && field.tagName === "SELECT" ? field.selectedOptions[0] : field;
  var period = form.querySelector('input[name="period"]:checked');
  if (!chosen || !period) return;
  var unit = form.querySelector("[data-goal-unit]");
  var per = form.querySelector("[data-goal-per]");
  var box = form.querySelector('input[name="goal"]');
  if (unit) unit.textContent = chosen.dataset.unit;
  if (per) per.textContent = period.dataset.per;
  if (box) {
    // Each field carries its own limits for a day and a week (config.GOAL_MAX).
    box.max = period.value === "week" ? chosen.dataset.maxWeek : chosen.dataset.maxDay;
    box.placeholder = chosen.dataset.example || "";
  }
}

document.addEventListener("change", function (event) {
  var form = event.target.closest("[data-goal-form]");
  if (form) syncGoalForm(form);
});

// ---------- Add a resource: the examples follow the chosen path ----------
// Each <option> carries its path's examples (data-title-example, data-note-example);
// picking another path puts them in the empty boxes as placeholders. Only the hint
// changes: what the user already typed is never touched.
document.addEventListener("change", function (event) {
  var select = event.target.closest("[data-resource-path]");
  if (!select) return;
  var option = select.selectedOptions[0];
  var form = select.closest("form");
  var title = form.querySelector("[data-title-box]");
  var note = form.querySelector("[data-note-box]");
  if (title) title.placeholder = option.dataset.titleExample;
  if (note) note.placeholder = option.dataset.noteExample;
  // The subject box only belongs to a path with a "subject" field (Study). Hidden AND
  // disabled otherwise: a disabled input isn't sent, so a subject typed for Study
  // doesn't travel with a Gym resource. (The server refuses it anyway.)
  var subject = form.querySelector("[data-subject-field]");
  if (subject) {
    var wanted = option.hasAttribute("data-has-subject");
    subject.hidden = !wanted;
    subject.querySelector("input").disabled = !wanted;
  }
});

// ---------- Toasts remove themselves after fading out ----------
document.addEventListener("animationend", function (event) {
  // Toasts and the welcome message remove themselves once they have faded out.
  if (event.animationName === "toast-drop-out" || event.animationName === "welcome-out") {
    event.target.remove();
  }
});

// ---------- "Are you sure?" in our own window, not the browser's confirm() ----------
// A button that needs a yes keeps its question in hx-confirm="..." (written by the
// server, in the page's language). Before sending, HTMX fires "htmx:confirm": we stop
// its plain browser box and ask in #confirm-dialog (base.html) instead, which looks
// like the app, works the same in every browser, and can say what "yes" does
// ("Delete for good"). The request is sent only when "yes" is pressed.
function setupConfirm() {
  var dialog = document.getElementById("confirm-dialog");
  if (!dialog) return;
  var question = dialog.querySelector("[data-confirm-question]");
  var yes = dialog.querySelector("[data-confirm-yes]");
  var waiting = null; // the request that waits for an answer

  document.addEventListener("htmx:confirm", function (event) {
    if (!event.detail.question) return; // no hx-confirm on this button: nothing to ask
    event.preventDefault(); // HTMX waits instead of calling the browser's confirm()
    waiting = event.detail;
    // textContent: the question is shown as text, never read as HTML.
    question.textContent = event.detail.question;
    var button = event.detail.elt;
    yes.textContent = button.dataset.confirmYes || yes.dataset.defaultLabel;
    // A red "yes" only for what can't be undone (data-confirm-danger on the button).
    yes.classList.toggle("btn--danger", button.hasAttribute("data-confirm-danger"));
    yes.classList.toggle("btn--primary", !button.hasAttribute("data-confirm-danger"));
    dialog.showModal(); // the focus starts on "cancel" (autofocus): Enter never deletes
  });

  yes.addEventListener("click", function () {
    var request = waiting;
    waiting = null;
    dialog.close();
    if (request) request.issueRequest(true); // true: already confirmed, don't ask again
  });

  // Cancel, Esc, or a click outside: the request is dropped.
  dialog.addEventListener("close", function () {
    waiting = null;
  });
}

document.addEventListener("DOMContentLoaded", function () {
  startClock();
  setupDialogs();
  setupConfirm();
  setupSettingsForm();
  setupThemeToggle();
});

