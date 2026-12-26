import { expect, type Page, test } from "@playwright/test";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import { api, sample, signIn } from "./helpers";

// Evaluated instead of added as a tag, which the Content-Security-Policy rightly blocks.
const axe = readFileSync(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");
const keys = new Set<string>(JSON.parse(readFileSync("src/locales/keys.json", "utf8")));
const PUBLIC = ["/", "/features", "/pricing", "/help", "/login", "/register", "/forgot-password", "/nowhere"];
const ORG = ["", "/my-work", "/notifications", "/supplier-performance", "/settings", "/members", "/integrations", "/audit", "/help"];
const PROJECT = ["", "/insights", "/impact", "/analytics", "/assistant", "/schedule", "/wbs", "/cost", "/cash-flow", "/site", "/sync", "/settings", "/history"];

/** Opens a page and reports everything a visitor should never meet. */
async function inspect(page: Page, path: string, language: string): Promise<string[]> {
  const found: string[] = [];
  const onError = (e: Error) => found.push(`crash: ${e.message}`), onLog = (m: { type(): string; text(): string }) => { if (m.type() === "error" && !/status of 40[134]/.test(m.text())) found.push(`console: ${m.text()}`); };
  const done = () => { page.off("pageerror", onError); page.off("console", onLog); return [...new Set(found)].map((f) => `${path} ${f}`); };
  page.on("pageerror", onError); page.on("console", onLog);
  await page.goto(path);
  await expect(page.locator("h1").first()).toBeVisible();
  await page.waitForLoadState("networkidle");
  if (await page.locator("[aria-busy=true]").count()) found.push("still loading");
  if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)) found.push("wider than the screen");
  if (test.info().project.name === "tablet") return done(); // same markup and colours as the other two sizes; only the layout differs
  if (await page.evaluate(() => typeof (window as any).axe === "undefined")) await page.evaluate(axe);
  const issues = await page.evaluate(async () => (await (window as any).axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21aa"] })).violations.map((v: any) => `${v.id}: ${v.nodes[0].html.slice(0, 160)} ${v.nodes[0].any[0]?.message ?? ""}`));
  found.push(...issues);
  if (language === "fa") {
    const text: string[] = await page.evaluate(() => { const out: string[] = [], w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); while (w.nextNode()) { const p = w.currentNode.parentElement!; if (!p.closest("script,style,bdi,[dir=auto],[dir=ltr]")) out.push(w.currentNode.textContent!.trim()); } return out; });
    found.push(...text.filter((x) => keys.has(x) && /[a-z]{3}/i.test(x) && !["API", "Tab", "Esc"].includes(x)).map((x) => `not translated: ${x}`));
  }
  return done();
}

for (const language of ["en", "fa"]) {
  test(`public pages (${language})`, async ({ page }) => {
    await page.addInitScript((l) => localStorage.setItem("wanger-language", l), language);
    const found: string[] = [];
    for (const p of PUBLIC) found.push(...await inspect(page, p, language));
    expect(found).toEqual([]);
  });
  test.describe(`application (${language})`, () => {
    for (const part of [0, 1, 2, 3, 4, 5]) {
      test(`part ${part + 1}`, async ({ page }) => {
        const { email, path } = sample(), org = path.split("/p/")[0]!;
        await page.addInitScript((l) => localStorage.setItem("wanger-language", l), "en");
        await signIn(page, email);
        // The language of the account is shared by the parallel tests, so it is overridden for this browser only.
        await page.route("**/api/v1/auth/me", async (r) => { if (r.request().method() !== "GET") return r.continue(); const a = await r.fetch(), b = await a.json(); b.user.locale = language; await r.fulfill({ response: a, json: b }); });
        const meta = await api(page, "GET", `/orgs/${org.slice(3)}/meta`), all = Object.values<any>(meta.resources);
        const paths = [...ORG.map((p) => org + p), ...PROJECT.map((p) => path + p), "/account"];
        for (const r of all) {
          const base = r.scope === "project" ? path : org, first = (await api(page, "GET", `/orgs/${org.slice(3)}${r.scope === "project" ? `/projects/${path.split("/p/")[1]}` : ""}/${r.name}?page_size=1`)).items[0];
          paths.push(`${base}/r/${r.name}`);
          if (first) paths.push(`${base}/r/${r.name}/${first.id}`);
          if (r.operations.includes("create")) paths.push(`${base}/r/${r.name}?new=1`);
        }
        const found: string[] = [];
        for (const p of paths.filter((_, i) => i % 6 === part)) found.push(...await inspect(page, p, language));
        expect(found).toEqual([]);
      });
    }
  });
}
