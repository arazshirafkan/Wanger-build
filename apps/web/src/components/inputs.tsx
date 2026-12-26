import { CalendarDays, ChevronLeft, ChevronRight, X } from "lucide-react";
import { Popover } from "radix-ui";
import { useId, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { addDays, date as show, region, today } from "@/lib/format";
import { words } from "@/lib/i18n";
import { useOptions } from "@/lib/options";
import { type FieldMeta, useWorkspace } from "@/lib/session";
import { isNumeric, utcToZoned, zonedToUtc } from "@/lib/values";
import { Button, cn, Select, useDebounced } from "./ui";

interface Common { id?: string; "aria-required"?: true; "aria-invalid"?: true; "aria-describedby"?: string; "aria-label"?: string }

/** Date entry in the organization's calendar. The value is always an ISO date. */
export function DateInput({ value, onChange, ...rest }: Common & { value: string; onChange: (v: string) => void }) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(false);
  const [cursor, setCursor] = useState("");
  const locale = `${i18n.language}-u-ca-${region.calendar}`;
  const at = cursor || value || today();
  const month = useMemo(() => {
    const day = new Intl.DateTimeFormat(`en-u-ca-${region.calendar}-nu-latn`, { day: "numeric", timeZone: "UTC" });
    const n = (iso: string) => Number(day.formatToParts(new Date(`${iso}T00:00:00Z`)).find((p) => p.type === "day")!.value);
    const first = addDays(at, 1 - n(at));
    const days = [first];
    while (n(addDays(days.at(-1)!, 1)) !== 1) days.push(addDays(days.at(-1)!, 1));
    return days;
  }, [at]);
  if (region.calendar === "gregory") {
    return <input {...rest} type="date" className="field" value={value ?? ""} onChange={(e) => onChange(e.target.value)} />;
  }
  const f = (o: Intl.DateTimeFormatOptions) => (iso: string) => new Intl.DateTimeFormat(locale, { ...o, timeZone: "UTC" }).format(new Date(`${iso}T00:00:00Z`));
  const weekStart = i18n.language === "fa" ? 6 : 1;
  const lead = (new Date(`${month[0]}T00:00:00Z`).getUTCDay() - weekStart + 7) % 7;
  const move = (n: number) => setCursor(addDays(at, n));
  return (
    <Popover.Root open={open} onOpenChange={(o) => { setOpen(o); setCursor(""); }}>
      <Popover.Trigger asChild>
        <button type="button" {...rest} className="field flex items-center justify-between text-start">
          <span className={cn(!value && "text-faint")}>{value ? show(value) : t("Choose a date")}</span><CalendarDays className="size-4 text-soft" aria-hidden />
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content sideOffset={4} align="start" className="z-[60] w-72 rounded-[3px] border border-rule bg-sheet p-3 shadow-lg">
          <div className="mb-2 flex items-center justify-between">
            <Button kind="quiet" size="icon" aria-label={t("Previous month")} onClick={() => setCursor(addDays(month[0]!, -1))}><ChevronLeft className="rtl:rotate-180" /></Button>
            <span className="font-medium" aria-live="polite">{f({ month: "long", year: "numeric" })(month[0]!)}</span>
            <Button kind="quiet" size="icon" aria-label={t("Next month")} onClick={() => setCursor(addDays(month.at(-1)!, 1))}><ChevronRight className="rtl:rotate-180" /></Button>
          </div>
          <div className="grid grid-cols-7 text-center" role="group" onKeyDown={(e) => {
            const rtl = i18n.dir() === "rtl" ? -1 : 1;
            const step = { ArrowLeft: -rtl, ArrowRight: rtl, ArrowUp: -7, ArrowDown: 7 }[e.key];
            if (step) { e.preventDefault(); move(step); requestAnimationFrame(() => document.querySelector<HTMLElement>("[data-cursor=true]")?.focus()); }
          }}>
            {month.slice(0, 7).map((_, i) => <span key={i} className="cap py-1">{f({ weekday: "narrow" })(addDays("2024-01-07", weekStart + i))}</span>)}
            {Array.from({ length: lead }, (_, i) => <span key={`e${i}`} />)}
            {month.map((d) => (
              <button key={d} type="button" data-cursor={d === at} tabIndex={d === at ? 0 : -1} aria-label={f({ dateStyle: "full" })(d)} aria-pressed={d === value}
                onClick={() => { onChange(d); setOpen(false); }}
                className={cn("h-9 rounded-[2px] hover:bg-tint", d === today() && "font-semibold underline underline-offset-4", d === value && "bg-blue text-white hover:bg-blue")}>
                {f({ day: "numeric" })(d)}
              </button>
            ))}
          </div>
          {value && <Button kind="quiet" size="sm" className="mt-1" onClick={() => { onChange(""); setOpen(false); }}>{t("Clear value")}</Button>}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

type Choices = { value: string; label: string }[];
/** Search-as-you-type choice of a referenced record. */
export function RefInput({ table, filter, ...rest }: Omit<React.ComponentProps<typeof Combobox>, "options" | "onSearch" | "loading"> & { table: string; filter?: Record<string, string> }) {
  const [search, setSearch] = useState("");
  const remote = useOptions(table, useDebounced(search), filter);
  return <Combobox {...rest} options={remote.data ?? []} loading={remote.isFetching} onSearch={setSearch} />;
}
/** Choice from a list that is filtered while typing. Follows the ARIA combobox pattern. Works outside a workspace. */
export function Combobox({ value, onChange, label, options: all, onSearch, loading, ...rest }: Common & {
  value: string; onChange: (v: string) => void; label?: string; options: Choices; onSearch?: (term: string) => void; loading?: boolean;
}) {
  const { t } = useTranslation();
  const list = useId();
  const [term, change] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const setTerm = (v: string | null) => { change(v); onSearch?.(v ?? ""); };
  const shown = (!onSearch && term ? all.filter((o) => o.label.toLowerCase().includes(term.toLowerCase())) : all).slice(0, 60);
  const [picked, setPicked] = useState<{ value: string; label: string } | null>(null);
  const current = all.find((o) => o.value === value)?.label ?? (picked?.value === value ? picked.label : label) ?? "";
  const open = term !== null;
  const choose = (o?: { value: string; label: string }) => { if (o) { setPicked(o); onChange(o.value); } setTerm(null); };
  return (
    <span className="relative block">
      <input {...rest} className="field pe-9" role="combobox" aria-expanded={open} aria-controls={list} aria-autocomplete="list" autoComplete="off"
        aria-activedescendant={open && shown[active] ? `${list}-${active}` : undefined}
        value={term ?? (value ? current : "")} placeholder={t("Search or choose")}
        onFocus={(e) => { e.target.select(); }} onClick={() => { if (!open) { setTerm(""); setActive(0); } }}
        onChange={(e) => { setTerm(e.target.value); setActive(0); }} onBlur={() => setTerm(null)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); if (open) setActive(Math.min(active + 1, shown.length - 1)); else { setTerm(""); setActive(0); } }
          else if (e.key === "ArrowUp") { e.preventDefault(); setActive(Math.max(active - 1, 0)); }
          else if (e.key === "Enter" && open) { e.preventDefault(); choose(shown[active]); }
          else if (e.key === "Escape" && open) { e.preventDefault(); e.stopPropagation(); setTerm(null); }
        }} />
      {value && !open && <button type="button" aria-label={t("Clear value")} onClick={() => onChange("")} className="absolute end-1 top-1/2 grid size-8 -translate-y-1/2 place-items-center text-soft hover:text-ink"><X className="size-4" /></button>}
      {open && (
        <ul id={list} role="listbox" className="absolute z-[65] mt-1 max-h-60 w-full min-w-56 overflow-y-auto rounded-[3px] border border-rule bg-sheet py-1 shadow-lg">
          {shown.map((o, i) => (
            <li key={o.value} id={`${list}-${i}`} role="option" aria-selected={o.value === value} onMouseDown={(e) => { e.preventDefault(); choose(o); }} onMouseEnter={() => setActive(i)}
              className={cn("cursor-pointer px-3 py-2", i === active && "bg-tint", o.value === value && "font-medium")}>{o.label}</li>
          ))}
          {!shown.length && <li className="px-3 py-2 text-soft">{loading ? t("Loading") : t("Nothing matches")}</li>}
        </ul>
      )}
    </span>
  );
}

export function Input({ field, value, onChange, refLabel, options, ...rest }: Common & {
  field: FieldMeta; value: any; onChange: (v: any) => void; refLabel?: string; options?: { value: string; label: string }[];
}) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const text = value ?? "";
  if (options) return <Combobox {...rest} value={text} onChange={onChange} label={refLabel} options={options} />;
  if (field.kind === "ref") return <RefInput {...rest} table={field.ref!} value={text} onChange={onChange} label={refLabel} />;
  switch (field.kind) {
    case "boolean": return <input {...rest} type="checkbox" className="size-5 accent-blue" checked={!!value} onChange={(e) => onChange(e.target.checked)} />;
    case "longtext": return <textarea {...rest} className="field min-h-24" value={text} onChange={(e) => onChange(e.target.value)} />;
    case "date": return <DateInput {...rest} value={text} onChange={onChange} />;
    case "datetime": return <input {...rest} type="datetime-local" className="field" value={text ? utcToZoned(text, region.timezone) : ""} onChange={(e) => onChange(e.target.value ? zonedToUtc(e.target.value, region.timezone) : "")} />;
    case "enum": return <Select {...rest} value={text} onChange={(e) => onChange(e.target.value)} empty={field.required && value ? undefined : ""} options={(field.choices ?? []).map((c) => ({ value: c, label: t(words(c)) }))} />;
    case "currency": return <Select {...rest} value={text} onChange={(e) => onChange(e.target.value)} empty="" options={w.meta.currencies.map((c) => ({ value: c.code, label: c.code }))} />;
    case "unit": {
      const first = w.org.measurement_system === "imperial" ? "imperial" : "metric";
      const units = [...w.meta.units].sort((a, b) => Number(b.system === first) - Number(a.system === first));
      return <Select {...rest} value={text} onChange={(e) => onChange(e.target.value)} empty="" options={units.map((u) => ({ value: u.code, label: `${u.code} · ${t(u.name)}` }))} />;
    }
    case "tags": return <input {...rest} className="field" value={Array.isArray(value) ? value.join(", ") : text} onChange={(e) => onChange(e.target.value)} placeholder={t("Separate with commas")} />;
    default: return <input {...rest} className={cn("field", isNumeric(field.kind) && "num")} dir={isNumeric(field.kind) || field.kind === "email" ? "ltr" : "auto"} style={isNumeric(field.kind) ? { textAlign: "end" } : undefined}
      type={field.kind === "email" ? "email" : "text"} inputMode={field.kind === "integer" ? "numeric" : isNumeric(field.kind) ? "decimal" : undefined} value={text} onChange={(e) => onChange(e.target.value)} />;
  }
}
