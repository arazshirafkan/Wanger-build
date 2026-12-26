import { useTranslation } from "react-i18next";
import { ApiError, type Rec } from "@/lib/api";
import { errorText, Notice } from "./ui";

/** Saves a header-only CSV so that people start from the column names the import accepts. */
export function saveTemplate(name: string, columns: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([`${columns}\n`], { type: "text/csv" }));
  a.download = name; a.click(); URL.revokeObjectURL(a.href);
}
/** Why an import or another action was refused, with the row numbers of the file. */
export function Refusal({ error }: { error: unknown }) {
  const { t } = useTranslation();
  const rows = error instanceof ApiError ? (error.details as any)?.rows ?? error.details : null;
  return <Notice tone="bad" className="mb-4">{errorText(error, t)}{Array.isArray(rows) && <ul className="mt-1 list-disc ps-5">{rows.slice(0, 10).map((r: Rec, i) => <li key={i}>{r.row && t("Row {{n}}", { n: r.row })} <bdi>{r.message}</bdi></li>)}</ul>}</Notice>;
}
