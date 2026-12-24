"""Login card, welcome and thank-you messages, and the lockout (owner work order 2026-12-10). Made-up accounts."""
import time
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from accounts import lockout
from employees.models import Employee

PASSWORD = "Made-up-pass-1"
LOGIN = "/hris/login/"
HOME = "/hris/home/"
WELCOME = "Welcome to Kaagapay, Lorna!"
THANKS = "Thank you for using Kaagapay."


def make_user(username="demo_welcome", emp_id="DEMO-W1", first="Lorna"):
    user = User.objects.create_user(username, password=PASSWORD)
    Employee.objects.create(user=user, employee_id=emp_id, surname="Demo", first_name=first)
    return user


class WelcomeTests(TestCase):
    def setUp(self):
        self.user = make_user()

    def login(self, client=None, **extra):
        c = client or self.client
        return c.post(LOGIN, {"username": "demo_welcome", "password": PASSWORD, **extra}, follow=True)

    def test_first_login_of_the_day_shows_the_welcome_once(self):
        r = self.login()
        self.assertContains(r, "kg-overlay-welcome")
        self.assertContains(r, WELCOME)
        self.assertContains(r, "Your companion in everyday hospital work.")
        self.assertContains(r, "BDH Integrated Administrative System")
        self.assertContains(r, ">Skip</button>")
        self.assertNotContains(self.client.get(HOME), "kg-overlay")  # a reload of Home: not again

    def test_second_login_the_same_day_goes_straight_home(self):
        self.login()
        self.client.post("/logout/")
        r = self.login()
        self.assertRedirects(r, HOME)
        self.assertNotContains(r, "kg-overlay")

    def test_first_login_on_a_new_day_shows_it_again(self):
        self.user.last_login = timezone.now() - timedelta(days=1)
        self.user.save(update_fields=["last_login"])
        self.assertContains(self.login(), WELCOME)

    def test_not_shown_when_coming_from_a_next_link(self):
        r = self.client.post(LOGIN + "?next=/leave/mine/",
                             {"username": "demo_welcome", "password": PASSWORD, "next": "/leave/mine/"}, follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "kg-overlay")

    def test_wrong_password_never_sets_the_welcome(self):
        self.client.post(LOGIN, {"username": "demo_welcome", "password": "not-it"})
        self.assertNotIn("kg_welcome", self.client.session)


class ThankYouTests(TestCase):
    def setUp(self):
        make_user()
        self.client.post(LOGIN, {"username": "demo_welcome", "password": PASSWORD})

    def test_shown_after_log_out_and_not_on_reload(self):
        r = self.client.post("/logout/", follow=True)
        self.assertContains(r, "kg-overlay-goodbye")
        self.assertContains(r, THANKS)
        self.assertContains(r, "You have signed out safely.")
        self.assertContains(r, "On a shared computer, please close the browser when you are done.")
        self.assertNotContains(r, "Lorna")  # no name on a possibly shared PC
        self.assertContains(r, 'id="id_username"')  # the form is there at once
        self.assertNotContains(self.client.get(LOGIN), THANKS)  # reload: plain login page

    def test_not_shown_after_a_session_timeout(self):
        c = Client()
        c.cookies[settings.SESSION_COOKIE_NAME] = "expired-session"
        r = c.get(LOGIN)
        self.assertNotContains(r, THANKS)
        self.assertContains(r, "Session expired. Please log in again.")

    def test_plain_login_page_has_no_thank_you(self):
        self.assertNotContains(Client().get(LOGIN), "kg-overlay")


class LoginButtonTests(TestCase):
    def test_log_in_button_cannot_be_submitted_twice(self):
        html = self.client.get(LOGIN).content.decode()
        self.assertIn('@submit="submitting = true"', html)
        self.assertIn('<button type="submit" class="login-submit" :disabled="submitting">', html)
        self.assertIn('class="btn-spinner" x-show="submitting"', html)
        self.assertIn("Signing in&hellip;", html)

    def test_card_never_floats_and_reduced_motion_is_respected(self):   # motion standard, CLAUDE.md §36
        css = (settings.BASE_DIR / "static" / "css" / "login.css").read_text()
        self.assertNotIn("infinite", css.replace("btn-spin 0.8s linear infinite", ""))
        self.assertIn(".login-card.entrance, .login-card.is-shaking { animation: none; }", css)
        overlay = (settings.BASE_DIR / "static" / "css" / "kg-overlay.css").read_text()
        self.assertIn("@media (prefers-reduced-motion: reduce)", overlay)


@override_settings(LOGIN_LOCKOUT_ATTEMPTS=3, LOGIN_LOCKOUT_SECONDS=300)
class LockoutTests(TestCase):
    def setUp(self):
        cache.clear()
        make_user("demo_lock", "DEMO-L1")

    def tearDown(self):
        cache.clear()

    def post(self, username, password):
        return Client().post(LOGIN, {"username": username, "password": password})

    def test_three_wrong_passwords_lock_the_account(self):
        for _ in range(2):
            r = self.post("demo_lock", "wrong")
            self.assertContains(r, "Invalid Employee ID / username or password.")
        r = self.post("demo_lock", "wrong")
        self.assertContains(r, "This account is locked for 5 minutes.")
        self.assertContains(r, "is-shaking")
        r = self.post("demo_lock", PASSWORD)  # even the right password is refused while locked
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "This account is locked for 5 minutes.")

    def test_username_and_employee_id_count_as_one_account(self):
        self.post("demo_lock", "wrong")
        self.post("DEMO-L1", "wrong")
        self.assertContains(self.post("demo-l1", "wrong"), "locked for 5 minutes")
        self.assertContains(self.post("demo_lock", PASSWORD), "locked for 5 minutes")

    def test_unknown_name_locks_too_so_nothing_reveals_an_account(self):
        for _ in range(3):
            r = self.post("nobody_here", "wrong")
        self.assertContains(r, "locked for 5 minutes")

    def test_a_correct_login_clears_the_count(self):
        self.post("demo_lock", "wrong")
        self.post("demo_lock", "wrong")
        self.assertEqual(self.post("demo_lock", PASSWORD).status_code, 302)
        self.assertContains(self.post("demo_lock", "wrong"), "Invalid Employee ID / username or password.")

    @override_settings(LOGIN_LOCKOUT_SECONDS=1)
    def test_lock_ends_after_the_time(self):
        for _ in range(3):
            self.post("demo_lock", "wrong")
        self.assertContains(self.post("demo_lock", PASSWORD), "locked for 1 minute.")
        time.sleep(1.2)
        self.assertEqual(self.post("demo_lock", PASSWORD).status_code, 302)

    def test_settings(self):
        self.assertEqual(lockout.attempts(), 3)
        self.assertEqual(lockout.seconds(), 300)
