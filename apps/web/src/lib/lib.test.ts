import { beforeEach, describe, expect, it } from "vitest";
import { date, dateTime, money, percent, region, signed, today } from "./format";
import { i18next } from "./i18n";
import type { FieldMeta } from "./session";
import { schemaFor, toDecimal, toPayload, utcToZoned, zonedToUtc } from "./values";
import { safeNext } from "@/pages/auth";

const field = (f: Partial<FieldMeta>) => ({ name: "x", kind: "text", required: false, min: null, max: null, max_length: null, choices: null, ...f }) as FieldMeta;
const problem = (f: Partial<FieldMeta>, value: unknown) => schemaFor([field(f)], {}).safeParse({ x: value }).error?.issues[0]?.message;

describe("numbers", () => {
  it("reads Persian and Arabic digits without floating point", () => {
    expect(toDecimal("۱۲۳٬۴۵۶٫۷۸")).toBe("123456.78");
    expect(toDecimal("٣٫٥")).toBe("3.5");
    expect(toPayload("0.10", field({ kind: "money" }))).toBe("0.10");
    expect(toPayload("99999999999999.9999", field({ kind: "money" }))).toBe("99999999999999.9999");
  });
  it("asks instead of guessing what a comma means", () => { expect(problem({ kind: "money" }, "1,500")).toMatch(/no thousands separators/); });
  it("enforces required, whole-number and range rules", () => {
    expect(problem({ required: true }, " ")).toBe("This field is required");
    expect(problem({ kind: "integer" }, "1.5")).toBe("Enter a whole number");
    expect(problem({ kind: "percent", min: "0", max: "100" } as any, "101")).toBe("This value is too high");
    expect(problem({ kind: "percent", min: "0", max: "100" } as any, "100")).toBeUndefined();
  });
});

describe("regional formatting", () => {
  beforeEach(async () => { Object.assign(region, { timezone: "UTC", calendar: "gregory", date_format: "medium", number_locale: null }); await i18next.changeLanguage("en"); });
  it("formats exact amounts beyond the range of a double", () => { expect(money("99999999999999999.99")).toBe("99,999,999,999,999,999.99"); });
  it("uses the decimals of the currency", () => {
    expect(money("1234.5", "JPY")).toMatch(/1,235$/);
    expect(money("1234.5", "KWD")).toMatch(/1,234\.500$/);
  });
  it("marks missing values instead of showing zero", () => { expect([money(null), percent(null), date(null)]).toEqual(["–", "–", "–"]); });
  it("signs differences but not zero", () => { expect([signed(3), signed(-3), signed(0)]).toEqual(["+3", "-3", "0"]); });
  it("shows Persian digits and the Solar Hijri calendar", async () => {
    await i18next.changeLanguage("fa"); region.calendar = "persian";
    expect(money("1234.5")).toBe("۱٬۲۳۴٫۵۰");
    expect(date("2026-03-21", "short")).toMatch(/۱۴۰۵/);
  });
  it("never shifts a calendar date by the time zone", () => {
    for (const z of ["Pacific/Kiritimati", "Pacific/Pago_Pago"]) { region.timezone = z; expect(date("2026-01-01")).toBe("Jan 1, 2026"); }
  });
  it("shows instants in the project's zone", () => { region.timezone = "Asia/Tokyo"; expect(dateTime("2026-01-01T20:00:00Z")).toMatch(/Jan 2, 2026, 5:00/); });
  it("knows today where the project is", () => { expect(today("Pacific/Kiritimati") >= today("Pacific/Pago_Pago")).toBe(true); });
});

describe("wall-clock times", () => {
  it.each([["2026-07-01T09:00", "Europe/Berlin", "2026-07-01T07:00:00.000Z"], ["2026-01-01T09:00", "Europe/Berlin", "2026-01-01T08:00:00.000Z"], ["2026-06-01T06:30", "Asia/Tehran", "2026-06-01T03:00:00.000Z"], ["2026-03-29T03:30", "Europe/Berlin", "2026-03-29T01:30:00.000Z"]])("%s in %s", (local, zone, utc) => {
    expect(zonedToUtc(local, zone)).toBe(utc);
    expect(utcToZoned(utc, zone)).toBe(local);
  });
});

it("only returns to paths inside the application after sign-in", () => {
  for (const bad of ["https://evil.example", "//evil.example", "/\\evil.example", "javascript:alert(1)", "", null]) expect(safeNext(bad)).toBe("/app");
  expect(safeNext("/o/1/p/2?x=1")).toBe("/o/1/p/2?x=1");
});
