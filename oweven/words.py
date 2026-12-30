"""The texts of the bot, one JSON file per language."""

import json
from importlib.resources import files

LANGUAGES = {
    "en": "English", "es": "Español", "pt": "Português", "fr": "Français", "de": "Deutsch", "it": "Italiano",
    "ru": "Русский", "tr": "Türkçe", "zh": "中文", "ja": "日本語", "ko": "한국어", "hi": "हिन्दी",
    "id": "Bahasa Indonesia", "ar": "العربية",
}  # fmt: skip
# only a first guess, shown to the group with the way to change it
USUAL_CURRENCY = {
    "en": "USD", "pt": "BRL", "ru": "RUB", "tr": "TRY", "zh": "CNY", "ja": "JPY", "ko": "KRW", "hi": "INR",
    "id": "IDR", "ar": "AED",
}  # fmt: skip
TEXTS = {
    language: json.loads((files("oweven") / "texts" / f"{language}.json").read_text(encoding="utf-8"))
    for language in LANGUAGES
}
RIGHT_TO_LEFT = "\u200f"


def nearest(code: str | None) -> str:
    """ "pt-BR" from Telegram is "pt" here."""
    short = (code or "en").lower().split("-")[0]
    return short if short in LANGUAGES else "en"


def isolated(value: str) -> str:
    """Keeps a Latin name or an amount from being torn apart inside an Arabic line, and the other way round."""
    return f"\u2068{value}\u2069"


class Words:
    def __init__(self, language: str):
        self.language = language
        self.texts = TEXTS[language]

    def __call__(self, key: str, **values: object) -> str:
        text = self.texts[key].format(**{name: isolated(str(value)) for name, value in values.items()})
        return self.line(text)

    def line(self, text: str) -> str:
        if self.language != "ar":
            return text
        return "\n".join(RIGHT_TO_LEFT + line if line else line for line in text.split("\n"))
