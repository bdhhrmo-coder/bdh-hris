/* Leave application on formkit: the chosen leave type, 6.B details, and the working-days suggestion.
   Display help only; the server checks everything again (leave/forms.py), and HR checks the number
   of days at its step.

   Working days suggested = Monday to Friday from the first to the last date, minus the dates on the
   Holidays list (HR Admin -> Holidays). It is filled in only while the days box is blank or still holds
   the last suggestion, so a number the employee typed is never overwritten. */
document.addEventListener("alpine:init", () => {
  Alpine.data("leaveForm", (cfg) => ({
    sel: cfg.sel,
    codes: cfg.codes,
    purpose: cfg.purpose,
    holidays: new Set(),
    suggested: null,
    get code() { return this.codes[this.sel] || ""; },

    init() {
      const h = document.getElementById("fk-holidays");
      if (h) this.holidays = new Set(JSON.parse(h.textContent));
    },

    onChange(e) {
      const t = e.target, root = this.$root;
      if (t.name === "leave_type") {
        this.sel = t.value; this.purpose = "";
        root.querySelectorAll("input[name=other_purpose]").forEach((i) => (i.checked = false));
        const n = root.querySelector("input[name=commutation][value=NOT_REQUESTED]"); if (n) n.checked = true;
      }
      if (t.name === "other_purpose") {
        this.purpose = t.value;
        const r = root.querySelector("input[name=commutation][value=REQUESTED]"); if (r) r.checked = true;
      }
      if (t.name === "start_date" || t.name === "end_date") this.suggestDays();
    },

    workingDays(a, b) {
      const d = new Date(a + "T00:00:00"), end = new Date(b + "T00:00:00");
      if (isNaN(d) || isNaN(end) || end < d) return null;
      let n = 0;
      for (; d <= end; d.setDate(d.getDate() + 1)) {
        const wd = d.getDay();
        const iso = d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
        if (wd !== 0 && wd !== 6 && !this.holidays.has(iso)) n += 1;
      }
      return n;
    },

    suggestDays() {
      const root = this.$root;
      const s = root.querySelector("[name=start_date]"), e = root.querySelector("[name=end_date]");
      const box = root.querySelector("[name=number_of_days]");
      if (!s || !e || !box) return;
      const n = this.workingDays(s.value, e.value);
      const untouched = box.value.trim() === "" || (this.suggested !== null && Number(box.value) === this.suggested);
      this.suggested = n;
      if (n !== null && untouched) {
        box.value = String(n);
        box.dispatchEvent(new Event("input", { bubbles: true }));  // formkit recounts completion
      }
    },
  }));
});
