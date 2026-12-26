import { expect, test } from "@playwright/test";
import { create, day, fill, step } from "./helpers";

/** The acceptance workflow of the product specification, performed in the browser by two people. */
test("a project runs from sign-up to reporting", async ({ page, browser }) => {
  const stamp = Date.now(), owner = `owner-${stamp}@example.com`, foreman = `site-${stamp}@example.com`, secret = "quarry-lantern-72";

  await test.step("1-2 create an account and an organization", async () => {
    await page.goto("/register");
    await page.getByLabel("Your name").fill("Robin Owner");
    await page.getByLabel("E-mail address").fill(owner);
    await page.getByLabel("Password").fill(secret);
    await page.getByRole("button", { name: "Create an account" }).click();
    const form = page.locator("form");
    await fill(form, "Organization name", "Acme Build");
    await form.getByLabel(/^Main currency/).selectOption("EUR");
    await page.getByRole("button", { name: "Create organization" }).click();
    await expect(page).toHaveURL(/r\/projects\?new=1/);
  });
  const org = page.url().match(/\/o\/[0-9a-f-]+/)![0];

  await test.step("4 create a project", async () => {
    const form = page.getByRole("dialog");
    await fill(form, "Code", "P1"); await fill(form, "Name", "School"); await fill(form, "Start date", day(-14)); await fill(form, "Target finish", day(30));
    await form.getByRole("button", { name: "Create", exact: true }).click();
    await expect(page).toHaveURL(/\/p\/[0-9a-f-]+|\/r\/projects\/[0-9a-f-]+/);
  });
  const project = `${org}/p/${page.url().match(/[0-9a-f-]{36}$/)![0]}`;
  await page.goto(`${project}/settings`);
  await step(page, "Activate", "Active");

  let link = "";
  await test.step("3 invite a site manager", async () => {
    await page.goto(`${org}/members`);
    await page.getByRole("button", { name: "Invite someone" }).click();
    const d = page.getByRole("dialog");
    await fill(d, "E-mail address", foreman); await fill(d, "Role", "Site manager");
    await d.getByRole("button", { name: "Create invitation" }).click();
    link = await d.getByLabel("Invitation link").inputValue();
  });
  const site = await (await browser.newContext()).newPage();
  await site.goto(new URL(link).pathname + new URL(link).hash);
  await site.getByRole("link", { name: "Create an account to accept" }).click();
  await site.getByLabel("Your name").fill("Sam Site");
  await site.getByLabel("Password").fill(secret);
  await site.getByRole("button", { name: "Create an account" }).click();
  await site.getByRole("button", { name: "Accept the invitation" }).click();
  await expect(site.getByRole("heading", { name: "Portfolio" })).toBeVisible();
  await expect(site.getByText("School")).toHaveCount(0); // not on the project yet

  await page.goto(`${project}/settings`);
  await page.getByRole("button", { name: "Add to the team" }).click();
  await fill(page.getByRole("dialog"), "Person", "Sam Site");
  await page.getByRole("dialog").getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByRole("button", { name: "Remove Sam Site from the project" })).toBeVisible();

  await test.step("5-6 plan the work", async () => {
    await create(page, project, "work_items", { Code: "1", Name: "Structure" });
    await create(page, project, "activities", { Code: "A10", Name: "Foundations", "Duration days": "8", "WBS element": "Structure" });
    await create(page, project, "activities", { Code: "A20", Name: "Slab", "Duration days": "5" });
    await create(page, project, "activity_dependencies", { Predecessor: "A10", Successor: "A20" });
    await create(page, project, "tasks", { Title: "Confirm setting-out", Assignee: "Sam Site" });
    await page.goto(`${project}/schedule`);
    await page.getByRole("button", { name: "Baseline" }).click();
    await fill(page.getByRole("dialog"), "Name", "Contract programme");
    await page.getByRole("dialog").getByRole("button", { name: /Create|Save a baseline/ }).click();
    await expect(page.getByText("2 / 2")).toBeVisible(); // both activities are critical
    await page.locator("input[type=file]").setInputFiles({ name: "plan.csv", mimeType: "text/csv", buffer: Buffer.from("code,name,duration_days,predecessors\nA30,Walls,2,A99\n") });
    await expect(page.getByText("'A99' is not an activity")).toBeVisible();
    await page.locator("input[type=file]").setInputFiles({ name: "plan.csv", mimeType: "text/csv", buffer: Buffer.from("code,name,duration_days,predecessors\nA30,Walls,2,A20 SS+1\n") });
    await page.getByRole("dialog").getByRole("button", { name: "Import", exact: true }).click();
    await expect(page.getByText("1 activities imported")).toBeVisible();
  });

  await test.step("7-8 estimate and budget", async () => {
    await create(page, project, "estimates", { Name: "Tender estimate" });
    await page.getByRole("button", { name: "Item" }).first().click();
    const d = page.getByRole("dialog");
    await fill(d, "Code", "C1"); await fill(d, "Section", "Concrete"); await fill(d, "Description", "Slab C30"); await fill(d, "Unit", "m3 · cubic metre"); await fill(d, "Material rate", "100");
    await fill(d, "Formula", "length * width * depth");
    for (const [k, v] of [["length", "20"], ["width", "10"], ["depth", "0.25"]] as const) await d.getByLabel(k, { exact: true }).fill(v);
    await expect(d.getByText("Result: 50")).toBeVisible();
    await d.getByRole("button", { name: "Create", exact: true }).click();
    await expect(page.getByText(/5,000\.00/).first()).toBeVisible();
    await step(page, "Submit", "Submitted"); await step(page, "Approve", "Approved");
    await page.getByRole("button", { name: "More" }).click();
    await page.getByRole("menuitem", { name: "Create the project budget" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Create budget" }).click();
    await expect(page).toHaveURL(/r\/budgets\//);
    await step(page, "Submit", "Submitted"); await step(page, "Approve", "Approved");
  });

  await test.step("9 order from an approved supplier", async () => {
    await create(page, org, "suppliers", { Name: "Ready Mix" });
    await step(page, "Approve", "Approved");
    await create(page, project, "purchase_orders", { Title: "Concrete", Company: "Ready Mix" }, [{ Description: "C30", Unit: "m3 · cubic metre", Quantity: "50", "Unit price": "95", "Budget line": "Concrete" }]);
    await step(page, "Submit", "Submitted"); await step(page, "Approve", "Approved"); await step(page, "Issue", "Issued");
  });

  await test.step("10-12 record site work, a drawing and a failed inspection", async () => {
    await create(site, project, "daily_reports", { "Report date": day(-1), Summary: "Foundations poured" }, [{ Trade: "Concrete", Headcount: "6", Hours: "8" }]);
    await step(site, "Submit", "Submitted");
    await create(page, project, "documents", { Number: "S-101", Title: "Slab plan" });
    await page.getByRole("tab", { name: "Revisions" }).click();
    const up = page.locator("form", { has: page.locator("input[type=file]") });
    await fill(up, "Revision", "A");
    await up.locator("input[type=file]").setInputFiles({ name: "s-101.txt", mimeType: "text/plain", buffer: Buffer.from("Slab thickness 250 mm") });
    await up.getByRole("button", { name: "Upload revision" }).click();
    await expect(page.getByText("s-101.txt")).toBeVisible();
    await create(site, project, "inspections", { Title: "Foundation check", Activity: "A10" }, [{ Requirement: "Cover 40 mm", "Is critical": true, Result: "Fail", Remark: "Measured 30 mm" }]);
    await step(site, "Fail", "Failed", { "Inspected on": day(-1) });
    await site.goto(`${project}/r/defects`);
    await expect(site.getByText("Cover 40 mm").first()).toBeVisible();
  });

  await test.step("13 claim progress and approve it", async () => {
    await create(site, project, "progress_reports", { Activity: "A10", "As of": day(-1), "Percent complete": "50" });
    await expect(site.getByRole("button", { name: "Approve", exact: true })).toHaveCount(0);
    await page.goto(site.url());
    await step(page, "Approve", "Approved");
  });

  await test.step("14-15 dashboards, risks and insight follow from the records", async () => {
    await create(page, project, "project_risks", { Title: "Late steel", Probability: "4", Impact: "3" });
    await page.goto(project);
    await expect(page.getByText("4,750.00").first()).toBeVisible();
    await expect(page.getByText(/Forecast finish, \d+ working days/)).toBeVisible();
    await page.goto(`${project}/insights`);
    await expect(page.getByText(/may need rework/)).toBeVisible();
    await page.goto(`${project}/cost`);
    const file = page.waitForEvent("download");
    await page.getByRole("button", { name: "Export" }).click();
    await page.getByRole("menuitem", { name: "PDF" }).click();
    expect((await file).suggestedFilename()).toMatch(/\.pdf$/);
  });

  await test.step("16 every step is in the audit log, and rights follow roles", async () => {
    await page.goto(`${org}/audit`);
    await expect(page.getByText("Robin Owner").first()).toBeVisible();
    await site.goto(`${org}/audit`);
    await expect(site.getByText("You do not have permission to do this")).toBeVisible();
  });
});
