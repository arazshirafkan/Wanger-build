"""Words for exports in the reader's language.

``wanger/locales`` holds copies of the web app's language files, written by scripts/i18n_keys.py and compared in CI, so
a column has the same name on the screen and on paper.
"""

import json
from functools import cache
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent.parent / "locales"
LANGUAGES = ("en", "fa")
RTL = frozenset({"fa"})


@cache
def table(language: str) -> dict[str, str]:
    path = HERE / f"{language}.json"
    return json.loads(path.read_text("utf-8")) if language in ("labels", *LANGUAGES) and path.exists() else {}


def words(name: str) -> str:
    """Readable English for an identifier. The same rule as ``words()`` in the web app."""
    text = name.removesuffix("_id").replace("_", " ")
    return table("labels").get(name) or text[:1].upper() + text[1:]


def tr(language: str, text: str, **values: Any) -> str:
    out = table(language).get(text, text)
    for key, value in values.items():
        out = out.replace("{{" + key + "}}", str(value))
    return out


def label(language: str, name: str) -> str:
    return tr(language, words(name))
