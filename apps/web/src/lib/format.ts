import { i18next } from "./i18n";

/** Regional display settings of the open organization. Set once by the session, read everywhere. */
export const region = {
  timezone: "UTC", calendar: "gregory", date_format: "medium", number_locale: null as string | null, quantity_decimals: 2,
};
const locale = () => region.number_locale || i18next.language || "en";
const empty = (v: unknown) => v === null || v === undefined || v === "";

type Num = string | number | null | undefined;
// Intl formats decimal strings exactly, so amounts never pass through binary floating point.
const run = (v: Num, options: Intl.NumberFormatOptions) => (empty(v) ? "–" : new Intl.NumberFormat(locale(), options).format(v as any));

export const money = (v: Num, currency?: string | null, compact = false) =>
  run(v, {
    ...(currency ? { style: "currency" as const, currency, currencyDisplay: "code" as const } : { minimumFractionDigits: 2, maximumFractionDigits: 4 }),
    ...(compact ? { notation: "compact" as const, minimumFractionDigits: 0, maximumFractionDigits: 1 } : {}),
  });
export const quantity = (v: Num) => run(v, { maximumFractionDigits: 6, minimumFractionDigits: Math.min(region.quantity_decimals, 6) });
export const number = (v: Num, digits = 0) => run(v, { maximumFractionDigits: digits });
export const percent = (v: Num, digits = 0) => (empty(v) ? "–" : new Intl.NumberFormat(locale(), { style: "percent", maximumFractionDigits: digits }).format(Number(v) / 100));
export const signed = (v: Num, digits = 0) => run(v, { maximumFractionDigits: digits, signDisplay: "exceptZero" });

function dateLocale() {
  return `${i18next.language || "en"}-u-ca-${region.calendar}`;
}
/** A calendar date has no time zone, so it is formatted in UTC and never shifts by a day. */
export function date(v: string | null | undefined, style?: "short" | "medium" | "long"): string {
  if (!v) return "–";
  if (region.date_format === "iso" && !style) return v.slice(0, 10);
  const dateStyle = style ?? (region.date_format as "medium");
  return new Intl.DateTimeFormat(dateLocale(), { dateStyle, timeZone: "UTC" }).format(new Date(`${v.slice(0, 10)}T00:00:00Z`));
}
export const dayMonth = (v: string) =>
  new Intl.DateTimeFormat(dateLocale(), { day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(`${v}T00:00:00Z`));
export function dateTime(v: string | null | undefined): string {
  if (!v) return "–";
  return new Intl.DateTimeFormat(dateLocale(), { dateStyle: "medium", timeStyle: "short", timeZone: region.timezone }).format(new Date(v));
}
/** A calendar month such as 2026-01. Financial months are Gregorian in every language. */
export const month = (v: string) =>
  new Intl.DateTimeFormat(`${i18next.language}-u-ca-gregory`, { month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(`${v}-01T00:00:00Z`));
/** Today's date where the project is, not where the browser or the server is. */
export function today(timeZone = region.timezone): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
}
export function fileSize(bytes: number): string {
  const unit = bytes < 1024 * 1024 ? "kilobyte" : "megabyte";
  return new Intl.NumberFormat(locale(), { style: "unit", unit, maximumFractionDigits: 1 }).format(bytes / (unit === "kilobyte" ? 1024 : 1024 * 1024));
}
export const addDays = (day: string, n: number) => new Date(Date.parse(`${day}T00:00:00Z`) + n * 864e5).toISOString().slice(0, 10);
export const daysBetween = (a: string, b: string) => Math.round((Date.parse(b) - Date.parse(a)) / 864e5);
