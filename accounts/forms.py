from django import forms
from django.contrib.auth.forms import AuthenticationForm

from . import lockout


class BDHAuthenticationForm(AuthenticationForm):
    """
    Login form for the redesigned login page (2026-09-28).

    Two deliberate choices beyond Django's default AuthenticationForm:

    - error_messages never distinguishes "no such user" from "wrong
      password" — both collapse to one generic message, so a failed
      attempt can't be used to confirm whether a username/employee ID
      exists in the system.
    - adds `remember_me`, read by accounts.views.BDHLoginView to decide
      the session length. Not a security feature — CLAUDE.md §13 keeps
      2FA and similar login hardening out of scope for now.
    """

    username = forms.CharField(
        label="Employee ID / Username",
        widget=forms.TextInput(
            attrs={
                "autofocus": True,
                "autocomplete": "username",
                "placeholder": "Enter your ID or username",
                "class": "input-control",
            }
        ),
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "current-password",
                "placeholder": "Enter your password",
                "class": "input-control",
            }
        ),
    )
    remember_me = forms.BooleanField(required=False, label="Remember me")

    error_messages = {
        "invalid_login": "Invalid Employee ID / username or password.",  # owner 2026-11-29, decision 5B
        "inactive": "This account has been deactivated. Contact your System Administrator.",
    }

    def clean(self):
        """Lockout (owner 2026-12-10): 3 wrong passwords lock the account for 5 minutes (accounts/lockout.py)."""
        if not lockout.enabled():
            return super().clean()
        key = lockout.account_key(self.cleaned_data.get("username"))
        if lockout.is_locked(key):
            self.locked = True
            raise forms.ValidationError(lockout.locked_message(), code="locked")
        try:
            cleaned = super().clean()
        except forms.ValidationError:
            if self.cleaned_data.get("username") and self.cleaned_data.get("password") is not None:
                if lockout.record_failure(key):
                    self.locked = True
                    raise forms.ValidationError(lockout.locked_message(), code="locked")
            raise
        lockout.clear(key)
        return cleaned
