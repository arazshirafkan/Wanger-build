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
