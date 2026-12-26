import { expect, test } from "@playwright/test";
import { api, day, fill, sample, signIn } from "./helpers";

test("site work survives a lost connection, and conflicts are decided by a person", async ({ page, context }) => {
  const { email, path } = sample(), id = path.split("/p/")[1], base = `/orgs/${path.split("/")[2]}/projects/${id}`;
  await signIn(page, email);
  const title = `Check formwork ${Date.now()}`;
  const { record } = await api(page, "POST", `${base}/tasks`, { title });
  // Opened once while online: the application and these records are now on the device.
  for (const p of ["/r/tasks", `/r/tasks/${record.id}`, "/r/site_observations", "/site", "/sync"]) { await page.goto(path + p); await page.waitForLoadState("networkidle"); }
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.waitForTimeout(1500); // the device copy is written with a short delay

  await context.setOffline(true);
  await page.goto(`${path}/r/site_observations?new=1`); // a cold start without a connection
  const form = page.getByRole("dialog"), note = `Loose guard rail ${Date.now()}`;
  await fill(form, "Title", note);
  await form.getByRole("button", { name: "Create", exact: true }).click();
  await expect(page.getByText("Saved on this device").first()).toBeVisible();

  await page.goto(`${path}/r/tasks/${record.id}`);
  await page.getByRole("button", { name: "Edit" }).first().click();
  await fill(page.getByRole("dialog"), "Due date", day(3));
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Saved on this device").first()).toBeVisible();

  // Meanwhile someone else changes the same task.
  const other = await context.browser()!.newContext(), office = await other.newPage();
  await signIn(office, email);
  await api(office, "PATCH", `${base}/tasks/${record.id}`, { version: record.version, due_date: day(9) });

  await context.setOffline(false);
  await page.goto(`${path}/sync`);
  await expect(page.getByRole("button", { name: "Apply my change" })).toBeVisible();
  const kept = await api(office, "GET", `${base}/site_observations?page_size=100`);
  expect(kept.items.filter((o: any) => o.title === note)).toHaveLength(1); // sent once
  expect((await api(office, "GET", `${base}/tasks/${record.id}`)).record.due_date).toBe(day(9)); // nothing overwritten silently

  await page.getByRole("button", { name: "Apply my change" }).click();
  await expect(page.getByText("Everything is on the server")).toBeVisible();
  expect((await api(office, "GET", `${base}/tasks/${record.id}`)).record.due_date).toBe(day(3));
});

/** A project page that is ready to work without a connection, and the address of the project in the API. */
async function onDevice(page: import("@playwright/test").Page) {
  const { email, path } = sample(), base = `/orgs/${path.split("/")[2]}/projects/${path.split("/p/")[1]}`;
  await signIn(page, email);
  for (const p of ["/r/site_observations", "/sync"]) { await page.goto(path + p); await page.waitForLoadState("networkidle"); }
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.waitForTimeout(1500);
  return { path, base };
}
async function note(page: import("@playwright/test").Page, path: string, title: string) {
  await page.goto(`${path}/r/site_observations?new=1`);
  const form = page.getByRole("dialog");
  await fill(form, "Title", title);
  await form.getByRole("button", { name: "Create", exact: true }).click();
  await expect(page.getByText("Saved on this device").first()).toBeVisible();
}

test("a lost answer and a reload in the middle of sending never create a record twice", async ({ page, context }) => {
  const { path, base } = await onDevice(page), stamp = Date.now(), titles = [1, 2, 3, 4].map((n) => `Batch ${stamp} no ${n}`);
  await context.setOffline(true);
  for (const x of titles) await note(page, path, x);
  // The server receives and applies every operation, but its first two answers never arrive.
  let lost = 0;
  await context.route("**/sync", async (r) => { if (r.request().method() !== "POST") return r.fallback(); const answer = await r.fetch(); if (lost++ < 2) return r.abort("connectionreset"); await new Promise((f) => setTimeout(f, 400)); return r.fulfill({ response: answer }).catch(() => undefined); });
  await context.setOffline(false);
  for (let i = 0; i < 4; i++) { await page.goto(`${path}/sync`); await page.waitForTimeout(500); } // reloads while requests are under way
  await expect(page.getByText("Everything is on the server")).toBeVisible({ timeout: 30_000 });
  expect(lost).toBeGreaterThan(titles.length); // some operations really were sent more than once
  const { items } = await api(page, "GET", `${base}/site_observations?page_size=200`);
  expect(items.map((o: any) => o.title).filter((x: string) => titles.includes(x)).sort()).toEqual(titles);
});

test("a photo taken without a connection arrives with its record", async ({ page, context }) => {
  const { path, base } = await onDevice(page), title = `With photo ${Date.now()}`;
  await context.setOffline(true);
  await note(page, path, title);
  await page.goto(`${path}/r/site_observations`);
  // The photo is attached to a record that the server does not know yet.
  const id = await page.evaluate(async (label) => {
    const open = await new Promise<IDBDatabase>((ok, no) => { const r = indexedDB.open("wanger-build"); r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); });
    const all = await new Promise<any[]>((ok) => { const r = open.transaction("ops").objectStore("ops").getAll(); r.onsuccess = () => ok(r.result); });
    const op = all.find((o) => JSON.stringify(o.payload).includes(label));
    const canvas = document.createElement("canvas"); canvas.width = canvas.height = 40; canvas.getContext("2d")!.fillRect(0, 0, 20, 40);
    const blob = await new Promise<Blob>((ok) => canvas.toBlob((b) => ok(b!), "image/png"));
    await new Promise((ok) => { const t = open.transaction("files", "readwrite"); t.objectStore("files").put({ id: crypto.randomUUID(), user_id: op.user_id, org_id: op.org_id, project_id: op.project_id, entity_type: "site_observations", entity_id: op.entity_id, name: "rail.png", blob, queued_at: new Date().toISOString(), state: "pending" }); t.oncomplete = ok; });
    return op.entity_id as string;
  }, title);
  await context.setOffline(false);
  await page.goto(`${path}/sync`);
  await expect(page.getByText("Everything is on the server")).toBeVisible({ timeout: 30_000 });
  const files = await api(page, "GET", `${base}/attachments?entity_type=site_observations&entity_id=${id}`);
  expect(files.map((f: any) => f.file_name)).toEqual(["rail.png"]);
});
