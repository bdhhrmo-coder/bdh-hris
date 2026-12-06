"""Mock-ups for the HR Documents plan (made-up titles and codes only; nothing here is a real BDH document).

How they were made: a page of the running test copy of the HRMS (homepage branch, made-up data) is opened in a
browser, its main area is replaced with the mock content below, and a 1366x768 screenshot is taken in light and
dark mode. Run:  python3 -I mockups.py <session-key-hr> <session-key-employee> <out-dir>   (needs the dev server
on 127.0.0.1:8032). Not part of the application.
"""
import sys
from playwright.sync_api import sync_playwright

B = "http://127.0.0.1:8032"

def chev():
    return '<svg class="icon" aria-hidden="true"><use href="#i-chevron-right"></use></svg>'

STAFF_POLICIES = """
<h1>HR Documents</h1>
<p class="muted" style="margin-top:-.4rem">The current approved version of every HR policy, manual and form. Need help? <a href="#">Help &amp; Support</a></p>
<nav class="tab-row" aria-label="HR Documents"><a class="tab is-active" aria-current="page" href="#">Policies and Manuals (6)</a><a class="tab" href="#">Forms and Templates (14)</a></nav>
<form class="filter-bar card"><div class="form-row">
<label>Search title or code<input type="search" value="" placeholder="e.g. leave, MOCK-HR-02" size="30"></label>
<label>Category<select><option>All categories</option><option>Leave and Attendance</option><option>Recruitment and Selection</option></select></label>
<button type="button">Filter</button></div></form>
<div class="card"><div class="table-scroll"><table>
<thead><tr><th>Title</th><th>Code</th><th>Rev.</th><th>Effective</th><th>Category</th><th></th></tr></thead><tbody>
<tr><td><a href="#"><strong>Sample Leave Administration Policy</strong></a><br><small class="muted">3 related forms</small></td><td>MOCK-HR-01</td><td>2</td><td>Jan 11, 2027</td><td>Leave and Attendance</td><td><a class="btn-secondary btn-sm" href="#">Open PDF</a></td></tr>
<tr><td><a href="#"><strong>Sample Merit Selection Plan</strong></a><br><small class="muted">12 related forms</small></td><td>MOCK-HR-02</td><td>1</td><td>Nov 3, 2026</td><td>Recruitment and Selection</td><td><a class="btn-secondary btn-sm" href="#">Open PDF</a></td></tr>
<tr><td><a href="#"><strong>Sample Learning and Development Manual</strong></a><br><small class="muted">5 related forms</small></td><td>MOCK-HR-03</td><td>0</td><td>Oct 1, 2026</td><td>Learning and Development</td><td><a class="btn-secondary btn-sm" href="#">Open PDF</a></td></tr>
<tr><td><a href="#"><strong>Sample Work-Life Balance Policy</strong></a></td><td>MOCK-HR-04</td><td>0</td><td>Dec 1, 2026</td><td>Employee Welfare</td><td><a class="btn-secondary btn-sm" href="#">Open PDF</a></td></tr>
<tr><td><a href="#"><strong>Sample Personal Pass Policy</strong></a><br><small class="muted">1 related form</small></td><td>MOCK-AO-01</td><td>1</td><td>Jan 1, 2027</td><td>Leave and Attendance</td><td><a class="btn-secondary btn-sm" href="#">Open PDF</a></td></tr>
<tr><td><a href="#"><strong>Sample Rewards and Recognition Plan</strong></a></td><td>MOCK-HR-05</td><td>0</td><td>Jan 1, 2027</td><td>Rewards and Recognition</td><td><a class="btn-secondary btn-sm" href="#">Open PDF</a></td></tr>
</tbody></table></div></div>
"""

STAFF_FORMS = """
<h1>HR Documents</h1>
<nav class="tab-row" aria-label="HR Documents"><a class="tab" href="#">Policies and Manuals (6)</a><a class="tab is-active" aria-current="page" href="#">Forms and Templates (14)</a></nav>
<form class="filter-bar card"><div class="form-row">
<label>Search title or code<input type="search" value="leave" size="30"></label>
<label>Category<select><option>All categories</option></select></label><button type="button">Filter</button></div></form>
<div class="card"><div class="table-scroll"><table>
<thead><tr><th>Title</th><th>Code</th><th>Rev.</th><th>Effective</th><th>Type</th><th></th></tr></thead><tbody>
<tr><td><strong>Application for Leave (Regular staff)</strong><br><small class="muted">Filed and approved in the HRMS</small></td><td>Sample CSC form</td><td>&ndash;</td><td>&ndash;</td><td>Form</td><td><a class="btn-sm" href="#">File in the HRMS</a></td></tr>
<tr><td><strong>Sample COSP Leave Application</strong><br><small class="muted">Filed and approved in the HRMS</small></td><td>MOCK-HR-01F04-A</td><td>1</td><td>Nov 3, 2026</td><td>Form</td><td><a class="btn-sm" href="#">File in the HRMS</a></td></tr>
<tr><td><strong>Sample Allowed-to-Work Form</strong><br><small class="muted">Attach to your CTO claim</small></td><td>MOCK-HR-01F07</td><td>0</td><td>Dec 1, 2026</td><td>Form</td><td><a class="btn-secondary btn-sm" href="#">Download (DOCX)</a></td></tr>
<tr><td><strong>Sample Leave Monitoring Template</strong></td><td>MOCK-HR-01T01</td><td>0</td><td>Dec 1, 2026</td><td>Template</td><td><a class="btn-secondary btn-sm" href="#">Download (XLSX)</a></td></tr>
<tr><td><strong>Sample Certificate of Leave Credits Request</strong></td><td>MOCK-HR-01F09</td><td>2</td><td>Aug 15, 2026</td><td>Form</td><td><a class="btn-secondary btn-sm" href="#">Open PDF</a></td></tr>
</tbody></table></div>
<details style="margin-top:.75rem"><summary><strong>Retired forms (1)</strong> <span class="muted">no longer used</span></summary>
<p class="muted" style="margin:.4rem 0 0">Sample Nomination Form F03 (MOCK-HR-05F03) &mdash; <span class="badge badge-not-approved">Retired</span> Replaced by the Performance module (nominations are filed there). No download.</p></details></div>
"""

POLICY_PAGE = """
<p class="muted"><a href="#">HR Documents</a> &rsaquo; Policies and Manuals</p>
<h1>Sample Leave Administration Policy</h1>
<div class="card"><dl class="dl-grid" style="display:grid;grid-template-columns:max-content 1fr;gap:.35rem 1.2rem;margin:0">
<dt>Code</dt><dd>MOCK-HR-01, Revision 2</dd><dt>Kind</dt><dd>Policy</dd>
<dt>Effective</dt><dd>Jan 11, 2027</dd><dt>Approved by</dt><dd>Chief of Hospital (made-up), Office Order No. MOCK-0001, s. 2026</dd>
<dt>Kept by</dt><dd>HR</dd><dt>Category</dt><dd>Leave and Attendance</dd></dl>
<p style="margin:1rem 0 0"><a class="btn" href="#">Open PDF</a> <small class="muted">2.4 MB &middot; opens in your browser</small></p></div>
<div class="card"><h2>Related forms</h2><table><thead><tr><th>Title</th><th>Code</th><th>Rev.</th><th></th></tr></thead><tbody>
<tr><td>Sample COSP Leave Application</td><td>MOCK-HR-01F04-A</td><td>1</td><td><a class="btn-sm" href="#">File in the HRMS</a></td></tr>
<tr><td>Sample Allowed-to-Work Form</td><td>MOCK-HR-01F07</td><td>0</td><td><a class="btn-secondary btn-sm" href="#">Download (DOCX)</a></td></tr>
<tr><td>Sample Certificate of Leave Credits Request</td><td>MOCK-HR-01F09</td><td>2</td><td><a class="btn-secondary btn-sm" href="#">Open PDF</a></td></tr>
</tbody></table></div>
<div class="card"><h2>Earlier revisions <small class="muted">(HR only)</small></h2><p class="muted" style="margin:0">Revision 1, effective Mar 1, 2026 &mdash; superseded Jan 11, 2027 &middot; <a href="#">Open</a></p></div>
"""

HR_LIST = """
<h1>Manage HR Documents</h1>
<p><a class="btn" href="#">+ Add a document</a> <a class="btn-secondary" href="#">Master list (Excel)</a></p>
<form class="filter-bar card"><div class="form-row">
<label>Search<input type="search" size="24"></label>
<label>Status<select><option>All</option><option>Draft</option><option>Scheduled</option><option>Current</option><option>Retired</option></select></label>
<label>Kind<select><option>All</option></select></label><label>Visible to<select><option>All</option></select></label>
<button type="button">Filter</button></div></form>
<div class="card"><div class="table-scroll"><table>
<thead><tr><th>Title</th><th>Code</th><th>Rev.</th><th>Effective</th><th>Status</th><th>Visible to</th><th>Updated</th><th></th></tr></thead><tbody>
<tr><td><strong>Sample Leave Administration Policy</strong></td><td>MOCK-HR-01</td><td>2</td><td>Jan 11, 2027</td><td><span class="badge badge-pending">Scheduled</span><br><small class="muted">Rev. 1 current until then</small></td><td>All staff</td><td>Dec 6 &middot; M. Sample</td><td><a href="#">Open</a></td></tr>
<tr><td><strong>Sample Merit Selection Plan</strong></td><td>MOCK-HR-02</td><td>1</td><td>Nov 3, 2026</td><td><span class="badge badge-approved">Current</span></td><td>All staff</td><td>Nov 3 &middot; M. Sample</td><td><a href="#">Open</a></td></tr>
<tr><td><strong>Sample Notice to Explain</strong></td><td>MOCK-AO-01F31</td><td>0</td><td>Dec 1, 2026</td><td><span class="badge badge-approved">Current</span></td><td>HR only</td><td>Dec 1 &middot; M. Sample</td><td><a href="#">Open</a></td></tr>
<tr><td><strong>Sample Incident Report Form</strong></td><td>MOCK-AO-01F30</td><td>0</td><td>&ndash;</td><td><span class="badge">Draft</span><br><small class="muted">Waiting for the HR Administrator</small></td><td>Supervisors and management</td><td>Dec 6 &middot; J. Sample</td><td><a href="#">Open</a></td></tr>
<tr><td><strong>Sample Nomination Form F03</strong></td><td>MOCK-HR-05F03</td><td>0</td><td>Jan 1, 2026</td><td><span class="badge badge-not-approved">Retired</span><br><small class="muted">Replaced by the Performance module</small></td><td>All staff</td><td>Nov 26 &middot; M. Sample</td><td><a href="#">Open</a></td></tr>
</tbody></table></div><p class="muted" style="margin:.6rem 0 0">Showing 5 of 20 documents. Superseded revisions are kept on each document's page.</p></div>
"""

UPLOAD_FORM = """
<p class="muted"><a href="#">Manage HR Documents</a> &rsaquo; Sample Leave Administration Policy</p>
<h1>Upload a new revision</h1>
<div class="card" style="max-width:880px">
<p class="muted" style="margin-top:0">Current: Revision 1, effective Mar 1, 2026. The current file stays in use until the new one takes effect; it is kept, never deleted.</p>
<div class="form-row"><label>Revision<input value="2" size="6"></label><label>Effective date<input type="date" value="2027-01-11"></label></div>
<div class="field-block"><span class="field-title">Approval reference</span><input value="Office Order No. MOCK-0001, s. 2026" style="width:100%"><p class="field-help">Typed exactly as on the signed approval. The HRMS records it; it does not approve.</p></div>
<div class="field-block"><span class="field-title">Approved by</span><input value="Chief of Hospital" style="width:100%"></div>
<div class="field-block"><span class="field-title">File</span><input type="file"><p class="field-help">Policies and manuals: PDF only. Forms and templates: PDF, DOCX or XLSX (no macros). Up to 25 MB. The file is kept exactly as uploaded.</p></div>
<div class="field-block"><span class="field-title">What changed</span><textarea rows="2" style="width:100%">Section 5 updated to the new filing rule (made-up example).</textarea></div>
<p style="margin-top:1.2rem"><button type="button">Save as draft</button> <button type="button" class="btn-secondary">Save and publish</button> <small class="muted">Publish: HR Administrator only.</small></p>
</div>
"""

SCREENS = [("staff-policies", "emp", "/announcements/", STAFF_POLICIES),
           ("staff-forms", "emp", "/announcements/", STAFF_FORMS),
           ("policy-page", "emp", "/announcements/", POLICY_PAGE),
           ("hr-list", "hr", "/announcements/manage/", HR_LIST),
           ("hr-upload", "hr", "/announcements/manage/", UPLOAD_FORM)]

if __name__ == "__main__":
    key_hr, key_emp, out = sys.argv[1:4]
    keys = {"hr": open(key_hr).read().strip(), "emp": open(key_emp).read().strip()}
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for name, who, url, html in SCREENS:
            for scheme in ("light", "dark"):
                ctx = b.new_context(viewport={"width": 1366, "height": 768}, device_scale_factor=1)
                ctx.add_cookies([{"name": "sessionid", "value": keys[who], "url": B}])
                pg = ctx.new_page()
                pg.goto(B + url)
                pg.evaluate("([h, s]) => { const m = document.querySelector('main.app-main');"
                            " m.querySelectorAll(':scope > *').forEach(x => { if (!x.classList.contains('messages')) x.remove(); });"
                            " const d = document.createElement('div'); d.innerHTML = h; m.appendChild(d);"
                            " document.querySelectorAll('.nav-current, [aria-current=page].nav-link').forEach(x=>x.removeAttribute('aria-current'));"
                            " document.title = 'HR Documents - BDH HRMS (mock-up)';"
                            " document.documentElement.dataset.theme = s; }", [html, scheme])
                pg.wait_for_timeout(300)
                pg.screenshot(path=f"{out}/{name}-{scheme}.png")
                ctx.close()
        b.close()
