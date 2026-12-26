import { Download } from "lucide-react";
import { useTranslation } from "react-i18next";
import { ApiError, fetchFile, type Rec } from "@/lib/api";
import { i18next } from "@/lib/i18n";
import { errorText, Notice, toast } from "./ui";

/** Downloads through fetch, so that a refusal becomes a message instead of a page of JSON. */
export async function saveFile(path: string): Promise<void> {
  try {
    const { blob, name } = await fetchFile(path);
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
  } catch (e) { toast(errorText(e, (s) => String(i18next.t(s))), "bad"); }
}
/** Menu entries for the three table formats of an export endpoint. */
export function exportItems(path: string, t: (s: string) => string, prefix = "") {
  const url = `${path}${path.includes("?") ? "&" : "?"}language=${i18next.language}&format=`;
  return (["xlsx", "csv", "pdf"] as const).map((f) => ({ label: prefix + { xlsx: t("Excel workbook"), csv: "CSV", pdf: "PDF" }[f], icon: <Download />, onSelect: () => void saveFile(url + f) }));
}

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
  return <Notice tone="bad" className="mb-4">{errorText(error, t)}{Array.isArray(rows) && <ul className="mt-1 list-disc ps-5">{rows.slice(0, 10).map((r: Rec, i) => <li key={i}>{r.row && t("Row {{n}}", { n: r.row })} <bdi>{t(r.message)}</bdi></li>)}</ul>}</Notice>;
}
