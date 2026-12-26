import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { get, type Rec } from "@/lib/api";
import { money, number, quantity } from "@/lib/format";
import { useWorkspace } from "@/lib/session";
import { cn, Failed, Loading, Status } from "./ui";

export function BidComparison({ rfqId }: { rfqId: string }) {
  const { t } = useTranslation();
  const w = useWorkspace();
  const q = useQuery<Rec>({ queryKey: ["bids", rfqId], queryFn: () => get(`${w.path}/rfqs/${rfqId}/comparison`) });
  if (!q.data) return q.error ? <Failed error={q.error} /> : <Loading rows={4} />;
  const { bids, lines, currency, lowest_complete } = q.data;
  if (!bids.length) return <p className="px-5 py-6 text-soft">{t("No quotations have been recorded for this request yet.")}</p>;
  const low = (id: string) => { const v = bids.map((b: Rec) => b.cells[id]).filter(Boolean).map(Number); return Math.min(...v); };
  return (
    <div className="px-5 py-4">
      <p className="mb-3 text-soft">{t("All prices are shown in {{currency}} at the rate recorded for the quotation date. The lowest price per line is bold. Price is one factor: check lead time, completeness and past performance before awarding.", { currency })}</p>
      <div className="overflow-x-auto"><table className="w-full">
        <thead><tr className="border-b border-ink align-bottom"><th scope="col" className="cap py-2 text-start">{t("Item")}</th>{bids.map((b: Rec) => (
          <th key={b.id} scope="col" className="px-3 py-2 text-end font-normal"><Link className="font-medium text-blue-2 hover:underline" to={`${w.url}/r/quotations/${b.id}`}><bdi>{b.supplier}</bdi></Link><span className="mt-1 block"><Status value={b.status} /></span></th>
        ))}</tr></thead>
        <tbody>
          {lines.map((l: Rec) => <tr key={l.id} className="border-b"><th scope="row" className="py-2 text-start font-normal"><bdi>{l.description}</bdi><span className="block text-[13px] text-soft"><bdi className="num">{quantity(l.quantity)} {l.unit}</bdi></span></th>
            {bids.map((b: Rec) => <td key={b.id} className={cn("num px-3 text-end", b.cells[l.id] && Number(b.cells[l.id]) === low(l.id) && "font-semibold")}>{b.cells[l.id] ? money(b.cells[l.id]) : <span className="text-warn">{t("Not quoted")}</span>}</td>)}</tr>)}
          <tr className="border-b border-ink bg-ground"><th scope="row" className="px-1 py-2 text-start">{t("Total {{currency}}", { currency })}</th>{bids.map((b: Rec) => <td key={b.id} className="num px-3 text-end font-semibold">{money(b.total)}{b.id === lowest_complete && <span className="block text-[13px] font-normal text-good">{t("Lowest complete offer")}</span>}</td>)}</tr>
          <tr className="border-b"><th scope="row" className="py-2 text-start font-normal">{t("Lead time")}</th>{bids.map((b: Rec) => <td key={b.id} className="px-3 text-end">{b.lead_time_days == null ? "–" : t("{{n}} days", { n: number(b.lead_time_days) })}</td>)}</tr>
          <tr><th scope="row" className="py-2 text-start font-normal">{t("Notes")}</th>{bids.map((b: Rec) => <td key={b.id} className="px-3 text-end text-[13px] text-warn">{[!b.complete && t("Incomplete offer"), b.expired && t("Validity has ended")].filter(Boolean).join(", ") || <span className="text-soft">–</span>}</td>)}</tr>
        </tbody>
      </table></div>
    </div>
  );
}
