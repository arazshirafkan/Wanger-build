import { Link } from "react-router";
import { useTranslation } from "react-i18next";
import { date, dateTime, fileSize, money, number, percent, quantity } from "@/lib/format";
import { words } from "@/lib/i18n";
import { recordUrl } from "@/lib/registers";
import { type FieldMeta, useWorkspace } from "@/lib/session";
import type { Rec } from "@/lib/api";
import { Status } from "./ui";

const EXTRA: Record<string, string> = { created_at: "datetime", updated_at: "datetime", created_by_id: "user" };
export const kindOf = (name: string, fields: FieldMeta[]) => fields.find((f) => f.name === name)?.kind ?? EXTRA[name] ?? "text";
export const NUMBERS = ["money", "quantity", "percent", "number", "integer"];

/** One stored value, shown for people. Currency comes from the record itself. */
export function Value({ name, record, fields, refs, link }: { name: string; record: Rec; fields: FieldMeta[]; refs: Record<string, string>; link?: boolean }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const v = record[name], f = fields.find((x) => x.name === name), kind = kindOf(name, fields);
  if (v === null || v === undefined || v === "" || (Array.isArray(v) && !v.length)) return <span className="text-faint">–</span>;
  if (name === "status") return <Status value={v} />;
  switch (kind) {
    case "money": return <bdi className="num">{money(v, record.currency)}</bdi>;
    case "quantity": return <bdi className="num">{quantity(v)}</bdi>;
    case "percent": return <bdi className="num">{percent(v, 1)}</bdi>;
    case "number": return <bdi className="num">{number(v, 6)}</bdi>;
    case "integer": return <bdi className="num">{name === "size_bytes" ? fileSize(v) : number(v)}</bdi>;
    case "date": return <span className="whitespace-nowrap">{date(v)}</span>;
    case "datetime": return <span className="whitespace-nowrap">{dateTime(v)}</span>;
    case "boolean": return <>{v ? t("Yes") : t("No")}</>;
    case "enum": return <>{t(words(String(v)))}</>;
    case "user": return <>{refs[v] ?? "–"}</>;
    case "tags": return <>{(v as string[]).join(", ")}</>;
    case "json": return <bdi className="num">{Object.entries(v).map(([k, x]) => `${k}=${typeof x === "object" ? JSON.stringify(x) : x}`).join(", ") || "–"}</bdi>;
    case "ref": {
      const label = refs[v] ?? t("Not visible to you"), target = w.meta.resources[f?.ref ?? ""];
      if (!link || !target || !refs[v]) return <bdi>{label}</bdi>;
      return <Link className="text-blue-2 underline-offset-2 hover:underline" to={recordUrl(w.orgUrl, w.projectId, target.name, v, target.scope)}><bdi>{label}</bdi></Link>;
    }
    default: return <bdi className="whitespace-pre-wrap [overflow-wrap:anywhere]">{String(v)}</bdi>;
  }
}
