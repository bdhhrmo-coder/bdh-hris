"""01F47 Rev 2 printout: values and digital stamps from the log (made-up data). The PDF test needs LibreOffice."""

import shutil
import unittest

from django.test import TestCase, override_settings

from . import services
from .f47 import build_document, data_for
from .models import PriorityTarget as P
from .testutil import Cast, service


def _text(doc):
    """Every text run in the document, checkbox content controls included."""
    from docx.oxml.ns import qn

    return "\n".join(t.text or "" for t in doc.element.body.iter(qn("w:t")))


@override_settings(JOB_ORDER_START_DATE=None, TEST_SYSTEM=False)
class F47Tests(TestCase):
    def setUp(self):
        self.c = Cast()
        c = self.c
        self.job = services.file_job(c.labstaff, c.labstaff.user, dict(
            section=c.lab, service_type=service("Electrical", "REPAIR"), priority=P.HIGH,
            location="Laboratory, specimen room", equipment="Ceiling light", details="Made-up: light flickers."))

    def test_filed_only(self):
        d = data_for(self.job)
        self.assertEqual(d["requested"]["word"], "DIGITALLY FILED")
        self.assertIsNone(d["noted"])          # pending
        self.assertIsNone(d["approved"])
        text = _text(build_document(self.job))
        self.assertIn(self.job.reference, text)
        self.assertIn("Laboratory, specimen room", text)
        self.assertIn("PENDING", text)
        self.assertIn("☒", text)                 # a box ticked

    def test_done_and_confirmed(self):
        c, job = self.c, self.job
        services.endorse(job, c.labhead, c.labhead.user)
        services.approve(job, c.ao, c.ao.user)
        services.assign(job, c.gsuhead, c.gsuhead.user, c.tech)
        services.start(job, c.tech, c.tech.user)
        services.mark_done(job, c.tech, c.tech.user, "Replaced the starter.", "1 starter")
        services.confirm(job, c.labstaff, c.labstaff.user)
        text = _text(build_document(job))
        for word in ("DIGITALLY NOTED", "DIGITALLY APPROVED", "DIGITALLY RECEIVED",
                     "DIGITALLY RECORDED DONE", "DIGITALLY CONFIRMED", "Replaced the starter."):
            self.assertIn(word, text)
        self.assertNotIn("PENDING", text)

    def test_returned_banner(self):
        c, job = self.c, self.job
        services.return_job(job, c.labhead, c.labhead.user, "Say which light.")
        doc = build_document(job)
        self.assertIn("RETURNED: Say which light.", "\n".join(p.text for p in doc.paragraphs))

    @unittest.skipUnless(shutil.which("soffice") or shutil.which("libreoffice"), "needs LibreOffice")
    def test_pdf_one_page(self):
        from .f47 import render_pdf

        import os
        import re

        data = render_pdf(self.job)
        out = os.environ.get("JO_F47_SAMPLE")
        if out:  # visual check with made-up data
            with open(out, "wb") as f:
                f.write(data)
            build_document(self.job).save(out.replace(".pdf", ".docx"))
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertEqual(len(re.findall(rb"/Type\s*/Page[^s]", data)), 1)  # both copies on one page
        if out:  # a finished one too, for the eye
            c, job = self.c, self.job
            services.endorse(job, c.labhead, c.labhead.user)
            services.approve(job, c.ao, c.ao.user)
            services.assign(job, c.gsuhead, c.gsuhead.user, c.tech)
            services.start(job, c.tech, c.tech.user)
            services.mark_done(job, c.tech, c.tech.user, "Replaced the starter.", "1 starter")
            services.confirm(job, c.labstaff, c.labstaff.user)
            with open(out.replace(".pdf", "_done.pdf"), "wb") as f:
                f.write(render_pdf(job))

    @unittest.skipUnless(shutil.which("soffice") or shutil.which("libreoffice"), "needs LibreOffice")
    def test_pdf_long_text_still_one_page(self):
        import re

        from .f47 import render_pdf

        c, job = self.c, self.job
        job.details = "Made-up long description of the problem. " * 20
        job.save()
        services.endorse(job, c.labhead, c.labhead.user)
        services.approve(job, c.ao, c.ao.user)
        services.assign(job, c.gsuhead, c.gsuhead.user, c.tech)
        services.start(job, c.tech, c.tech.user)
        services.mark_done(job, c.tech, c.tech.user, "Made-up long account of the work done. " * 20, "Parts " * 30)
        data = render_pdf(job)
        import os
        if os.environ.get("JO_F47_SAMPLE"):
            with open(os.environ["JO_F47_SAMPLE"].replace(".pdf", "_long.pdf"), "wb") as f:
                f.write(data)
        self.assertEqual(len(re.findall(rb"/Type\s*/Page[^s]", data)), 1)

    @unittest.skipUnless(shutil.which("soffice") or shutil.which("libreoffice"), "needs LibreOffice")
    def test_pdf_banner_and_test_line_one_page(self):
        import re

        from .f47 import render_pdf

        c, job = self.c, self.job
        services.endorse(job, c.labhead, c.labhead.user)
        services.return_job(job, c.ao, c.ao.user, "Made-up remark: " + "please add the room number. " * 8)
        with self.settings(TEST_SYSTEM=True):
            data = render_pdf(job)
        self.assertEqual(len(re.findall(rb"/Type\s*/Page[^s]", data)), 1)
