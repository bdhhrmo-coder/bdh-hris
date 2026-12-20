"""Login lockout (owner 2026-12-10): after 3 wrong passwords for the same account, that account cannot sign in
for 5 minutes, even with the right password. Numbers in settings.LOGIN_LOCKOUT_ATTEMPTS / LOGIN_LOCKOUT_SECONDS.

- Counted per account, not per computer: a username and the matching Employee ID count as the same account.
  A name that matches no account is counted under the typed text, so the message never tells whether an
  account exists.
- Kept in Django's cache (memory of the running server, no database table). A server restart clears it.
- A correct sign-in (when not locked) clears the count. Nothing else about the login changes.
"""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache

def locked_message():
    minutes = max(1, round(seconds() / 60))
    return ("Too many wrong attempts. This account is locked for %d minute%s. "
            "Please try again later, or contact ICTU (IT Support)." % (minutes, "" if minutes == 1 else "s"))


def attempts():
    return getattr(settings, "LOGIN_LOCKOUT_ATTEMPTS", 3)


def seconds():
    return getattr(settings, "LOGIN_LOCKOUT_SECONDS", 300)


def account_key(typed):
    """One key per account: the user id when the typed text is a username or an Employee ID, else the text."""
    text = (typed or "").strip().lower()
    User = get_user_model()
    user = User.objects.filter(username__iexact=text).only("pk").first()
    if user is None:
        from employees.models import Employee

        emp = Employee.objects.filter(employee_id__iexact=text, user__isnull=False).only("user_id").first()
        user_id = emp.user_id if emp else None
    else:
        user_id = user.pk
    return "login-lock:u%s" % user_id if user_id else "login-lock:t:%s" % text


def enabled():
    return attempts() > 0


def is_locked(key):
    return enabled() and bool(cache.get(key + ":locked"))


def record_failure(key):
    """Count one wrong attempt; lock the account when the limit is reached. Returns True if now locked."""
    if not enabled():
        return False
    count = (cache.get(key + ":fails") or 0) + 1
    cache.set(key + ":fails", count, seconds())
    if count >= attempts():
        cache.set(key + ":locked", True, seconds())
        cache.delete(key + ":fails")
        return True
    return False


def clear(key):
    cache.delete_many([key + ":fails", key + ":locked"])
