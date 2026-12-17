// Welcome / thank-you message (owner 2026-12-10; presentation only). Plain JavaScript, no library.
// Closes after data-ms milliseconds (settings.KG_OVERLAY_SECONDS: welcome 2.5 s, thank-you 3 s; fix-r5 item 1),
// or at once on a click, a tap or any key. The CSS hides it by itself as well, after the same time.
(function () {
  var o = document.querySelector("[data-kg-overlay]");
  if (!o) return;
  var closed = false;
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var letKeysThrough = o.hasAttribute("data-let-keys-through");  // login page: typing goes on into the form

  function close() {
    if (closed) return;
    closed = true;
    var hadFocus = o.contains(document.activeElement);
    o.classList.add("is-closing");
    window.setTimeout(function () { o.hidden = true; }, reduce ? 0 : 250);
    document.removeEventListener("keydown", onKey, true);
    var target = o.getAttribute("data-focus-after");
    if (hadFocus && target) {
      var el = document.querySelector(target);
      if (el) { if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "-1"); el.focus({ preventScroll: true }); }
    }
  }
  function onKey(e) {
    if (e.key === "Shift" || e.key === "Control" || e.key === "Alt" || e.key === "Meta") return;
    if (!letKeysThrough) e.preventDefault();
    close();
  }

  o.addEventListener("click", close);
  document.addEventListener("keydown", onKey, true);
  var ms = parseInt(o.getAttribute("data-ms"), 10);
  window.setTimeout(close, ms > 0 ? ms : 2500);

  // Screen readers: announce the message once.
  var live = o.querySelector("[data-kg-live]");
  if (live) window.setTimeout(function () { live.textContent = o.getAttribute("data-announce"); }, 60);
  var skip = o.querySelector("[data-kg-skip]");
  if (skip && o.hasAttribute("data-take-focus")) skip.focus({ preventScroll: true });
})();
