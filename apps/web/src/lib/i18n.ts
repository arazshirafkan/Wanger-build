/** English text is the key. A new language is one JSON file here plus an entry in LANGUAGES. */
import i18next from "i18next";
import { initReactI18next } from "react-i18next";
import fa from "@/locales/fa.json";

export const LANGUAGES = [
  { code: "en", name: "English", dir: "ltr" },
  { code: "fa", name: "فارسی", dir: "rtl" },
] as const;

const saved = typeof localStorage !== "undefined" ? localStorage.getItem("wanger-language") : null;
const browser = typeof navigator !== "undefined" ? navigator.language.slice(0, 2) : "en";
const supported = (code: string | null) => LANGUAGES.some((l) => l.code === code);

void i18next.use(initReactI18next).init({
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

const SPECIAL: Record<string, string> = {
  rfis: "RFIs", rfi_id: "RFI", rfqs: "RFQs", rfq_id: "RFQ", work_items: "Work breakdown", work_item_id: "WBS element", not_before: "Start no earlier than",
  suppliers: "Companies", supplier_id: "Company", people: "People", ai: "AI", FS: "Finish to start", SS: "Start to start",
  FF: "Finish to finish", SF: "Start to finish", url: "URL", activity_dependencies: "Dependencies", document_revisions: "Revisions",
  catalog_items: "Price catalogue", checklist_templates: "Checklists", project_memberships: "Project team", non_conformances: "Non-conformances",
  temperature_c: "Temperature °C", schedule_baselines: "Baselines", project_risks: "Risks", drawing_id: "Drawing", created_by_id: "Created by",
  estimate_lines: "BoQ items", sha256: "Checksum", org: "Organization", contract_obligations: "Obligations", correspondence: "Correspondence",
};
/** Readable English for an API identifier, ready to be passed to t(). */
export function words(name: string): string {
  if (SPECIAL[name]) return SPECIAL[name];
  const text = name.replace(/_id$/, "").replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}
export { i18next };
