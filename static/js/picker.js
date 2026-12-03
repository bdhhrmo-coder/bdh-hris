/* Shared employee picker (Round 1 issue 2, owner 2026-12-02).
 *
 * Turns any <select data-picker> into a type-ahead box. It searches ONLY the
 * options already in that select, which the page built from its own list of
 * people the user may choose, so nobody sees more than before. The select stays
 * in the form and is what gets submitted; the server checks are unchanged.
 *
 *   data-picker               enhance this select
 *   data-picker-go            the option values are links: open the page on pick
 *   option data-meta="..."    extra text shown and searched (employee ID, section)
 *
 * Keyboard: type, Arrow Down / Up, Enter to pick, Escape to close.
 * Without JavaScript the plain select still works.
 */
(function () {
  "use strict";
  var LIMIT = 10;
  var seq = 0;

  function words(s) { return (s || "").toLowerCase().split(/\s+/).filter(Boolean); }

  function enhance(sel) {
    if (sel.dataset.pickerReady) return;
    sel.dataset.pickerReady = "1";
    seq += 1;
    var id = "picker-" + seq;
    var go = sel.hasAttribute("data-picker-go");
    var items = Array.prototype.filter.call(sel.options, function (o) { return o.value !== ""; })
      .map(function (o) {
        var meta = o.getAttribute("data-meta") || "";
        return { value: o.value, label: o.textContent.trim(), meta: meta,
                 hay: (o.textContent + " " + meta).toLowerCase() };
      });

    var wrap = document.createElement("div");
    wrap.className = "emp-picker";
    var input = document.createElement("input");
    input.type = "text";
    input.className = "emp-picker-input";
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-expanded", "false");
    input.setAttribute("aria-controls", id + "-list");
    input.setAttribute("autocomplete", "off");
    input.placeholder = sel.getAttribute("data-placeholder") || "Type a surname, first name or ID";
    var label = sel.getAttribute("aria-label");
    if (label) input.setAttribute("aria-label", label);
    if (sel.id) { input.id = sel.id + "-picker"; var lab = document.querySelector('label[for="' + sel.id + '"]'); if (lab) lab.htmlFor = input.id; }
    var list = document.createElement("ul");
    list.className = "emp-picker-list";
    list.id = id + "-list";
    list.setAttribute("role", "listbox");
    list.hidden = true;
    var note = document.createElement("p");
    note.className = "emp-picker-note";
    note.setAttribute("aria-live", "polite");

    sel.parentNode.insertBefore(wrap, sel);
    wrap.appendChild(input);
    wrap.appendChild(list);
    wrap.appendChild(note);
    wrap.appendChild(sel);
    sel.classList.add("emp-picker-native");
    sel.tabIndex = -1;
    sel.setAttribute("aria-hidden", "true");

    // Start empty unless the page chose someone (a blank option, or an explicit "selected").
    var chosen = sel.querySelector("option[selected]");
    if (chosen && chosen.value) { input.value = chosen.textContent.trim(); }
    else {
      if (!sel.querySelector('option[value=""]')) {
        var blank = document.createElement("option"); blank.value = ""; blank.textContent = "";
        sel.insertBefore(blank, sel.firstChild);
      }
      sel.value = "";
    }

    var shown = [], active = -1;

    function close() { list.hidden = true; input.setAttribute("aria-expanded", "false"); active = -1; input.removeAttribute("aria-activedescendant"); }

    function render() {
      var q = words(input.value);
      var hits = items.filter(function (it) { return q.every(function (w) { return it.hay.indexOf(w) !== -1; }); });
      shown = hits.slice(0, LIMIT);
      list.innerHTML = "";
      shown.forEach(function (it, i) {
        var li = document.createElement("li");
        li.id = id + "-opt-" + i;
        li.setAttribute("role", "option");
        li.className = "emp-picker-option";
        li.textContent = it.label;
        if (it.meta) { var m = document.createElement("small"); m.textContent = " " + it.meta; li.appendChild(m); }
        li.addEventListener("mousedown", function (e) { e.preventDefault(); pick(i); });
        list.appendChild(li);
      });
      note.textContent = !q.length ? "" : !hits.length ? "No match." :
        hits.length > LIMIT ? "Showing " + LIMIT + " of " + hits.length + ". Type more to narrow it." : "";
      list.hidden = !shown.length;
      input.setAttribute("aria-expanded", shown.length ? "true" : "false");
      move(shown.length ? 0 : -1);
    }

    function move(i) {
      active = i;
      Array.prototype.forEach.call(list.children, function (li, n) { li.setAttribute("aria-selected", n === i ? "true" : "false"); });
      if (i >= 0) { input.setAttribute("aria-activedescendant", id + "-opt-" + i); list.children[i].scrollIntoView({ block: "nearest" }); }
      else input.removeAttribute("aria-activedescendant");
    }

    function pick(i) {
      var it = shown[i];
      if (!it) return;
      input.value = it.label;
      note.textContent = "";
      close();
      if (go) { window.location.href = it.value; return; }
      sel.value = it.value;
      sel.dispatchEvent(new Event("change", { bubbles: true }));
    }

    input.addEventListener("input", function () { sel.value = ""; render(); });
    input.addEventListener("focus", function () { if (input.value && sel.value === "") render(); });
    input.addEventListener("blur", function () { setTimeout(close, 100); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { e.preventDefault(); if (list.hidden) render(); else move(Math.min(active + 1, shown.length - 1)); }
      else if (e.key === "ArrowUp") { e.preventDefault(); move(Math.max(active - 1, 0)); }
      else if (e.key === "Enter") { if (!list.hidden && active >= 0) { e.preventDefault(); pick(active); } else if (!sel.value && !go) { e.preventDefault(); note.textContent = "Pick a name from the list."; } }
      else if (e.key === "Escape") { close(); }
    });
    if (sel.form) {
      sel.form.addEventListener("submit", function (e) {
        if (sel.required && !sel.value) { e.preventDefault(); note.textContent = "Pick a name from the list."; input.focus(); }
      });
    }
  }

  function init(root) { (root || document).querySelectorAll("select[data-picker]").forEach(enhance); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { init(); });
  else init();
  document.addEventListener("htmx:afterSwap", function (e) { init(e.target); });
})();
