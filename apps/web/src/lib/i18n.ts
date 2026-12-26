/** English text is the key. A new language is one JSON file here plus an entry in LANGUAGES. */
import i18next from "i18next";
import { initReactI18next } from "react-i18next";
import fa from "@/locales/fa.json";
import labels from "@/locales/labels.json";

export const LANGUAGES = [
  { code: "en", name: "English", dir: "ltr" },
  { code: "fa", name: "فارسی", dir: "rtl" },
] as const;

const saved = typeof localStorage !== "undefined" ? localStorage.getItem("wanger-language") : null;
const browser = typeof navigator !== "undefined" ? navigator.language.slice(0, 2) : "en";
const supported = (code: string | null) => LANGUAGES.some((l) => l.code === code);

/** Server messages that carry values, such as a record number and its status. Their patterns, with {{p0}} and {{p1}}, are ordinary keys. */
const tables: Record<string, Record<string, string>> = { fa };
const patterns: Record<string, [RegExp, string][]> = {};
const found = new Map<string, string>();
export function translateMessage(message: string, language: string): string {
  const table = tables[language];
  if (!table || table[message]) return table?.[message] ?? message;
  const id = `${language}:${message}`;
  if (found.has(id)) return found.get(id)!;
  // The longest pattern first, because a short one can match too much.
  patterns[language] ??= Object.entries(table).filter(([k]) => k.includes("{{p0}}")).sort(([a], [b]) => b.length - a.length)
    .map(([k, v]) => [new RegExp(`^${k.replace(/[.*+?^$()|[\]\\]/g, "\\$&").replace(/\{\{p\d\}\}/g, "(.+?)")}$`, "s"), v]);
  let out = message;
  for (const [pattern, text] of patterns[language]) {
    const m = pattern.exec(message);
    if (!m) continue;
    out = text.replace(/\{\{p(\d)\}\}/g, (_, n: string) => { const v = m[Number(n) + 1]!.replace(/^'(.*)'$/, "$1"); return table[words(v)] ?? `\u2068${v}\u2069`; });
    break;
  }
  if (found.size > 500) found.clear();
  found.set(id, out);
  return out;
}
i18next.use({ type: "postProcessor", name: "server", process: (value: string, key: string | string[], _: unknown, translator: { language: string }) =>
  (typeof value === "string" && value === String(key) ? translateMessage(value, translator.language) : value) });

void i18next.use(initReactI18next).init({
  postProcess: ["server"],
  resources: { fa: { translation: fa } },
  lng: supported(saved) ? saved! : supported(browser) ? browser : "en",
  fallbackLng: false, keySeparator: false, nsSeparator: false, returnEmptyString: false,
  interpolation: { escapeValue: false },
});

export function applyDirection() {
  const language = LANGUAGES.find((l) => l.code === i18next.language) ?? LANGUAGES[0];
  document.documentElement.lang = language.code;
  document.documentElement.dir = language.dir;
}
i18next.on("languageChanged", (code) => { localStorage.setItem("wanger-language", code); applyDirection(); });

export const setLanguage = (code: string) => { if (supported(code) && code !== i18next.language) void i18next.changeLanguage(code); };

/** Labels that cannot be derived from the identifier. The API reads a copy of this file for its exports. */
const SPECIAL: Record<string, string> = labels;
/** Readable English for an API identifier, ready to be passed to t(). */
export function words(name: string): string {
  if (SPECIAL[name]) return SPECIAL[name];
  const text = name.replace(/_id$/, "").replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}
export { i18next };
