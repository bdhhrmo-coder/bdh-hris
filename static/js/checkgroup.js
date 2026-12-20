/* Searchable checkbox group (Round 1 issue 5, owner 2026-12-02).
 *
 * <fieldset class="checkgroup" data-checkgroup data-max="3" [data-exact] [data-need-unproposed]>
 *   <legend>...</legend>
 *   <input type="search" data-checkgroup-filter>        optional filter box
 *   <p data-checkgroup-count></p>                       "2 of 3 chosen"
 *   <label data-name="..."><input type="checkbox" name="people" value="1" [data-proposed]> Name</label> ...
 *   <p data-checkgroup-msg></p>                         the rule message
 * </fieldset>
 * and a submit button with data-checkgroup-submit in the same form.
 *
 * Optional (fix-r5 item 5, license types): data-noun="position" makes the count read "18 positions selected";
 * buttons [data-checkgroup-all] / [data-checkgroup-none] tick or clear the boxes now shown; a checkbox
 * [data-checkgroup-only] shows the ticked ones only. A form reset (Cancel) puts the list back as it was.
 *
 * It only helps: stops at the maximum, says what is still needed and keeps the
 * button off until the choice is valid. The server still checks every rule.
 */
(function () {
  "use strict";

  function setup(fs) {
    if (fs.dataset.checkgroupReady) return;
    fs.dataset.checkgroupReady = "1";
    var max = parseInt(fs.dataset.max || "0", 10) || 0;
    var exact = fs.hasAttribute("data-exact");
    var needUnproposed = fs.hasAttribute("data-need-unproposed");
    var boxes = Array.prototype.slice.call(fs.querySelectorAll('input[type="checkbox"]'));
    var filter = fs.querySelector("[data-checkgroup-filter]");
    var count = fs.querySelector("[data-checkgroup-count]");
    var msg = fs.querySelector("[data-checkgroup-msg]");
    var form = fs.closest("form");
    var submit = form ? form.querySelector("[data-checkgroup-submit]") : null;

    function update() {
      var chosen = boxes.filter(function (b) { return b.checked; });
      var n = chosen.length;
      if (max) boxes.forEach(function (b) { b.disabled = !b.checked && n >= max; });
      var noun = fs.dataset.noun;
      if (count) count.textContent = max ? n + " of " + max + " chosen"
        : noun ? n + " " + noun + (n === 1 ? "" : "s") + " selected" : n + " chosen";
      var problem = "";
      if (exact && n < max) problem = "Choose " + (max - n) + " more.";
      else if (!exact && max && n > max) problem = "Choose at most " + max + ".";
      else if (needUnproposed && n && chosen.every(function (b) { return b.hasAttribute("data-proposed"); }))
        problem = "At least one must be someone the employee did not propose.";
      if (msg) { msg.textContent = problem || (n && (max || needUnproposed) ? "Ready." : ""); msg.classList.toggle("is-error", !!problem && n > 0); }
      if (submit) submit.disabled = !!problem || (exact && n === 0);
    }

    var only = fs.querySelector("[data-checkgroup-only]");
    var noun = fs.dataset.noun;
    function applyFilter() {
      var q = filter ? filter.value.toLowerCase().split(/\s+/).filter(Boolean) : [];
      var selOnly = only && only.checked;
      fs.querySelectorAll("label[data-name]").forEach(function (l) {
        var hay = (l.getAttribute("data-name") || "").toLowerCase();
        var checked = l.querySelector("input").checked;
        var match = q.every(function (w) { return hay.indexOf(w) !== -1; });
        // The original lists keep ticked people in view; the position picker filters strictly by the words.
        var keep = noun ? match && (!selOnly || checked) : (checked || match);
        l.hidden = !keep;
      });
    }
    if (filter) {
      filter.addEventListener("input", applyFilter);
      filter.addEventListener("keydown", function (e) { if (e.key === "Enter") e.preventDefault(); });
    }
    if (only) only.addEventListener("change", applyFilter);
    function setShown(value) {
      boxes.forEach(function (b) {
        var l = b.closest("label");
        if (l && !l.hidden && !b.disabled) b.checked = value;
      });
      update();
      applyFilter();
    }
    var allBtn = fs.querySelector("[data-checkgroup-all]");
    var noneBtn = fs.querySelector("[data-checkgroup-none]");
    if (allBtn) allBtn.addEventListener("click", function () { setShown(true); });
    if (noneBtn) noneBtn.addEventListener("click", function () { setShown(false); });
    if (form) form.addEventListener("reset", function () { window.setTimeout(function () { update(); applyFilter(); }, 0); });
    boxes.forEach(function (b) { b.addEventListener("change", function () { update(); if (only && only.checked) applyFilter(); }); });
    update();
  }

  function init(root) { (root || document).querySelectorAll("[data-checkgroup]").forEach(setup); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { init(); });
  else init();
  document.addEventListener("htmx:afterSwap", function (e) { init(e.target); });
})();
