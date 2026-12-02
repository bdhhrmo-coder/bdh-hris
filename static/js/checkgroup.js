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
      if (count) count.textContent = max ? n + " of " + max + " chosen" : n + " chosen";
      var problem = "";
      if (exact && n < max) problem = "Choose " + (max - n) + " more.";
      else if (!exact && max && n > max) problem = "Choose at most " + max + ".";
      else if (needUnproposed && n && chosen.every(function (b) { return b.hasAttribute("data-proposed"); }))
        problem = "At least one must be someone the employee did not propose.";
      if (msg) { msg.textContent = problem || (n && (max || needUnproposed) ? "Ready." : ""); msg.classList.toggle("is-error", !!problem && n > 0); }
      if (submit) submit.disabled = !!problem || (exact && n === 0);
    }

    if (filter) {
      filter.addEventListener("input", function () {
        var q = filter.value.toLowerCase().split(/\s+/).filter(Boolean);
        fs.querySelectorAll("label[data-name]").forEach(function (l) {
          var hay = (l.getAttribute("data-name") || "").toLowerCase();
          var keep = l.querySelector("input").checked || q.every(function (w) { return hay.indexOf(w) !== -1; });
          l.hidden = !keep;
        });
      });
      filter.addEventListener("keydown", function (e) { if (e.key === "Enter") e.preventDefault(); });
    }
    boxes.forEach(function (b) { b.addEventListener("change", update); });
    update();
  }

  function init(root) { (root || document).querySelectorAll("[data-checkgroup]").forEach(setup); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { init(); });
  else init();
  document.addEventListener("htmx:afterSwap", function (e) { init(e.target); });
})();
