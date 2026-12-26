import { beforeEach, describe, expect, it, vi } from "vitest";
import { applyMine, clearDevice, discard, enqueue, enqueueFile, onApplied, queueState, startQueue, synchronise } from "./offline";

type Reply = (op: any) => unknown;
let online = true, reply: Reply, sent: any[], uploads: number;
const ok: Reply = (op) => ({ outcome: "applied", record: { id: op.entity_id, version: (op.base_version ?? 0) + 1 } });
const base = { org_id: "o", project_id: "p", resource: "tasks", label: "Task" };
const add = (id: string, payload = {}) => enqueue({ ...base, action: "create", entity_id: id, payload });
const change = (id: string, payload: object, base_version = 1) => enqueue({ ...base, action: "update", entity_id: id, payload, base_version });
/** Runs until the queue stops moving: enqueue already starts a run, and a second call may join it. */
const settle = async () => { for (let i = 0; i < 3; i++) await synchronise(); };

beforeEach(async () => {
  online = true; reply = ok; sent = []; uploads = 0;
  vi.stubGlobal("fetch", async (url: string, init: any) => {
    if (!online) throw new TypeError("Failed to fetch");
    if (String(url).endsWith("/attachments")) { uploads++; return Response.json({}, { status: 201 }); }
    const [op] = JSON.parse(init.body).operations; sent.push(op);
    return Response.json({ results: [reply(op)] });
  });
  await startQueue("user-1"); await clearDevice(); await startQueue("user-1");
});

describe("offline queue", () => {
  it("keeps changes made without a connection and sends them once, in order", async () => {
    online = false;
    await add("a"); await change("a", { title: "x" }, 1); await settle();
    expect(queueState().ops).toHaveLength(2);
    expect(queueState().online).toBe(false);
    online = true; await settle();
    expect(sent.map((o) => o.action)).toEqual(["create", "update"]);
    expect(queueState().ops).toHaveLength(0);
  });
  it("retries with the same operation id, so the server can recognise a repeat", async () => {
    const real = fetch; const ids: string[] = [];
    vi.stubGlobal("fetch", async (u: string, i: any) => { ids.push(JSON.parse(i.body).operations[0].operation_id); if (ids.length === 1) throw new TypeError("reset after the server applied it"); return real(u, i); });
    await add("a"); await settle();
    expect(ids).toHaveLength(2);
    expect(ids[0]).toBe(ids[1]);
  });
  it("builds later changes on the version the server returned", async () => {
    online = false; await change("a", { title: "1" }, 4); await change("a", { title: "2" }, 4);
    online = true; await settle();
    expect(sent.map((o) => o.base_version)).toEqual([4, 5]);
  });
  it("holds a conflict and everything after it on that record, but not other records", async () => {
    online = false; await change("a", { title: "1" }); await change("a", { title: "2" }); await change("b", { title: "3" });
    reply = (op) => (op.entity_id === "a" ? { outcome: "conflict", error: { message: "changed" }, record: { id: "a", version: 9 } } : ok(op));
    online = true; await settle();
    expect(sent.map((o) => o.entity_id)).toEqual(["a", "b"]);
    expect(queueState().ops.map((o) => o.state)).toEqual(["conflict", "pending"]);
  });
  it("applies my version on top of the server's as a new operation", async () => {
    reply = () => ({ outcome: "conflict", record: { id: "a", version: 9 } });
    await change("a", { title: "mine" }); await settle();
    const first = queueState().ops[0]!; reply = ok;
    await applyMine(first); await settle();
    expect(sent.at(-1)).toMatchObject({ base_version: 9, payload: { title: "mine" } });
    expect(sent.at(-1).operation_id).not.toBe(first.operation_id);
    expect(queueState().ops).toHaveLength(0);
  });
  it("discards a change together with the later ones that depended on it", async () => {
    online = false; await add("a"); await change("a", {}); await add("b");
    await discard(queueState().ops[0]!);
    expect(queueState().ops.map((o) => o.entity_id)).toEqual(["b"]);
  });
  it("uploads photos only after their record exists on the server", async () => {
    reply = () => ({ outcome: "rejected", error: { message: "no" } });
    await add("a"); await enqueueFile({ org_id: "o", project_id: "p", entity_type: "tasks", entity_id: "a", name: "x.jpg", blob: new Blob(["x"]) }); await settle();
    expect(uploads).toBe(0);
    expect(queueState().ops[0]).toMatchObject({ state: "rejected", error: "no" });
  });
  it("tells the interface when a change is applied", async () => {
    const seen = vi.fn(); const stop = onApplied(seen);
    await add("a"); await settle(); stop();
    expect(seen).toHaveBeenCalledOnce();
  });
  it("never shows or sends one person's work as another", async () => {
    online = false; await add("a");
    await startQueue("user-2"); online = true; await settle();
    expect(queueState().ops).toHaveLength(0);
    expect(sent).toHaveLength(0);
    await startQueue("user-1"); await settle();
    expect(sent).toHaveLength(1);
  });
});

it("does not give up on work while the organization waits for two-step verification", async () => {
  const real = fetch; let locked = true;
  vi.stubGlobal("fetch", async (u: string, i: any) => (locked ? Response.json({ error: { code: "mfa_required", message: "x" } }, { status: 403 }) : real(u, i)));
  await add("a"); await settle();
  expect(queueState().ops.map((o) => o.state)).toEqual(["pending"]);
  locked = false; await settle();
  expect(queueState().ops).toHaveLength(0);
});
