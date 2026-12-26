"""List every English text the interface can show, from the web sources, the register metadata and the API's messages.

    uv run --project apps/api python scripts/i18n_keys.py            # writes apps/web/src/locales/keys.json
    uv run --project apps/api python scripts/i18n_keys.py --check    # fails when keys.json is out of date

``apps/web/src/i18n.test.ts`` then requires every language file to translate all of them.
"""

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/api"))

from wanger.core.permissions import AREAS, BUILTIN_ROLES  # noqa: E402
from wanger.core.resource import REGISTRY, describe  # noqa: E402
from wanger.core.units import UNITS  # noqa: E402
from wanger.services import registry  # noqa: E402,F401

WEB, OUT = ROOT / "apps/web/src", ROOT / "apps/web/src/locales/keys.json"
special = dict(re.findall(r'(\w+): "([^"]+)"', (WEB / "lib/i18n.ts").read_text().split("SPECIAL")[1].split("};")[0]))


def words(name: str) -> str:
    if name in special:
        return special[name]
    text = re.sub(r"_id$", "", name).replace("_", " ")
    return text[:1].upper() + text[1:]


keys: set[str] = set()
for path in WEB.rglob("*.ts*"):
    if ".test." in path.name or "/test/" in str(path):
        continue
    source = re.sub(r"(?m)^import .*$", "", path.read_text())
    keys |= set(re.findall(r'\bt\(\s*"((?:[^"\\]|\\.)*)"', source))  # t("...")
    # Texts kept in tables and passed to t() later: sentences and labels start with a capital letter.
    for s in re.findall(r'(?<![=\w.])"((?:[A-Z]|\{\{)[^"\\\n]*)"', source):
        if re.search(r"[a-z]", s) and not re.search(r"^[MHVLZ]\d|[<>]|^(Arrow|Enter|Escape|Content-|GET|POST|X-)", s):
            keys.add(s)
    for s in re.findall(r'words\("(\w+)"\)', source):
        keys.add(words(s))
    if path.name in ("nav.ts",):
        for names in re.findall(r"reg\(([^)]*)\)", source):
            keys |= {words(n) for n in re.findall(r'"(\w+)"', names)}

names = {"created_at", "created_by_id", "updated_at"}
for res in REGISTRY.values():
    d = describe(res)
    keys.add(d["label"])
    names |= {d["name"], *d["transitions"], *d["lines"]}
    for f in [*d["fields"], *(f for cols in d["lines"].values() for f in cols)]:
        names |= {f["name"], *(() if f["choices"] and "ton_us" in f["choices"] else f["choices"] or ())}
names |= {*AREAS, *(a for v in AREAS.values() for a in v)}
keys |= {words(n) for n in names} | {name for name, _ in BUILTIN_ROLES.values()} | {u.name for u in UNITS.values()}

for path in (ROOT / "apps/api/wanger").rglob("*.py"):
    tree = ast.parse(path.read_text())
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, ast.Module | ast.FunctionDef | ast.ClassDef) and n.body and isinstance(n.body[0], ast.Expr)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", getattr(node.func, "attr", ""))
            if name in ("Invalid", "Conflict", "Forbidden", "TooManyRequests", "Unauthorized", "AppError", "ValueError",
                        "_error", "NotFound"):
                for a in node.args:
                    if isinstance(a, ast.Constant) and isinstance(a.value, str) and " " in a.value:
                        keys.add(a.value)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            s = node.value
            if path.name in ("intelligence.py", "ai.py", "finance.py") and " " in s and (
                    "{{" in s or re.match(r"[A-Z][a-z]+ .*\.$|[A-Z][a-z]+ .*(calcul|compar|entered|budget)", s)):
                keys.add(s)

# Emitted by the API as identifiers rather than sentences.
IDENTIFIERS = """schedule cost supply quality safety procurement budget material resource contractor document
calculated reported estimated critical high medium low created updated deleted submit approve reject issue close invited
imported linked file_attached file_removed commitment receipt actual payment original approved_changes revised committed
received paid outstanding open_commitment forecast variance awaiting partial matched over_invoiced changed added removed
ordered_quantity received_quantity short_quantity ordered invoiced change new_revised delivered retrying memberships
invitations api_tokens webhooks organizations risk project_memberships code name status roles rejected conflict entity
schema elements pages author title views units application entities storeys note file document label role is_active version
free professional business enterprise"""
keys |= {words(x) for x in IDENTIFIERS.split()}
# Configuration errors for operators, prompts for the language model, and names of components stay in English.
found = sorted(k for k in keys if re.search(r"[A-Za-z]{2}", k) and k not in {"Wanger Build", "PDF", "CSV", "Ctrl K"}
               and not re.match(r"WANGER_|Use only|You assist|(CostReport|MyWork|OrgSettings|ProjectSettings"
                                r"|SupplierPerformance)$|(Summarise|Analyse|Draft|List|Explain|Write|Answer the) .*\.$", k))
if __name__ == "__main__":
    text = json.dumps(found, indent=0, ensure_ascii=False) + "\n"
    if "--check" in sys.argv:
        sys.exit(0 if OUT.read_text() == text else "keys.json is out of date: run scripts/i18n_keys.py")
    OUT.write_text(text)
    print(len(found), "keys")
