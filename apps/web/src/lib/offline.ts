/**
 * Offline work queue.
 *
 * Every change made without a connection becomes an operation with an id created on the device. The same id is sent
 * on every retry, so the server applies it once. An operation leaves the queue only when the server answers
 * "applied"; conflicts and rejections stay until a person decides. See docs/OFFLINE_SYNCHRONIZATION.md.
 */
import { type DBSchema, type IDBPDatabase, openDB } from "idb";
import { useSyncExternalStore } from "react";
import { api, ApiError, NetworkError, type Rec } from "./api";

export interface QueuedOp {
  seq?: number; operation_id: string; user_id: string; org_id: string; project_id: string;
  resource: string; action: "create" | "update" | "transition"; entity_id: string; payload: Rec;
  transition?: string; base_version: number | null; queued_at: string; label: string;
  state: "pending" | "conflict" | "rejected"; error?: string; server?: Rec | null;
}
export interface QueuedFile {
  id: string; user_id: string; org_id: string; project_id: string; entity_type: string; entity_id: string;
  name: string; blob: Blob; queued_at: string; state: "pending" | "rejected"; error?: string;
}
interface Schema extends DBSchema {
  ops: { key: number; value: QueuedOp }; files: { key: string; value: QueuedFile }; cache: { key: string; value: unknown };
}

let opening: Promise<IDBPDatabase<Schema>> | null = null;
export const database = () => (opening ??= openDB<Schema>("wanger-build", 1, {
  upgrade(d) {
    d.createObjectStore("ops", { keyPath: "seq", autoIncrement: true });
    d.createObjectStore("files", { keyPath: "id" });
    d.createObjectStore("cache");
  },
}));

export interface QueueState { ops: QueuedOp[]; files: QueuedFile[]; syncing: boolean; online: boolean; ready: boolean; lastSync: string | null }
let state: QueueState = { ops: [], files: [], syncing: false, online: navigator.onLine, ready: false, lastSync: null };
const subscribers = new Set<() => void>();
const applied = new Set<(op: QueuedOp) => void>();
let user: string | null = null;

function set(next: Partial<QueueState>) { state = { ...state, ...next }; subscribers.forEach((fn) => fn()); }
async function reload() {
  const d = await database();
  const mine = <T extends { user_id: string }>(rows: T[]) => rows.filter((r) => r.user_id === user);
  set({ ops: mine(await d.getAll("ops")), files: mine(await d.getAll("files")), ready: true });
}
export const queueState = () => state;
export function useQueue(): QueueState {
  return useSyncExternalStore((fn) => { subscribers.add(fn); return () => { subscribers.delete(fn); }; }, queueState);
}
export const onApplied = (fn: (op: QueuedOp) => void) => { applied.add(fn); return () => { applied.delete(fn); }; };

export async function startQueue(userId: string) { user = userId; await reload(); void synchronise(); }

/** Signing out removes cached business data and this person's queue from a possibly shared device. */
export async function clearDevice() {
  const d = await database();
  await d.clear("cache");
  for (const op of state.ops) await d.delete("ops", op.seq!);
  for (const f of state.files) await d.delete("files", f.id);
  user = null;
  set({ ops: [], files: [] });
}

type NewOp = Pick<QueuedOp, "org_id" | "project_id" | "resource" | "action" | "entity_id" | "payload" | "label"> &
  { transition?: string; base_version?: number | null };
export async function enqueue(op: NewOp): Promise<void> {
  if (!user) throw new Error("Sign in first");
  await (await database()).add("ops", {
    ...op, base_version: op.base_version ?? null, operation_id: crypto.randomUUID(), user_id: user,
    queued_at: new Date().toISOString(), state: "pending",
  });
  await reload();
  void synchronise();
}
export async function enqueueFile(f: Pick<QueuedFile, "org_id" | "project_id" | "entity_type" | "entity_id" | "name" | "blob">) {
  if (!user) throw new Error("Sign in first");
  await (await database()).put("files", { ...f, id: crypto.randomUUID(), user_id: user, queued_at: new Date().toISOString(), state: "pending" });
  await reload();
  void synchronise();
}

/** Discard my change and keep what the server has. Later changes to the same record depended on it, so they go too. */
export async function discard(op: QueuedOp) {
  const d = await database();
  for (const o of state.ops) if (o.entity_id === op.entity_id && o.seq! >= op.seq!) await d.delete("ops", o.seq!);
  if (op.action === "create") for (const f of state.files) if (f.entity_id === op.entity_id) await d.delete("files", f.id);
  await reload();
}
/** Send my change again on top of the version the server showed us. A new decision, therefore a new operation id. */
export async function applyMine(op: QueuedOp) {
  await (await database()).put("ops", {
    ...op, operation_id: crypto.randomUUID(), state: "pending", error: undefined,
    base_version: op.server?.version ?? op.base_version, server: undefined,
  });
  await reload();
  void synchronise();
}
export async function retryFile(f: QueuedFile) {
  await (await database()).put("files", { ...f, state: "pending", error: undefined });
  await reload();
  void synchronise();
}
export async function discardFile(id: string) { await (await database()).delete("files", id); await reload(); }

let timer: ReturnType<typeof setTimeout> | undefined;
let delay = 2000;
let running: Promise<void> | null = null;

export function synchronise(): Promise<void> {
  // One tab at a time; a second tab would only repeat the work.
  const work = () => (navigator.locks ? navigator.locks.request("wanger-sync", { ifAvailable: true }, (l) => (l ? drain() : undefined)) : drain());
  return (running ??= Promise.resolve(work()).then(() => undefined).finally(() => { running = null; }));
}

async function drain(): Promise<void> {
  clearTimeout(timer);
  if (!user || !(state.ops.some((o) => o.state === "pending") || state.files.some((f) => f.state === "pending"))) return;
  set({ syncing: true });
  try {
    const d = await database();
    const blocked = new Set<string>();
    for (;;) {
      const op = state.ops.find((o) => {
        if (o.state !== "pending") blocked.add(o.entity_id); // later changes wait for the decision
        return o.state === "pending" && !blocked.has(o.entity_id);
      });
      if (!op) break;
      const body = {
        operation_id: op.operation_id, resource: op.resource, action: op.action, entity_id: op.entity_id, payload: op.payload,
        transition: op.transition ?? null, base_version: op.base_version, queued_at: op.queued_at,
      };
      const { results: [r] } = await api("POST", `/orgs/${op.org_id}/projects/${op.project_id}/sync`, { operations: [body] })
        .catch((e) => { // Losing access to the project needs a person. A missing second factor or a server problem does not.
          if (e instanceof ApiError && e.code !== "mfa_required" && [403, 404, 422].includes(e.status)) return { results: [{ outcome: "rejected", error: { message: e.message } }] };
          throw e;
        });
      if (r.outcome === "applied") {
        // One transaction: if the page closes here, either both happen or the operation is sent again and recognised.
        const tx = d.transaction("ops", "readwrite");
        void tx.store.delete(op.seq!);
        for (const later of state.ops) {
          if (later.entity_id === op.entity_id && later.seq! > op.seq!) void tx.store.put({ ...later, base_version: r.record.version });
        }
        await tx.done;
        applied.forEach((fn) => fn(op));
      } else {
        await d.put("ops", { ...op, state: r.outcome, error: r.error?.message, server: r.record ?? null });
        blocked.add(op.entity_id);
      }
      await reload();
    }
    for (const f of state.files.filter((x) => x.state === "pending")) {
      if (state.ops.some((o) => o.entity_id === f.entity_id && o.action === "create")) continue; // its record is not there yet
      const form = new FormData();
      form.set("id", f.id); form.set("entity_type", f.entity_type); form.set("entity_id", f.entity_id);
      form.set("file", f.blob, f.name);
      try {
        await api("POST", `/orgs/${f.org_id}/projects/${f.project_id}/attachments`, form);
        await d.delete("files", f.id);
      } catch (e) {
        if (!(e instanceof ApiError) || e.status === 401 || e.code === "mfa_required" || e.status === 429 || e.status >= 500) throw e;
        await d.put("files", { ...f, state: "rejected", error: e.message });
      }
      await reload();
    }
    delay = 2000;
    set({ lastSync: new Date().toISOString(), online: true });
  } catch (e) {
    if (e instanceof NetworkError) set({ online: false });
    delay = Math.min(delay * 2, 120_000);
    timer = setTimeout(() => void synchronise(), delay);
  } finally {
    set({ syncing: false });
  }
}

if (typeof window !== "undefined") {
  window.addEventListener("online", () => { set({ online: true }); delay = 2000; void synchronise(); });
  window.addEventListener("offline", () => set({ online: false }));
}
