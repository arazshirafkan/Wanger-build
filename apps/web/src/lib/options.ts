import { useQuery } from "@tanstack/react-query";
import { get, type Page, query, type Rec } from "./api";
import { useWorkspace } from "./session";

export interface Option { value: string; label: string }
const label = (r: Rec, title: string) => [...new Set([r.number ?? r.code ?? r.tag, r[title]])].filter(Boolean).join(" · ");

/** Pick-list entries for a referenced table. The first 200 are loaded; typing searches the server for the rest. */
export function useOptions(table: string | null, term = "", filter: Record<string, string> = {}) {
  const w = useWorkspace();
  const res = table ? w.meta.resources[table] : undefined;
  const allowed = table === "users" || (!!res && w.can(`${res.area}.read`));
  return useQuery<Option[]>({
    queryKey: ["options", w.orgId, res?.scope === "org" ? null : w.projectId, table, term, filter],
    enabled: !!table && allowed, staleTime: 60_000,
    placeholderData: (old) => old,
    queryFn: async () => {
      if (table === "users") {
        if (!w.projectId) return (await get<Rec[]>(`${w.orgPath}/members`)).filter((m) => m.is_active).map((m) => ({ value: m.user_id, label: m.name }));
        return (await get<Rec[]>(`${w.path}/team`)).map((m) => ({ value: m.user_id, label: m.name }));
      }
      const base = res!.scope === "org" ? w.orgPath : w.path;
      const page = await get<Page>(`${base}/${table}${query({ page_size: 200, q: term, ...filter })}`);
      return page.items.map((r) => ({ value: r.id, label: label(r, res!.title) }));
    },
  });
}
export const useCan = (table: string) => {
  const w = useWorkspace();
  const res = w.meta.resources[table];
  return { read: !!res && w.can(`${res.area}.read`), write: !!res && w.can(res.write) };
};
