import { describe, expect, it } from "vitest";
import fa from "@/locales/fa.json";
import keys from "@/locales/keys.json";
import { applyDirection, i18next, LANGUAGES } from "@/lib/i18n";

const placeholders = (s: string) => (s.match(/\{\{\w+\}\}/g) ?? []).sort();

describe("Persian", () => {
  const table = fa as Record<string, string>;
  // keys.json is generated from the web sources, the register metadata and the API messages (scripts/i18n_keys.py).
  it("translates every text the interface can show", () => { expect(keys.filter((k) => !table[k])).toEqual([]); });
  it("has no translation for text that no longer exists", () => { expect(Object.keys(table).filter((k) => !keys.includes(k))).toEqual([]); });
  it("keeps every placeholder", () => { expect(Object.entries(table).filter(([k, v]) => placeholders(k).join() !== placeholders(v).join())).toEqual([]); });
});

it("sets language and direction on the document", async () => {
  for (const { code } of LANGUAGES) {
    await i18next.changeLanguage(code);
    applyDirection();
    expect(document.documentElement).toHaveAttribute("lang", code);
    expect(document.documentElement).toHaveAttribute("dir", code === "fa" ? "rtl" : "ltr");
  }
});

it("translates server messages that carry values", async () => {
  await i18next.changeLanguage("fa");
  expect(i18next.t("PO-0004 is closed. Goods can only be received against an issued order.")).toMatch(/^\u2068PO-0004\u2069 در وضعیت بسته/);
  expect(i18next.t("predecessors: 'Z9' is not an activity")).toContain("\u2068Z9\u2069");
  expect(i18next.t("Something nobody translated")).toBe("Something nobody translated");
  await i18next.changeLanguage("en");
  expect(i18next.t("{{n}} selected", { n: 3 })).toBe("3 selected");
  expect(i18next.t("PO-0004 is closed")).toBe("PO-0004 is closed");
});
