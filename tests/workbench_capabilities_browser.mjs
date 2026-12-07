import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { mkdtemp, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { once } from "node:events";

const repo = fileURLToPath(new URL("../", import.meta.url));
const moduleFile = process.env.A5_PLAYWRIGHT;
if (!moduleFile) throw new Error("A5_PLAYWRIGHT must point to playwright-core/index.mjs");
const { chromium } = await import(pathToFileURL(moduleFile));
const chrome = process.env.A5_CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const bundles = resolve(process.env.A5_WORKBENCH_BUNDLES ?? join(repo, "dist/workbench-acceptance"));
const webDist = resolve(process.env.A5_WEB_DIST ?? join(repo, "dist/web-dist"));
const manifest = JSON.parse(await readFile(join(webDist, "manifest.json"), "utf8"));

async function startWorkbench(platform, label) {
  const fixture = await mkdtemp(join(tmpdir(), `a5-capabilities-${platform}-`));
  const camera = join(fixture, "camera"), imports = join(fixture, "imports");
  const init = spawnSync("python3", ["-B", join(repo, "tools/lifecycle.py"), "--fixture", camera, "init"], { encoding: "utf8" });
  assert.equal(init.status, 0, init.stdout + init.stderr);
  const server = spawn(process.execPath, [join(repo, "workbench/local-server.mjs"),
    "--fixture", camera, "--imports", imports, "--bundles", bundles,
    "--web-dist", webDist, "--platform", platform, "--label", label,
    "--prep-state", join(fixture, "prep")], { stdio: ["ignore", "pipe", "inherit"] });
  const url = (await Promise.race([
    once(server.stdout, "data").then(([value]) => value.toString().trim()),
    once(server, "exit").then(([code]) => { throw new Error("Workbench stopped: " + code); }),
  ])).replace(/\/$/, "");
  return { server, url };
}

async function stopWorkbench(server) {
  if (server.exitCode !== null) return;
  server.kill("SIGTERM");
  await Promise.race([once(server, "exit"), new Promise(resolve => setTimeout(resolve, 3000))]);
  if (server.exitCode === null) server.kill("SIGKILL");
}

async function capabilitiesFor(page, url) {
  return page.evaluate(async () => {
    const token = document.querySelector('meta[name="a5-session"]')?.content || "";
    const response = await fetch("/api/capabilities", { headers: { "x-a5-session": token } });
    return { status: response.status, body: await response.json() };
  });
}

const browser = await chromium.launch({ executablePath: chrome, headless: true });
const failures = [];
try {
  // macOS: every current feature is on, so the current UI must be unchanged.
  {
    const { server, url } = await startWorkbench("macos", "2026-12-01-cp0-macos");
    try {
      const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
      const pageErrors = [];
      page.on("pageerror", error => pageErrors.push(error.message));
      await page.goto(url);
      await page.locator("#connection").filter({ hasText: "模拟设备" }).waitFor();
      const capabilities = await capabilitiesFor(page, url);
      assert.equal(capabilities.status, 200);
      assert.equal(capabilities.body.contract_version, 1);
      assert.equal(capabilities.body.platform, "macos");
      assert.equal(capabilities.body.capabilities.flash, true);
      assert.equal(capabilities.body.capabilities.edl, true);
      assert.equal(capabilities.body.capabilities.packageInstall, true);
      assert.equal(capabilities.body.web_dist_sha256, manifest.web_dist_sha256);
      assert.equal(await page.locator("#mode-extensions").isVisible(), true);
      await page.locator("#mode-flash").click();
      assert.equal(await page.locator("#prepare-unlock").isVisible(), true);
      await page.locator("#mode-extensions").click();
      assert.equal(await page.locator("#import").isVisible(), true);
      assert.equal(await page.locator("#shutdown").isVisible(), true);
      assert.equal(await page.locator("#diagnostics").isVisible(), true);
      assert.equal(await page.locator("#capability-note").isVisible(), false);
      assert.equal(await page.evaluate(() => document.body.dataset.platform), "macos");
      assert.deepEqual(pageErrors, []);
      await page.close();
    } finally {
      await stopWorkbench(server);
    }
  }

  // Android: the same page, gated only by capabilities.
  {
    const { server, url } = await startWorkbench("android", "2026-12-01-cp0-android");
    try {
      const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
      const pageErrors = [];
      page.on("pageerror", error => pageErrors.push(error.message));
      await page.goto(url);
      await page.locator("#connection").filter({ hasText: "模拟设备" }).waitFor();
      const capabilities = await capabilitiesFor(page, url);
      assert.equal(capabilities.status, 200);
      assert.equal(capabilities.body.contract_version, 1);
      assert.equal(capabilities.body.platform, "android");
      assert.equal(capabilities.body.capabilities.flash, false);
      assert.equal(capabilities.body.capabilities.edl, false);
      assert.equal(capabilities.body.capabilities.adb, true);
      assert.equal(capabilities.body.capabilities.packageInstall, true);
      assert.equal(capabilities.body.capabilities.packageImport, true);
      assert.equal(capabilities.body.capabilities.edlRead, true);
      assert.equal(capabilities.body.capabilities.edlWrite, true);
      assert.equal(capabilities.body.capabilities.download, false);
      assert.equal(capabilities.body.capabilities.screenAlwaysOn, true);
      assert.equal(await page.evaluate(() => document.body.dataset.platform), "android");
      assert.equal(await page.locator("#mode-extensions").isVisible(), true);
      assert.equal(await page.locator("#prepare-unlock").isVisible(), false);
      assert.equal(await page.locator("#prepare-verify-boot").isVisible(), false);
      assert.equal(await page.locator("#prepare-identify").isVisible(), false);
      assert.equal(await page.locator("#prepare-repair").isVisible(), false);
      assert.equal(await page.locator("#prepare-reset").isVisible(), false);
      assert.equal(await page.locator(".restore-flow").isVisible(), false);
      // EDL/9008 guidance belongs to the device-status tab; the initial mode
      // may be extensions, so switch back explicitly before asserting it.
      await page.locator("#mode-flash").click();
      assert.equal(await page.locator("#capability-note").isVisible(), true);
      assert.match(await page.locator("#capability-note").innerText(), /9008 只读备份/);
      assert.equal(await page.locator("#shutdown").isVisible(), true);
      assert.equal(await page.locator("#diagnostics").isVisible(), true);
      // The Android viewport must not overflow horizontally.
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      assert.ok(overflow <= 2, `android viewport overflows horizontally by ${overflow}px`);
      // Unsupported routes fail with the contract's capability error, not a stack trace.
      const plan = await page.evaluate(async () => {
        const token = document.querySelector('meta[name="a5-session"]')?.content || "";
        const response = await fetch("/api/native-log", { method: "POST", headers: { "x-a5-session": token, "content-type": "application/json" }, body: "{}" });
        return { status: response.status, body: await response.json() };
      });
      assert.equal(plan.status, 404);
      assert.equal(plan.body.code, "capability_unavailable");
      assert.equal(plan.body.contract_version, 1);
      assert.deepEqual(pageErrors, []);
      await page.close();
    } finally {
      await stopWorkbench(server);
    }
  }
} catch (error) {
  failures.push(error);
  throw error;
} finally {
  await browser.close();
  if (failures.length) console.error(failures[0]);
}

console.log(JSON.stringify({ ok: true, platforms: ["macos", "android"], web_dist_sha256: manifest.web_dist_sha256 }));
