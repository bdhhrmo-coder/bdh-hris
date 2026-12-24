/* Kaagapay form framework (formkit), Phase 2: section navigation, completion and the review step.
   Plain Alpine.js, no build step. The server stays the final judge of every rule: nothing here
   blocks a submit except the optional certification tick.

   How completion is counted: a section's required items are its [data-fk-required] fields that are
   currently shown (a field hidden by a module's own x-show condition does not count). A field is done
   when it has a value (radios / checkboxes: one ticked). Visiting a section never counts. */
document.addEventListener("alpine:init", () => {
  Alpine.data("formkit", (cfg) => {
  // The page root, kept outside Alpine's reactive data. ($el inside a method is the element the
  // expression runs on, not the root, so it cannot be used to find sections.)
  let root = null;
  return {
    cur: cfg.start,
    order: [],
    titles: {},
    counts: {},
    errored: {},
    navOpen: false,
    sideOpen: false,        // form-first layout: opens beside the form on wide screens; the person may hide it
    certified: false,
    pct: 0,
    done: 0,
    total: 0,
    rev: 0,                 // goes up on every recount; review() and missingList() read it so they always redraw
    long: !!cfg.long,       // Part D: completion ring on very long forms (4+ sections from the server, or 15+ required items)
    announce: "",           // polite screen-reader line when a section becomes complete (not on every keystroke)
    ready: false,
    wasFull: {},

    init() {
      root = this.$el;
      root.querySelectorAll(".fk-step").forEach((b) => {
        this.order.push(b.dataset.key);
        this.titles[b.dataset.key] = b.dataset.title;
      });
      (cfg.errored || []).forEach((k) => (this.errored[k] = true));
      if (!this.cur && this.order.length) this.cur = this.order[0];
      if (cfg.formFirst) {
        const wide = window.matchMedia("(min-width: 1280px)");   // same width as "beside the form" in formkit.css
        const place = () => { this.sideOpen = wide.matches; };
        place();
        wide.addEventListener("change", place);
      }
      // x-show reveals a field one frame after the change; count after that, or a field just revealed is missed.
      const recount = () => this.$nextTick(() => setTimeout(() => this.compute(), 40));
      root.addEventListener("input", (e) => { this.clearError(e.target); recount(); });
      root.addEventListener("change", (e) => { this.clearError(e.target); recount(); });
      root.addEventListener("click", recount);   // buttons that change a module's own state (select all, add line)
      recount();
    },

    /* Show or hide the summary. On wide screens the choice is remembered in this browser (display only). */
    toggleSide() {
      this.sideOpen = !this.sideOpen;
    },

    sectionEl(key) { return root && root.querySelector(`[data-fk-section="${key}"]`); },
    index(key) { return this.order.indexOf(key); },
    title(key) { return this.titles[key] || ""; },
    isLast() { return this.index(this.cur) === this.order.length - 1; },

    go(key) {
      if (key !== this.cur) root.dispatchEvent(new CustomEvent("fk-section", { bubbles: true }));  // drafts save on a section move
      this.cur = key;
      this.$nextTick(() => {
        const h = this.sectionEl(key)?.querySelector("h2");
        if (h) { h.focus({ preventScroll: true }); h.scrollIntoView({ block: "nearest" }); }
      });
    },
    next() { const i = this.index(this.cur); if (i < this.order.length - 1) this.go(this.order[i + 1]); },
    prev() { const i = this.index(this.cur); if (i > 0) this.go(this.order[i - 1]); },
    jump(key, fieldId) {
      this.cur = key;
      this.$nextTick(() => {
        const f = document.getElementById(fieldId);
        if (f) { f.scrollIntoView({ block: "center" }); f.focus(); }
      });
    },

    /* A field counts only while it is shown: no ancestor up to its section hidden by x-show. */
    applies(el, sec) {
      for (let n = el; n && n !== sec; n = n.parentElement) {
        if (n.style && n.style.display === "none") return false;
      }
      return true;
    },
    filled(wrap) {
      // A module may give a composite field (a picker, repeating lines) its own value: data-fk-value.
      if (wrap.dataset.fkValue !== undefined) return wrap.dataset.fkValue.trim() !== "";
      const inputs = [...wrap.querySelectorAll("input, select, textarea")].filter((i) => i.type !== "hidden");
      if (!inputs.length) return true;
      if (inputs.some((i) => i.type === "radio" || i.type === "checkbox")) return inputs.some((i) => i.checked);
      if (inputs.some((i) => i.type === "file")) return inputs.some((i) => i.files && i.files.length);
      return inputs.some((i) => (i.value || "").trim() !== "");
    },
    compute() {
      let done = 0, total = 0;
      this.order.forEach((key) => {
        const sec = this.sectionEl(key);
        if (!sec || sec.hasAttribute("data-fk-review")) return;
        const req = [...sec.querySelectorAll("[data-fk-required]")].filter((w) => this.applies(w, sec));
        const d = req.filter((w) => this.filled(w)).length;
        this.counts[key] = { done: d, total: req.length };
        done += d; total += req.length;
      });
      this.pct = total ? Math.round((done / total) * 100) : 100;
      this.done = done; this.total = total;
      this.rev += 1;
      if (total >= 15) this.long = true;      // stays shown once shown (no flicker when a choice hides fields)
      // Announce a section that has just become complete (only after the first count, and only once).
      this.order.forEach((key, i) => {
        const c = this.counts[key];
        const full = !!(c && c.total > 0 && c.done === c.total);
        if (this.ready && full && !this.wasFull[key]) {
          this.announce = `Section ${i + 1}, ${this.title(key)}, complete. ${this.pct}% of required items done.`;
        }
        this.wasFull[key] = full;
      });
      this.ready = true;
    },
    clearError(target) {
      const sec = target.closest("[data-fk-section]");
      const wrap = target.closest(".fk-field");
      if (wrap) wrap.classList.remove("has-error");
      if (sec && !sec.querySelector(".fk-field.has-error")) delete this.errored[sec.dataset.fkSection];
    },

    state(key) {
      const sec = this.sectionEl(key);
      if (sec && sec.hasAttribute("data-fk-review")) return this.missing() ? "pending" : "ready";
      if (this.errored[key]) return "error";
      const c = this.counts[key];
      if (!c) return "pending";
      if (c.total === 0) return "optional";
      return c.done === c.total ? "done" : "pending";
    },
    stateText(key) {
      const s = this.state(key), c = this.counts[key];
      if (s === "error") return "Has errors";
      if (s === "ready") return "Ready to submit";
      if (s === "optional") return "No required items";
      if (s === "done") return "Complete";
      if (this.sectionEl(key)?.hasAttribute("data-fk-review")) return this.plural(this.missing(), "item") + " missing";
      if (c) return this.plural(c.total - c.done, "item") + " missing";
      return "";
    },
    plural(n, word) { return n + " " + word + (n === 1 ? "" : "s"); },
    missing() {
      return Object.values(this.counts).reduce((n, c) => n + (c.total - c.done), 0);
    },
    /* Every required item still blank, by name, for the review step's list (jump links). */
    missingList() {
      void this.rev;
      const out = [];
      this.order.forEach((key) => {
        const sec = this.sectionEl(key);
        if (!sec || sec.hasAttribute("data-fk-review")) return;
        sec.querySelectorAll("[data-fk-required]").forEach((w) => {
          if (this.applies(w, sec) && !this.filled(w)) {
            out.push({ key, sec: this.title(key), fid: w.dataset.fkId, label: this.cleanLabel(w.dataset.fkLabel),
                       text: w.dataset.fkMissing || "Not filled in yet", custom: !!w.dataset.fkMissing });
          }
        });
      });
      return out;
    },
    /* "6.C Number of working days applied for" -> "Number of working days applied for" (form item codes
       stay on the field itself; the lists read better without them). */
    cleanLabel(label) { return (label || "").replace(/^\d+\.[A-Z]\s+/, ""); },

    /* Review step: label and value of every field still shown, section by section. */
    review() {
      void this.rev; // redraw after EVERY change (pct alone stays at 100% when a filled-in date is changed)
      return this.order.map((key) => {
        const sec = this.sectionEl(key);
        if (!sec || sec.hasAttribute("data-fk-review")) return null;
        const rows = [...sec.querySelectorAll("[data-fk-field]")].filter((w) => this.applies(w, sec)).map((w) => {
          const label = w.dataset.fkLabel || "";
          const value = this.display(w);
          const missing = w.hasAttribute("data-fk-required") && !this.filled(w);
          return { label, fid: w.dataset.fkId, missing,
                   wide: !!w.querySelector("textarea") || value.length > 70,   // form-first review: full width
                   value: value || (missing ? (w.dataset.fkMissing || "Not filled in yet") : "—") };
        });
        return { key, title: this.title(key), rows };
      }).filter(Boolean);
    },
    display(wrap) {
      if (wrap.dataset.fkValue !== undefined) return wrap.dataset.fkValue.trim();
      const inputs = [...wrap.querySelectorAll("input, select, textarea")].filter((i) => i.type !== "hidden");
      const picked = inputs.filter((i) => (i.type === "radio" || i.type === "checkbox") && i.checked);
      if (inputs.length === 1 && inputs[0].type === "checkbox") return inputs[0].checked ? "Yes" : "No";
      if (picked.length) return picked.map((i) => (i.closest("label")?.textContent || i.value).trim()).join(", ");
      if (inputs.some((i) => i.type === "radio" || i.type === "checkbox")) return "";
      const i = inputs[0];
      if (!i) return "";
      if (i.tagName === "SELECT") return i.value ? i.selectedOptions[0].textContent.trim() : "";
      if (i.type === "date" && i.value) {
        const d = new Date(i.value + "T00:00:00");
        return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
      }
      if (i.type === "file") return [...(i.files || [])].map((f) => f.name).join(", ");
      return (i.value || "").trim();
    },
  };
  });

  /* One-column pages (formkit/single.html): jump links from the error summary and clearing a field's
     error look once it is changed. No completion figure on short forms (Part D: only very long forms). */
  Alpine.data("formkitSingle", () => ({
    init() {
      const clear = (e) => { const w = e.target.closest(".fk-field"); if (w) w.classList.remove("has-error"); };
      this.$el.addEventListener("input", clear);
      this.$el.addEventListener("change", clear);
    },
    jump(fieldId) {
      const f = document.getElementById(fieldId);
      if (f) { f.scrollIntoView({ block: "center" }); f.focus(); }
    },
  }));
});


/* Part C (owner 2026-12-13): drafts and auto-save. The draft is kept on the SERVER for its owner only;
   nothing is stored in the browser (no localStorage). Saves about 2 s after typing stops, when a field
   changes, on a section move and on "Save draft". A draft keeps no files. Submitting is the module's
   normal POST with fk_draft_id added; the server deletes the draft once the form is accepted. */
(function () {
  function fkDraft() {
    const cfgEl = document.getElementById("fk-draft-config");
    const box = document.querySelector("[data-fk-draft]");
    if (!cfgEl || !box) return;
    const cfg = JSON.parse(cfgEl.textContent);
    const form = box.closest("form");
    const status = box.querySelector("[data-fk-draft-status]");
    const discardBtn = box.querySelector("[data-fk-draft-discard]");
    const csrf = form.querySelector("[name=csrfmiddlewaretoken]")?.value || "";
    let id = cfg.draft ? cfg.draft.id : null;
    let version = cfg.draft ? cfg.draft.version : null;
    let timer = null, busy = false, again = false, stopped = false, submitting = false;
    let last = null;

    const say = (t) => { status.textContent = t; };
    const fields = () => {
      const fd = new FormData(form), out = [];
      for (const [k, v] of fd.entries()) {
        if (k === "csrfmiddlewaretoken" || k.startsWith("fk_") || v instanceof File) continue;
        out.push([k, v]);
      }
      return out;
    };
    const snapshot = () => JSON.stringify(fields());

    function fill(data) {
      Object.entries(data).forEach(([name, val]) => {
        const vals = Array.isArray(val) ? val.map(String) : [String(val)];
        form.querySelectorAll(`[name="${CSS.escape(name)}"]`).forEach((el) => {
          if (el.type === "file") return;
          if (el.type === "checkbox" || el.type === "radio") el.checked = vals.includes(el.value);
          else if (el.tagName === "SELECT" && el.multiple) [...el.options].forEach((o) => (o.selected = vals.includes(o.value)));
          else el.value = vals[0];
          el.dispatchEvent(new Event("input", { bubbles: true }));
          el.dispatchEvent(new Event("change", { bubbles: true }));
        });
      });
    }

    async function save(manual) {
      if (stopped || submitting) return;
      const now = snapshot();
      if (!manual && now === last) return;
      if (busy) { again = true; return; }
      busy = true; say("Saving...");
      const fd = new FormData();
      fields().forEach(([k, v]) => fd.append(k, v));
      fd.append("fk_draft_key", cfg.key); fd.append("fk_draft_title", cfg.title); fd.append("fk_draft_url", cfg.url);
      if (id) { fd.append("fk_draft_id", id); fd.append("fk_draft_version", version); }
      try {
        const r = await fetch(cfg.save_url, { method: "POST", body: fd, credentials: "same-origin",
                                              headers: { "X-CSRFToken": csrf, "X-Requested-With": "fetch" } });
        if (r.status === 409) {
          stopped = true;
          say("This draft was changed in another window. Reload to see the latest.");
        } else if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          say(j.error || "Not saved - check your connection");
        } else {
          const j = await r.json();
          id = j.id; version = j.version; last = now;
          say("Draft saved " + j.saved);
          discardBtn.hidden = false;
          const until = box.querySelector("[data-fk-draft-until]");
          if (until) { until.textContent = j.delete_on; box.querySelector("[data-fk-draft-until-wrap]")?.removeAttribute("hidden"); }
          const u = new URL(location.href);
          if (u.searchParams.get("draft") !== String(id)) { u.searchParams.set("draft", id); history.replaceState(null, "", u); }
        }
      } catch (e) {
        say("Not saved - check your connection");
      } finally {
        busy = false;
        if (again) { again = false; save(false); }
      }
    }
    const later = (ms) => { clearTimeout(timer); timer = setTimeout(() => save(false), ms); };

    let restoring = false;            // events sent while filling in a saved draft are not typing
    form.addEventListener("input", () => { if (!restoring) later(2000); });
    form.addEventListener("change", () => { if (!restoring) later(300); });
    document.addEventListener("fk-section", () => later(0));
    box.querySelector("[data-fk-draft-save]").addEventListener("click", () => { clearTimeout(timer); save(true); });
    discardBtn.addEventListener("click", async () => {
      if (!id || !window.confirm("Discard this draft? What you typed will be deleted.")) return;
      clearTimeout(timer); stopped = true;
      const fd = new FormData();
      const r = await fetch(cfg.discard_url.replace("/0/", "/" + id + "/"), { method: "POST", body: fd,
        credentials: "same-origin", headers: { "X-CSRFToken": csrf, "X-Requested-With": "fetch" } }).catch(() => null);
      if (r && r.ok) location.href = cfg.after_discard;
      else { stopped = false; say("Not discarded - check your connection"); }
    });
    form.addEventListener("submit", () => {
      submitting = true; clearTimeout(timer);
      if (!id) return;
      let h = form.querySelector("input[name=fk_draft_id]");
      if (!h) { h = document.createElement("input"); h.type = "hidden"; h.name = "fk_draft_id"; form.appendChild(h); }
      h.value = id;
    });

    if (cfg.data) {
      restoring = true;
      fill(cfg.data);                                  // twice: a first pass may reveal fields shown by a choice
      setTimeout(() => { fill(cfg.data); last = snapshot(); restoring = false; }, 50);
    } else {
      last = snapshot();
    }
  }
  document.addEventListener("alpine:initialized", fkDraft);
})();

/* Form-first layout (owner 2026-12-24): when someone moves with the Tab key, keep the whole field above the buttons
   that stay in view. The browser alone stops once the first line of a tall box shows. Keyboard only: a click never
   moves the page. */
document.addEventListener("keyup", (e) => {
  if (e.key !== "Tab") return;
  const el = document.activeElement;
  const bar = el && el.closest(".fk-formfirst .fk-main") && document.querySelector(".fk-formfirst .fk-actions");
  if (!bar || bar.contains(el)) return;
  const hidden = el.getBoundingClientRect().bottom + 12 - bar.getBoundingClientRect().top;
  if (hidden > 12) window.scrollBy({ top: hidden, behavior: "instant" });
});
