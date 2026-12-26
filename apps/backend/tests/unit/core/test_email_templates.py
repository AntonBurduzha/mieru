"""render_email: each kind of email from its Jinja2 templates, as HTML and as text."""

from collections.abc import Callable

import pytest
from jinja2 import PackageLoader, UndefinedError

from mieru.core.email import Email, render_email

LINK = "https://app.mieru.example/verify-email?token=" + "t" * 43
LOGIN_URL = "https://app.mieru.example/login"
RESET_LINK = "https://app.mieru.example/reset-password?token=" + "r" * 43
RESET_SUBJECT = "Reset your Mieru password"
IGNORE_IT = "If you didn't ask for this, ignore this email: your password stays as it is."


def verify(link: str = LINK, subject: str = "Confirm your email for Mieru") -> Email:
  return render_email("verify_email", to="ana@example.com", subject=subject, link=link)


def already(login_url: str = LOGIN_URL) -> Email:
  return render_email(
    "already_registered",
    to="ana@example.com",
    subject="You already have a Mieru account",
    login_url=login_url,
  )


def reset(link: str = RESET_LINK, subject: str = RESET_SUBJECT) -> Email:
  return render_email("reset_password", to="ana@example.com", subject=subject, link=link)


def test_verify_email_keeps_its_plain_text_wording() -> None:
  email = verify()

  assert (email.to, email.subject) == ("ana@example.com", "Confirm your email for Mieru")
  assert email.text == (
    f"Open this link within 24 hours to confirm your email:\n\n{LINK}\n\n"
    "If you didn't just sign up for Mieru, ignore this email: opening the link gives the "
    "account to whoever signed up.\n"
  )


def test_already_registered_keeps_its_plain_text_wording() -> None:
  email = already()

  assert (email.to, email.subject) == ("ana@example.com", "You already have a Mieru account")
  assert email.text == (
    "Someone tried to sign up for Mieru with this email, but you already have an account.\n\n"
    f"Log in at {LOGIN_URL}. If it wasn't you, ignore this email.\n"
  )


def test_verify_email_html_has_the_link_as_a_button_and_as_plain_text() -> None:
  html = verify().html

  assert html.startswith("<!DOCTYPE html>")
  assert f'href="{LINK}"' in html
  # The button, and the address itself under it for clients that hide buttons
  assert html.count(LINK) >= 3
  assert "Confirm your email" in html
  assert "didn't just sign up" in html


def test_already_registered_html_has_the_login_link() -> None:
  html = already().html

  assert f'href="{LOGIN_URL}"' in html
  assert "already have an account" in html
  # No verification link in this one
  assert "verify-email" not in html


def test_reset_password_text_gives_the_link_its_hour_and_what_ignoring_it_does() -> None:
  email = reset()

  assert (email.to, email.subject) == ("ana@example.com", RESET_SUBJECT)
  assert f"\n{RESET_LINK}\n" in email.text
  assert "within 1 hour" in email.text
  assert "choose a new password" in email.text
  assert IGNORE_IT in email.text
  # Not the sign-up wording of a verify email
  assert "sign up" not in email.text
  assert "24 hours" not in email.text


def test_reset_password_html_has_the_link_as_a_button_and_as_plain_text() -> None:
  html = reset().html

  assert html.startswith("<!DOCTYPE html>")
  assert f'href="{RESET_LINK}"' in html
  # The button, and the address itself under it for clients that hide buttons
  assert html.count(RESET_LINK) >= 3
  assert "within 1 hour" in html
  assert IGNORE_IT in html
  assert "verify-email" not in html


def test_a_hostile_value_is_escaped_in_the_reset_password_html() -> None:
  hostile = 'https://app.mieru.example/reset-password?token=x"><script>alert(1)</script>'

  email = reset(link=hostile, subject="<b>Hi</b>")

  assert "<script>" not in email.html
  assert "<b>Hi</b>" not in email.html
  assert "&lt;script&gt;" in email.html
  assert "&#34;&gt;" in email.html
  assert hostile in email.text


def test_reset_password_without_its_link_raises_instead_of_rendering_an_empty_one() -> None:
  with pytest.raises(UndefinedError):
    render_email("reset_password", to="ana@example.com", subject=RESET_SUBJECT)


@pytest.mark.parametrize(
  "render",
  [verify, already, reset],
  ids=["verify_email", "already_registered", "reset_password"],
)
def test_the_html_uses_only_inline_styles(render: Callable[[], Email]) -> None:
  html = render().html

  # Mail clients drop <style> blocks and can't read CSS variables
  assert "<style" not in html
  assert "var(" not in html
  assert "<table" in html
  assert 'style="' in html


def test_a_hostile_value_is_escaped_in_the_html() -> None:
  hostile = 'https://app.mieru.example/verify-email?token=x"><script>alert(1)</script>'

  email = verify(link=hostile, subject="<b>Hi</b>")

  assert "<script>" not in email.html
  assert "<b>Hi</b>" not in email.html
  assert "&lt;script&gt;" in email.html
  assert "&#34;&gt;" in email.html
  # Text is never read as HTML, so it keeps the value as it is
  assert hostile in email.text


def test_a_missing_value_raises_instead_of_rendering_an_empty_link() -> None:
  with pytest.raises(UndefinedError):
    render_email("verify_email", to="ana@example.com", subject="Confirm your email for Mieru")


def test_render_email_reads_no_template_from_disk(monkeypatch: pytest.MonkeyPatch) -> None:
  # Every template, the layout and the macros included, was compiled when the module loaded
  def from_disk(*_args: object) -> None:
    raise AssertionError("a template was read from disk")

  monkeypatch.setattr(PackageLoader, "get_source", from_disk)

  assert LINK in verify().html
  assert LOGIN_URL in already().html
