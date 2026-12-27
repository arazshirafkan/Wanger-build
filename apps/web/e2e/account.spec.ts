import { createHmac } from "node:crypto";
import { readFileSync } from "node:fs";
import { expect, type Page, test } from "@playwright/test";
import { api, sample, signIn } from "./helpers";

/** The code an authenticator app would show (RFC 6238), `ahead` periods from now. */
function totp(secret: string, ahead = 0): string {
  const bits = [...secret.replace(/\s/g, "")].map((c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0")).join("");
  const key = Buffer.from(bits.match(/.{8}/g)!.map((b) => parseInt(b, 2)));
  const step = Buffer.alloc(8); step.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000) + ahead));
  const mac = createHmac("sha1", key).update(step).digest(), at = mac[19]! & 15;
  return String((mac.readUInt32BE(at) & 0x7fffffff) % 1e6).padStart(6, "0");
}
async function password(page: Page, email: string, secret: string) {
  await page.goto("/login");
  await page.getByLabel("E-mail address").fill(email);
  await page.getByLabel("Password").fill(secret);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("two-step verification: set-up, sign-in, recovery code, removal", async ({ page, browser }) => {
  const email = `mfa-${Date.now()}@example.com`, secret = "quarry-lantern-72";
  await api(page, "POST", "/auth/register", { email, password: secret, name: "Kim" });
  await page.goto("/account");
  await page.getByRole("button", { name: "Turn on" }).click();
  const d = page.getByRole("dialog");
  await d.getByLabel("Current password").fill(secret);
  await d.getByRole("button", { name: "Continue" }).click();
  await expect(d.getByRole("img", { name: "QR code for the authenticator app" })).toBeVisible();
  const key = await d.getByLabel("Set-up key").inputValue();
  await d.getByLabel("Code from the app").fill("000000");
  await d.getByRole("button", { name: "Continue" }).click();
  await expect(d.getByText("That code is not correct or was already used")).toBeVisible();
  await d.getByLabel("Code from the app").fill(totp(key));
  await d.getByRole("button", { name: "Continue" }).click();
  await expect(d.getByRole("listitem")).toHaveCount(10);  // allTextContents does not wait for the answer
  const codes = await d.getByRole("listitem").allTextContents();
  await d.getByRole("button", { name: "I have saved them" }).click();
  await expect(page.getByText("On. Signing in needs your password")).toBeVisible();

  const phone = await (await browser.newContext()).newPage();
  await password(phone, email, secret);
  await phone.getByLabel("Verification code").fill(totp(key, 1));
  await phone.getByRole("button", { name: "Sign in" }).click();
  await expect(phone).not.toHaveURL(/login/);

  const lost = await (await browser.newContext()).newPage();
  await password(lost, email, secret);
  await lost.getByLabel("Verification code").fill(codes[0]!);
  await lost.getByRole("button", { name: "Sign in" }).click();
  await expect(lost).not.toHaveURL(/login/);
  await lost.goto("/account");
  await expect(lost.getByText("Signed in with a recovery code")).toBeVisible();
  await lost.getByRole("button", { name: "Turn off" }).click();
  await lost.getByRole("dialog").getByLabel("Current password").fill(secret);
  await lost.getByRole("dialog").getByLabel("Code from the app").fill(codes[1]!);
  await lost.getByRole("dialog").getByRole("button", { name: "Turn off" }).click();
  await expect(lost.getByText("Off. Turn it on")).toBeVisible();
});

test("schedule files are previewed before anything is stored, and leave again as Microsoft Project XML", async ({ page }) => {
  const { email, path } = sample(), org = path.split("/")[2]!;
  await signIn(page, email);
  const { record } = await api(page, "POST", `/orgs/${org}/projects`, { code: `X${Date.now()}`.slice(0, 20), name: "Imported plan", currency: "EUR", start_date: "2026-03-02" });
  const project = `/o/${org}/p/${record.id}`, total = async () => (await api(page, "GET", `/orgs/${org}/projects/${record.id}/activities`)).total;
  await page.goto(`${project}/schedule`);
  await page.getByLabel("Import a schedule").setInputFiles({ name: "plan.xer", mimeType: "text/plain", buffer: readFileSync("../api/tests/data/mpxj-plan.xer") });
  const d = page.getByRole("dialog");
  await expect(d.getByText("activities arrive with progress that nobody approved here")).toBeVisible();
  expect(await total()).toBe(0);
  await d.getByRole("button", { name: "Import", exact: true }).click();
  await expect(page.getByText("4 activities imported")).toBeVisible();
  expect(await total()).toBe(4);
  await page.getByRole("button", { name: "More" }).click();
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("menuitem", { name: "Export: Microsoft Project (XML)" }).click()]);
  expect(file.suggestedFilename()).toMatch(/-schedule\.xml$/);
  expect(readFileSync(await file.path(), "utf8")).toContain("<PredecessorUID>");
});

test("an export that is refused explains itself instead of leaving the page", async ({ page }) => {
  const { email, path } = sample();
  await signIn(page, email);
  await page.route("**/cash-flow/export**", (r) => r.fulfill({ status: 422, json: { error: { code: "x", message: "The file has no data rows" } } }));
  await page.goto(`${path}/cash-flow`);
  await expect(page.getByRole("img", { name: "Money in and out by month" })).toBeVisible();
  await page.getByRole("button", { name: "Export" }).click();
  await page.getByRole("menuitem", { name: "CSV" }).click();
  await expect(page.getByText("The file has no data rows")).toBeVisible();
  await expect(page).toHaveURL(/cash-flow$/);
});

test("someone without a right sees why, on the page and behind a typed address", async ({ page, browser }) => {
  const { email, path } = sample(), org = path.split("/")[2]!;
  await signIn(page, email);
  const roles = await api(page, "GET", `/orgs/${org}/roles`), guest = `guest-${Date.now()}@example.com`;
  const { link } = await api(page, "POST", `/orgs/${org}/invitations`, { email: guest, role_id: roles.find((r: any) => r.key === "site_manager" || r.name === "Site manager").id });
  const other = await (await browser.newContext()).newPage();
  await api(other, "POST", "/auth/register", { email: guest, password: "quarry-lantern-72", name: "Gus" });
  await other.goto(new URL(link).pathname + new URL(link).hash);
  await other.getByRole("button", { name: "Accept the invitation" }).click();
  await expect(other.getByRole("heading", { name: "Portfolio" })).toBeVisible();
  const member = (await api(page, "GET", `/orgs/${org}/members`)).find((m: any) => m.email === guest);
  await api(page, "PUT", `/orgs/${org}/projects/${path.split("/p/")[1]}/team`, { user_id: member.user_id });
  for (const [p, text] of [["/cost", "permission"], ["/cash-flow", "permission"], ["/r/invoices", "not available to you"]] as const) {
    await other.goto(path + p);
    await expect(other.getByText(new RegExp(text)).first()).toBeVisible();
  }
  await expect(other.getByRole("link", { name: "Cost report" })).toHaveCount(0);
});
