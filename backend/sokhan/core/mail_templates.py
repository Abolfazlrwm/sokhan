"""Persian and English bodies of the account emails.

Every message has a plain-text part (what many clients and all filters read
first) and a small HTML part with inline styles only: no images, no remote
resources, no tracking. Persian messages are right-to-left with Persian
digits; links stay left-to-right. Every interpolated value is HTML-escaped.
"""

from __future__ import annotations

from datetime import datetime
from html import escape
from typing import Literal

from sokhan.core.mail import OutgoingMail

Locale = Literal["fa", "en"]

_PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _number(value: int, locale: Locale) -> str:
    return str(value).translate(_PERSIAN_DIGITS) if locale == "fa" else str(value)


def _moment(value: datetime, locale: Locale) -> str:
    text = value.strftime("%Y-%m-%d %H:%M UTC")
    return text.translate(_PERSIAN_DIGITS) if locale == "fa" else text


_CARD_STYLE = (
    "max-width:520px;margin:0 auto;background:#ffffff;border:1px solid #e7e5e4;"
    "border-radius:12px;padding:28px"
)
_BUTTON_STYLE = (
    "display:inline-block;background:#0f766e;color:#ffffff;text-decoration:none;"
    "font-weight:700;padding:12px 22px;border-radius:10px"
)
_RAW_LINK_STYLE = "margin:0;font-size:12px;color:#78716c;word-break:break-all;text-align:left"


_EMAIL_STYLE = "unicode-bidi:isolate;white-space:nowrap"
# Unicode directional isolates (LRI ... PDI): an address keeps its order
# inside right-to-left plain text.
_LRI, _PDI = "\u2066", "\u2069"


def _html(
    locale: Locale,
    title: str,
    paragraphs: list[str],
    link: str,
    button: str,
    footer: str,
    email: str,
) -> str:
    direction = "rtl" if locale == "fa" else "ltr"
    align = "right" if locale == "fa" else "left"
    font = (
        "Vazirmatn, Tahoma, 'Segoe UI', sans-serif"
        if locale == "fa"
        else ("Inter, 'Segoe UI', Arial, sans-serif")
    )
    # The address is one left-to-right unit that never wraps: inside Persian
    # text, "name-123@example.com" otherwise broke at the hyphen and read
    # out of order.
    isolated = f'<span dir="ltr" style="{_EMAIL_STYLE}">{escape(email)}</span>'
    body = "".join(
        '<p style="margin:0 0 14px;line-height:1.9">'
        f"{escape(paragraph).replace(escape(email), isolated)}</p>"
        for paragraph in paragraphs
    )
    safe_link = escape(link, quote=True)
    return f"""<!doctype html>
<html lang="{locale}" dir="{direction}">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{escape(title)}</title></head>
<body style="margin:0;padding:24px;background:#f5f5f4;font-family:{font};color:#1c1917">
<div style="{_CARD_STYLE};text-align:{align}" dir="{direction}">
<p style="margin:0 0 18px;font-size:20px;font-weight:700;color:#0f766e">{escape(title)}</p>
{body}
<p style="margin:22px 0"><a href="{safe_link}" style="{_BUTTON_STYLE}">{escape(button)}</a></p>
<p style="margin:0 0 6px;font-size:13px;color:#57534e">{escape(footer)}</p>
<p dir="ltr" style="{_RAW_LINK_STYLE}">{safe_link}</p>
</div>
</body>
</html>
"""


def _mail(
    locale: Locale,
    email: str,
    subject: str,
    paragraphs: list[str],
    link: str,
    button: str,
    footer: str,
) -> OutgoingMail:
    lines = paragraphs
    if locale == "fa":
        lines = [line.replace(email, f"{_LRI}{email}{_PDI}") for line in paragraphs]
    return OutgoingMail(
        to=email,
        subject=subject,
        text="\n\n".join([*lines, link]) + "\n",
        html=_html(locale, subject, paragraphs, link, button, footer, email),
        language=locale,
    )


def password_reset(email: str, link: str, minutes: int, locale: Locale) -> OutgoingMail:
    if locale == "fa":
        subject = "بازنشانی رمز عبور سخن"
        paragraphs = [
            "سلام،",
            f"درخواستی برای بازنشانی رمز عبور حساب سخن با نشانی {email} دریافت شد.",
            f"برای انتخاب رمز تازه، دکمهٔ زیر را بزنید. این پیوند تا {_number(minutes, locale)} "
            "دقیقه معتبر است و فقط یک بار کار می‌کند.",
            "اگر شما این درخواست را نداده‌اید، این ایمیل را نادیده بگیرید؛ "
            "رمز فعلی‌تان تغییری نمی‌کند.",
        ]
        button = "انتخاب رمز تازه"
        footer = "اگر دکمه کار نکرد، این نشانی را در مرورگر باز کنید:"
    else:
        subject = "Reset your Sokhan password"
        paragraphs = [
            "Hello,",
            f"Someone asked to reset the password of the Sokhan account {email}.",
            f"Use the button below to choose a new password. The link is valid for "
            f"{minutes} minutes and works only once.",
            "If you did not ask for this, ignore this email: your password stays the same.",
        ]
        button = "Choose a new password"
        footer = "If the button does not work, open this address in your browser:"
    return _mail(locale, email, subject, paragraphs, link, button, footer)


def verify_email(email: str, link: str, hours: int, locale: Locale) -> OutgoingMail:
    if locale == "fa":
        subject = "تأیید نشانی ایمیل در سخن"
        paragraphs = [
            "سلام،",
            f"برای تأیید اینکه {email} نشانی ایمیل حساب سخن شماست، دکمهٔ زیر را بزنید.",
            f"این پیوند تا {_number(hours, locale)} ساعت معتبر است.",
            "اگر شما در سخن ثبت‌نام نکرده‌اید، این ایمیل را نادیده بگیرید.",
        ]
        button = "تأیید ایمیل"
        footer = "اگر دکمه کار نکرد، این نشانی را در مرورگر باز کنید:"
    else:
        subject = "Confirm your email for Sokhan"
        paragraphs = [
            "Hello,",
            f"Confirm that {email} is the email address of your Sokhan account.",
            f"The link is valid for {hours} hours.",
            "If you did not sign up for Sokhan, ignore this email.",
        ]
        button = "Confirm email"
        footer = "If the button does not work, open this address in your browser:"
    return _mail(locale, email, subject, paragraphs, link, button, footer)


def password_changed(
    email: str, when: datetime, recovery_link: str, locale: Locale
) -> OutgoingMail:
    if locale == "fa":
        subject = "رمز عبور حساب سخن تغییر کرد"
        paragraphs = [
            "سلام،",
            f"رمز عبور حساب سخن با نشانی {email} در {_moment(when, locale)} تغییر کرد "
            "و همهٔ نشست‌ها و کلیدهای API قبلی از کار افتادند.",
            "اگر این کار خودتان بوده، کاری لازم نیست. اگر نه، همین حالا با دکمهٔ زیر "
            "رمز را بازنشانی کنید.",
        ]
        button = "بازنشانی رمز عبور"
        footer = "اگر دکمه کار نکرد، این نشانی را در مرورگر باز کنید:"
    else:
        subject = "Your Sokhan password was changed"
        paragraphs = [
            "Hello,",
            f"The password of the Sokhan account {email} was changed at "
            f"{_moment(when, locale)}; every earlier session and API token stopped working.",
            "If this was you, there is nothing to do. If not, reset your password now "
            "with the button below.",
        ]
        button = "Reset password"
        footer = "If the button does not work, open this address in your browser:"
    return _mail(locale, email, subject, paragraphs, recovery_link, button, footer)
