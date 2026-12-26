import { QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import type { Persister } from "@tanstack/react-query-persist-client";
import { createContext, type ReactNode, useContext, useEffect, useMemo } from "react";
import { useParams } from "react-router";
import { ApiError, get, NetworkError, onSignedOut, post, type Rec } from "./api";
import { region } from "./format";
import { setLanguage } from "./i18n";
import { clearDevice, database, startQueue } from "./offline";

export const client = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000, gcTime: 7 * 864e5, networkMode: "always",
      retry: (n, e) => n < 2 && !(e instanceof ApiError) && !(e instanceof NetworkError),
    },
    mutations: { networkMode: "always" },
  },
});
/** Only what site work needs offline is kept on the device: who I am, form rules, pick lists and site registers. */
export const persistable = (key: readonly unknown[]) => ["me", "org", "meta", "access", "project", "options", "offline-list", "open-orders"].includes(String(key[0]));
export const persister: Persister = {
  persistClient: async (c) => { await (await database()).put("cache", c, "queries"); },
  restoreClient: async () => (await (await database()).get("cache", "queries")) as any,
  removeClient: async () => { await (await database()).delete("cache", "queries"); },
};

export interface Me { user: Rec; organizations: { id: string; name: string; role: string; role_name: string }[] }
export const useMe = () => useQuery<Me | null>({
  queryKey: ["me"],
  queryFn: () => get<Me>("/auth/me").catch((e) => { if (e instanceof ApiError && e.status === 401) return null; throw e; }),
});

export function SessionEffects() {
  const { data } = useMe();
  const qc = useQueryClient();
  const id = data?.user.id as string | undefined;
  useEffect(() => { if (id) void startQueue(id); }, [id]);
  useEffect(() => { if (data?.user.locale) setLanguage(data.user.locale); }, [data?.user.locale]);
  useEffect(() => onSignedOut(() => qc.setQueryData(["me"], null)), [qc]);
  return null;
}
export async function signOut() {
  await post("/auth/logout").catch(() => undefined);
  await clearDevice();
  client.clear();
  location.assign("/login");
}

export interface FieldMeta {
  name: string; kind: string; readonly: boolean; required: boolean; choices: string[] | null; ref: string | null;
  min: string | null; max: string | null; max_length: number | null; decimals: number | null; default: any;
}
export interface TransitionMeta { to: string; from: string[]; permission: string; fields: Record<string, boolean>; tone: string }
export interface ResourceMeta {
  name: string; label: string; area: string; scope: "org" | "project"; title: string; operations: string[]; offline: boolean; write: string;
  editable_states: string[] | null; fields: FieldMeta[]; lines: Record<string, FieldMeta[]>; transitions: Record<string, TransitionMeta>;
}
export interface Meta {
  resources: Record<string, ResourceMeta>; permission_areas: Record<string, string[]>;
  currencies: { code: string; decimals: number }[]; units: { code: string; name: string; dimension: string; system: string }[];
}

interface Workspace {
  orgId: string; projectId: string | null; org: Rec; project: Rec | null; meta: Meta; can: (permission: string) => boolean;
  /** API path inside the open organization or project. */
  orgPath: string; path: string;
  /** Browser path inside the open organization or project. */
  orgUrl: string; url: string;
}
const Context = createContext<Workspace | null>(null);
export function useWorkspace(): Workspace {
  const value = useContext(Context);
  if (!value) throw new Error("useWorkspace needs an open organization");
  return value;
}

export function WorkspaceProvider({ children, fallback, failed }: { children: ReactNode; fallback: ReactNode; failed: (e: Error) => ReactNode }) {
  const { orgId = "", projectId = null } = useParams();
  const org = useQuery<Rec>({ queryKey: ["org", orgId], queryFn: () => get(`/orgs/${orgId}`) });
  const meta = useQuery<Meta>({ queryKey: ["meta", orgId], queryFn: () => get(`/orgs/${orgId}/meta`), staleTime: 36e5 });
  const project = useQuery({ queryKey: ["project", orgId, projectId], queryFn: () => get(`/orgs/${orgId}/projects/${projectId}`), enabled: !!projectId });
  const access = useQuery({ queryKey: ["access", orgId, projectId], queryFn: () => get(`/orgs/${orgId}/projects/${projectId}/access`), enabled: !!projectId });
  const ready = org.data && meta.data && (!projectId || (project.data && access.data));
  const value = useMemo<Workspace | null>(() => {
    if (!ready || !org.data || !meta.data) return null;
    const p = projectId ? project.data!.record : null;
    // Set during render so children format their first frame with the right region.
    Object.assign(region, {
      timezone: p?.timezone || org.data.timezone, calendar: org.data.calendar, date_format: org.data.date_format,
      number_locale: org.data.number_locale, quantity_decimals: org.data.quantity_decimals,
    });
    const permissions = new Set<string>(projectId ? access.data.permissions : org.data.permissions);
    const orgPath = `/orgs/${orgId}`, orgUrl = `/o/${orgId}`;
    return {
      orgId, projectId, org: org.data, project: p, meta: meta.data, can: (x) => permissions.has(x), orgPath, orgUrl,
      path: projectId ? `${orgPath}/projects/${projectId}` : orgPath, url: projectId ? `${orgUrl}/p/${projectId}` : orgUrl,
    };
  }, [ready, org.data, meta.data, project.data, access.data, orgId, projectId]);
  const error = [org, meta, project, access].find((q) => q.error && !q.data)?.error;
  if (error) return failed(error);
  return value ? <Context.Provider value={value}>{children}</Context.Provider> : fallback;
}
/** For tests. */
export const WorkspaceContext = Context;
