/** Bar charts on one axis with a table behind every one of them. Colours: 1 plan, 2 commitment, 3 spent (fixed order). */
import { BarChart } from "echarts/charts";
import { AriaComponent, GridComponent, LegendComponent, TooltipComponent } from "echarts/components";
import { init, use as register } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button, Panel } from "./ui";

register([BarChart, GridComponent, LegendComponent, TooltipComponent, AriaComponent, CanvasRenderer]);
export const SERIES = ["#1f5f99", "#c26a12", "#7a5aa8"];

export default function Bars({ title, labels, series, format, horizontal, note }: {
  title: string; labels: string[]; series: { name: string; values: (string | number | null)[] }[]; format: (v: any, axis?: boolean) => string; horizontal?: boolean; note?: string;
}) {
  const { t, i18n } = useTranslation();
  const box = useRef<HTMLDivElement>(null);
  const [table, setTable] = useState(false);
  const height = horizontal ? Math.max(180, labels.length * (series.length * 14 + 18) + 70) : 280;
  const key = JSON.stringify([labels, series]); // rebuild only when the data changes, not on every render
  useEffect(() => {
    if (table || !box.current) return;
    const rtl = i18n.dir() === "rtl", font = getComputedStyle(document.body).fontFamily;
    const chart = init(box.current);
    const category = { type: "category" as const, data: labels, inverse: horizontal || rtl, position: horizontal && rtl ? "right" as const : undefined, axisTick: { show: false }, axisLine: { lineStyle: { color: "#9ba09f" } }, axisLabel: { color: "#1b1d1f", fontFamily: font, width: horizontal ? 130 : undefined, overflow: "truncate" as const } };
    const value = { type: "value" as const, inverse: horizontal && rtl, position: !horizontal && rtl ? "right" as const : undefined, splitNumber: 4, axisLabel: { color: "#565b5f", fontFamily: font, formatter: (v: number) => format(v, true) }, splitLine: { lineStyle: { color: "#e4e5e2" } } };
    chart.setOption({
      animationDuration: matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 400, aria: { enabled: true },
      textStyle: { fontFamily: font }, color: SERIES,
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: any) => format(v), textStyle: { color: "#1b1d1f" }, extraCssText: rtl ? "direction:rtl;text-align:right" : "" },
      legend: series.length > 1 ? { top: 0, [rtl ? "right" : "left"]: 0, itemWidth: 12, itemHeight: 12, textStyle: { color: "#1b1d1f" } } : undefined,
      grid: { left: 8, right: 16, top: series.length > 1 ? 36 : 12, bottom: 4, containLabel: true },
      xAxis: horizontal ? value : category, yAxis: horizontal ? category : value,
      series: series.map((s) => ({ name: s.name, type: "bar" as const, data: s.values.map((v) => (v === null ? null : Number(v))), barMaxWidth: horizontal ? 12 : 26, barGap: "18%", itemStyle: { borderRadius: horizontal ? (rtl ? [3, 0, 0, 3] : [0, 3, 3, 0]) : [3, 3, 0, 0] } })),
    });
    const watch = new ResizeObserver(() => chart.resize());
    watch.observe(box.current);
    return () => { watch.disconnect(); chart.dispose(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, horizontal, table, i18n.language]);
  return (
    <Panel title={title} action={<Button kind="quiet" size="sm" aria-pressed={table} onClick={() => setTable(!table)}>{table ? t("Show chart") : t("Show table")}</Button>}>
      <div className="p-4">
        {table ? (
          <div className="overflow-x-auto"><table className="w-full"><thead><tr><th className="cap border-b border-ink py-1.5 text-start">{t("Item")}</th>{series.map((s) => <th key={s.name} className="cap border-b border-ink px-2 text-end">{s.name}</th>)}</tr></thead>
            <tbody>{labels.map((l, i) => <tr key={i} className="border-b"><th scope="row" className="py-1.5 text-start font-normal"><bdi>{l}</bdi></th>{series.map((s) => <td key={s.name} className="num px-2 text-end">{format(s.values[i])}</td>)}</tr>)}</tbody></table></div>
        ) : <div ref={box} style={{ height }} role="img" aria-label={title} />}
        {note && <p className="mt-3 text-[13px] text-soft">{note}</p>}
      </div>
    </Panel>
  );
}
