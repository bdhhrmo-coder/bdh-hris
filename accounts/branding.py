"""The system's name as users see it (owner 2026-12-09, rebrand-1). One source: settings.SYSTEM_SHORT_NAME,
SYSTEM_DESCRIPTOR and SYSTEM_NAME. Templates use the "system" variable (accounts.context_processors.system_name);
Python code (printouts, reports, file names) uses these functions. Never type the name anywhere else."""

from django.conf import settings


def short():
    """"Kaagapay": tab titles, top bar on small screens, file names, report titles."""
    return settings.SYSTEM_SHORT_NAME


def descriptor():
    """"BDH Integrated Administrative System": the line under the short name."""
    return settings.SYSTEM_DESCRIPTOR


def full():
    """"Kaagapay: BDH Integrated Administrative System": printouts' system line, login tab title."""
    return settings.SYSTEM_NAME


def source_line():
    return f"Source: {full()}"


def processed_line():
    """The system line on BDH's own forms that carry digital stamps (01F04-A/B/C, F10, F50)."""
    return f"processed electronically through {full()}"


def file_prefix():
    """Start of download file names (letters, digits, hyphen and underscore only)."""
    import re

    return re.sub(r"[^A-Za-z0-9_-]+", "_", short()).strip("_") or "Download"


def former_name_line():
    """'Formerly BDH HRMS' on the login page, or '' when switched off or after its last day
    (owner decision D2, 2026-12-09: shown up to and including Dec 31, 2026, Philippine date)."""
    from datetime import date

    from django.utils import timezone

    if not (getattr(settings, "SHOW_FORMER_NAME", False) and getattr(settings, "SYSTEM_FORMER_NAME", "")):
        return ""
    until = getattr(settings, "SHOW_FORMER_NAME_UNTIL", "")
    if until:
        try:
            if timezone.localdate() > date.fromisoformat(str(until)):
                return ""
        except ValueError:
            pass  # a mistyped date in .env never hides the login page; the line simply stays
    return f"Formerly {settings.SYSTEM_FORMER_NAME}"
