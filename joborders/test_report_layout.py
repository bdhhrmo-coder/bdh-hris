"""fix-r5 item 6: report page layout (shared by the Job Order and Vehicle reports)."""

from django.test import TestCase, override_settings

from printouts.sheet import FormBuilder
from vehicles import report as vreport

from . import report


def _builder():
    f = FormBuilder("TEST REPORT", "", subtitle="Test", paper=report.A4, column_widths=report.COLS)
    report._page_setup(f, "Test Report, 2026")
    return f


class PaginateTests(TestCase):
    def test_no_break_when_everything_fits(self):
        f = _builder()
        report._section(f, "1.  ONE")
        report._table(f, ["A", "B"], [["x", 1]] * 5, [("A", "D"), ("E", "G")])
        self.assertEqual(report._paginate(f), [])

    def test_block_that_does_not_fit_moves_whole_to_the_next_page(self):
        f = _builder()
        for i in range(40):  # fills most of the first page
            report._note(f, f"Line {i}")
        report._section(f, "2.  TWO")
        heading = f.row - 1
        report._table(f, ["A", "B"], [["x", 1]] * 12, [("A", "D"), ("E", "G")])
        breaks = report._paginate(f)
        self.assertEqual(breaks, [heading - 1])  # break just above the heading: heading stays with its table

    def test_long_table_runs_on_but_keeps_its_heading_with_first_rows(self):
        f = _builder()
        for i in range(30):
            report._note(f, f"Line {i}")
        report._section(f, "2.  LONG")
        heading = f.row - 1
        report._table(f, ["A", "B"], [["x", 1]] * 80, [("A", "D"), ("E", "G")])
        breaks = report._paginate(f)
        self.assertNotIn(heading, breaks)  # never a heading alone at a page end
        self.assertTrue(all(b != heading for b in breaks))

    def test_page_setup_footer_scale_margins_and_heights(self):
        f = _builder()
        report._note(f, "x " * 200)  # wraps
        report._paginate(f)
        ws = f.ws
        self.assertIn("Page &P of &N", ws.oddFooter.right.text)
        self.assertIn("Test Report, 2026", ws.oddFooter.left.text)
        self.assertFalse(ws.sheet_properties.pageSetUpPr.fitToPage)
        self.assertEqual(ws.page_setup.scale, 100)
        self.assertAlmostEqual(ws.page_margins.left, 0.63)
        self.assertGreater(ws.row_dimensions[f.row - 1].height, 20)  # a wrapped note gets room for its lines
        for r in range(1, f.row):
            self.assertTrue(ws.row_dimensions[r].height)


@override_settings(VEHICLES_START_DATE=None, JOB_ORDER_START_DATE=None)
class EmptyReportTests(TestCase):
    def test_no_forced_breaks_and_readable_fonts(self):
        for wb in (report.report_sheet(report.build("month", 2026, 12, "all")),
                   vreport.report_sheet(vreport.build("month", 2026, 12))):
            ws = wb["Report"]
            self.assertLessEqual(len(ws.row_breaks.brk), 1)  # little data: two pages at most, no fixed breaks
            sizes = {c.font.sz for row in ws.iter_rows(min_row=10) for c in row if c.value not in (None, "")}
            self.assertGreaterEqual(min(sizes), 8.5)
