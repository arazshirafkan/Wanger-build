import { z } from "zod";
import type { FieldMeta } from "./session";

// Zod compiles validators with eval when it can. Our Content-Security-Policy forbids eval, so do not try.
z.config({ jitless: true });

/** Persian and Arabic digits and separators become a plain decimal string. Nothing is ever parsed as a float. */
export function toDecimal(input: string): string {
  return input.trim()
    .replace(/[۰-۹]/g, (d) => String(d.charCodeAt(0) - 0x06f0)).replace(/[٠-٩]/g, (d) => String(d.charCodeAt(0) - 0x0660))
    .replace(/٫/g, ".").replace(/[٬\s\u00a0\u202f']/g, "").replace(/[−–]/g, "-");
}
const NUMERIC = ["number", "money", "quantity", "percent", "integer"];
export const isNumeric = (kind: string) => NUMERIC.includes(kind);

function rule(f: FieldMeta): z.ZodType {
  const need = f.required ? "This field is required" : null;
  if (f.kind === "boolean") return z.any();
  if (f.kind === "tags") return z.any();
  if (f.kind === "json") return z.any();
  return z.any().transform((v) => (v === null || v === undefined ? "" : String(v))).superRefine((raw, ctx) => {
    const fail = (message: string) => ctx.addIssue({ code: "custom", message });
    const v = isNumeric(f.kind) ? toDecimal(raw) : raw.trim();
    if (!v) { if (need) fail(need); return; }
    if (isNumeric(f.kind)) {
      // A lone comma is ambiguous (1,234 or 1,234 thousandths), so ask instead of guessing.
      if (v.includes(",")) return fail("Use a point for decimals and no thousands separators");
      if (!(f.kind === "integer" ? /^-?\d+$/ : /^-?\d*\.?\d+$/).test(v)) return fail(f.kind === "integer" ? "Enter a whole number" : "Enter a number");
      if (f.min !== null && Number(v) < Number(f.min)) return fail("This value is too low");
      if (f.max !== null && Number(v) > Number(f.max)) return fail("This value is too high");
    }
    if (f.kind === "email" && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v)) fail("Enter a valid e-mail address");
    if (f.max_length && v.length > f.max_length) fail("This text is too long");
  });
}
/** Validation built from the same field descriptions the server enforces. The server stays the authority. */
export function schemaFor(fields: FieldMeta[], lines: Record<string, FieldMeta[]>) {
  const shape: Record<string, z.ZodType> = {};
  for (const f of fields) shape[f.name] = rule(f);
  for (const [name, columns] of Object.entries(lines)) {
    shape[name] = z.array(z.looseObject(Object.fromEntries(columns.filter((c) => !c.readonly).map((c) => [c.name, rule(c)])))).optional();
  }
  return z.looseObject(shape);
}
export function toPayload(value: any, f: FieldMeta): any {
  if (f.kind === "boolean") return !!value;
  if (f.kind === "tags") return Array.isArray(value) ? value : String(value ?? "").split(/[,،]/).map((s) => s.trim()).filter(Boolean);
  if (f.kind === "json") return value ?? {};
  if (value === null || value === undefined || String(value).trim() === "") return null;
  if (f.kind === "integer") return Number(toDecimal(String(value)));
  return isNumeric(f.kind) ? toDecimal(String(value)) : typeof value === "string" ? value.trim() : value;
}

/** Wall-clock time in a named zone to an instant, and back to the value of a datetime-local input. */
export function zonedToUtc(local: string, timeZone: string): string {
  const wanted = Date.parse(`${local}:00Z`);
  let guess = wanted;
  for (let i = 0; i < 2; i++) guess += wanted - Date.parse(`${utcToZoned(new Date(guess).toISOString(), timeZone)}:00Z`);
  return new Date(guess).toISOString();
}
export function utcToZoned(iso: string, timeZone: string): string {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-GB", {
    timeZone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(new Date(iso)).map((x) => [x.type, x.value]));
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
}
