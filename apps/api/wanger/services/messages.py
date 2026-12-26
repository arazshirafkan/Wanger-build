"""Texts of outgoing e-mail, in the reader's language. English is used where a language has no translation."""

TEXTS: dict[str, dict[str, tuple[str, str]]] = {
    "verify": {
        "en": ("Confirm your e-mail address",
               "Hello {name},\n\nConfirm your address for Wanger Build:\n{link}\n\nThe link works for 48 hours."),
        "fa": ("نشانی ایمیل خود را تأیید کنید",
               "سلام {name}،\n\nنشانی خود را برای Wanger Build تأیید کنید:\n{link}\n\nاین پیوند ۴۸ ساعت اعتبار دارد.")},
    "reset": {
        "en": ("Reset your password",
               "Hello {name},\n\nChoose a new password:\n{link}\n\nThe link works for one hour. If you did not ask for "
               "this, ignore this message."),
        "fa": ("بازنشانی گذرواژه",
               "سلام {name}،\n\nگذرواژه‌ی تازه‌ای انتخاب کنید:\n{link}\n\nاین پیوند یک ساعت اعتبار دارد. اگر شما این "
               "درخواست را نداده‌اید، این پیام را نادیده بگیرید.")},
    "invitation": {
        "en": ("{actor} invited you to {organization}",
               "{actor} invited you to join {organization} on Wanger Build as {role}.\n\nAccept the invitation:\n{link}"
               "\n\nThe link works for 7 days."),
        "fa": ("{actor} شما را به {organization} دعوت کرد",
               "{actor} شما را دعوت کرده است تا در Wanger Build با نقش «{role}» به {organization} بپیوندید.\n\n"
               "پذیرفتن دعوت:\n{link}\n\nاین پیوند ۷ روز اعتبار دارد.")},
    "password_changed": {
        "en": ("Your password was changed",
               "Hello {name},\n\nThe password of your Wanger Build account was changed and other devices were signed "
               "out.\n\nIf this was not you, reset the password now:\n{link}"),
        "fa": ("گذرواژه‌ی شما تغییر کرد",
               "سلام {name}،\n\nگذرواژه‌ی حساب شما در Wanger Build تغییر کرد و دستگاه‌های دیگر خارج شدند.\n\nاگر کار شما "
               "نبوده است، همین حالا گذرواژه را بازنشانی کنید:\n{link}")},
    "mfa_enabled": {
        "en": ("Two-step verification is on",
               "Hello {name},\n\nTwo-step verification was turned on for your Wanger Build account.\n\nIf this was not "
               "you, reset your password now:\n{link}"),
        "fa": ("تأیید دومرحله‌ای روشن شد",
               "سلام {name}،\n\nتأیید دومرحله‌ای برای حساب شما در Wanger Build روشن شد.\n\nاگر کار شما نبوده است، همین "
               "حالا گذرواژه را بازنشانی کنید:\n{link}")},
    "mfa_disabled": {
        "en": ("Two-step verification is off",
               "Hello {name},\n\nTwo-step verification was turned off for your Wanger Build account.\n\nIf this was not "
               "you, reset your password now:\n{link}"),
        "fa": ("تأیید دومرحله‌ای خاموش شد",
               "سلام {name}،\n\nتأیید دومرحله‌ای برای حساب شما در Wanger Build خاموش شد.\n\nاگر کار شما نبوده است، همین "
               "حالا گذرواژه را بازنشانی کنید:\n{link}")},
}
ROLE_NAMES = {"fa": {"Owner": "مالک", "Administrator": "مدیر سامانه", "Project manager": "مدیر پروژه",
                     "Engineer": "مهندس", "Site manager": "سرپرست کارگاه", "Quality inspector": "بازرس کیفیت", "Safety officer": "مسئول ایمنی", "Finance": "مالی",
                     "Viewer": "بیننده"}}


def compose(kind: str, language: str | None, **values: str) -> tuple[str, str]:
    language = (language or "en").split("-")[0]
    subject, body = TEXTS[kind].get(language) or TEXTS[kind]["en"]
    if "role" in values:
        values["role"] = ROLE_NAMES.get(language, {}).get(values["role"], values["role"])
    # Line breaks in a name must not reach a mail header.
    return " ".join(subject.format(**values).split())[:200], body.format(**values)
