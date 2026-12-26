import type { FullConfig } from "@playwright/test";
import { execFile } from "node:child_process";
import { writeFileSync } from "node:fs";
import { promisify } from "node:util";

/** One labelled sample organization, created through the public API, for the tests that only read pages. */
export default async function setup(config: FullConfig) {
  const url = config.projects[0]!.use.baseURL!;
  const email = `e2e-${Date.now()}@example.com`;
  // Not the synchronous call: Playwright must keep reading the servers' output meanwhile, or they block on it.
  const { stdout: out } = await promisify(execFile)("uv", ["run", "--project", "../api", "python", "../../scripts/seed_demo.py", "--url", url, "--email", email]);
  writeFileSync("e2e/.sample.json", JSON.stringify({ email, path: out.match(/\/o\/\S+/)![0] }));
}
