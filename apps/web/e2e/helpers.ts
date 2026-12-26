import { expect, type Locator, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

export const sample = () => JSON.parse(readFileSync("e2e/.sample.json", "utf8")) as { email: string; path: string };
export const PASSWORD = "demo-password-only";
export const day = (n: number) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);

export async function api(page: Page, method: string, path: string, data?: unknown) {
  const r = await page.request.fetch(`/api/v1${path}`, { method, data, headers: { "X-Wanger-Client": "web" } });
  expect(r.ok(), `${method} ${path}: ${r.status()} ${await r.text()}`).toBeTruthy();
  return r.json().catch(() => null);
}
export async function signIn(page: Page, email: string, password = PASSWORD) {
  await page.goto("/login");
  await page.getByLabel("E-mail address").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).not.toHaveURL(/login/);
}
/** Fills a labelled control the way a person would, whatever kind it is. */
export async function fill(scope: Locator, label: string, value: string | boolean, nth = 0) {
  const field = scope.getByLabel(new RegExp(`^${label.replace(/[()]/g, "\\$&")}( ?\\*)?$`)).nth(nth);
  const kind = await field.evaluate((e) => (e.tagName === "SELECT" ? "select" : e.getAttribute("role") ?? (e as HTMLInputElement).type));
  if (kind === "select") return void (await field.selectOption({ label: value as string }));
  if (kind === "checkbox") return field.setChecked(value as boolean);
  if (kind !== "combobox") return field.fill(value as string);
  await field.click();
  await field.fill(value as string);
  await scope.page().getByRole("option", { name: value as string }).first().click();
}
type Values = Record<string, string | boolean>;
/** Creates a record through its form and returns the address it opens at. */
export async function create(page: Page, project: string, resource: string, values: Values, rows: Values[] = []) {
  await page.goto(`${project}/r/${resource}?new=1`);
  const form = page.getByRole("dialog");
  for (const [k, v] of Object.entries(values)) await fill(form, k, v);
  for (const [i, row] of rows.entries()) {
    await form.getByRole("button", { name: "Add row" }).first().click();
    const box = form.getByRole("group").locator("div.grid", { has: page.getByRole("button", { name: `Remove row ${i + 1}` }) });
    for (const [k, v] of Object.entries(row)) await fill(box, k, v);
  }
  await form.getByRole("button", { name: "Create", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/${resource}/[0-9a-f-]{36}`));
  if (resource !== "estimates") await expect(page.getByRole("dialog").getByRole("tab", { name: "Details" })).toBeVisible();
}
/** Takes workflow steps on the open record; each one is confirmed in its dialog. */
export async function step(page: Page, name: string, to: string, values: Values = {}) {
  await page.getByRole("button", { name, exact: true }).first().click();
  const dialog = page.getByRole("dialog").last();
  for (const [k, v] of Object.entries(values)) await fill(dialog, k, v);
  await dialog.getByRole("button", { name, exact: true }).click();
  await expect(page.getByText(`Status changed to ${to}`).last()).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Go back" })).toBeHidden();
}
