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
const workbench = resolve(process.env.A5_WORKBENCH_ROOT ?? repo);
const SELF = "self-built-engineering-2026-12-01";


async function openDetails(page) {
  await page.evaluate(() => {
    for (const node of document.querySelectorAll('details')) node.open = true;
  });
}

async function enterFlash(page) {
  // Wait until the initial mode selector/render has finished.  Fixture state
  // can make extensionsReady() true, so new states land on Extensions; pick
  // the preparation tab explicitly only when that decision was made.
  await page.waitForFunction(() => document.body.dataset.initialized === "true");
  const initialMode = await page.evaluate(() => document.body.dataset.mode);
  if (initialMode === "extensions") await page.locator("#mode-flash").click();
  return initialMode;
}

async function start(scenario) {
  const root = await mkdtemp(join(tmpdir(), "a5-root-browser-"));
  const camera = join(root, "camera"), state = join(root, "prep-state");
  const init = spawnSync("python3", ["-B", join(workbench, "tools/lifecycle.py"), "--fixture", camera, "init"], { encoding: "utf8" });
  assert.equal(init.status, 0, init.stdout + init.stderr);
  const server = spawn(process.execPath, [join(workbench, "workbench/local-server.mjs"),
    "--fixture", camera, "--prep-fixture", "--prep-state", state, "--bundles", bundles], {
    stdio: ["ignore", "pipe", "inherit"], env: { ...process.env, A5_PREP_FIXTURE_SCENARIO: scenario },
  });
  const url = await Promise.race([
    once(server.stdout, "data").then(([value]) => value.toString().trim()),
    once(server, "exit").then(([code]) => { throw new Error("Workbench stopped: " + code); }),
  ]);
  return { state, server, url };
}

async function api(page, action, body) {
  return page.evaluate(async ({ action, body }) => {
    const session = document.querySelector('meta[name="a5-session"]').content;
    const response = await fetch("/api/" + action, { method: "POST", headers: {
      "x-a5-session": session, "content-type": "application/json",
    }, body: JSON.stringify(body) });
    return { status: response.status, body: await response.json() };
  }, { action, body });
}

const browser = await chromium.launch({ executablePath: chrome, headless: true });
try {
  const success = await start("success");
  try {
    const page = await browser.newPage({ viewport: { width: 1120, height: 860 } });
    page.on("dialog", dialog => dialog.accept());
    let packageUnavailable = true;
    let unavailableReads = 0;
    await page.route("**/api/state", async request => {
      if (packageUnavailable) {
        unavailableReads++;
        await request.fulfill({ status: 400, contentType: "application/json", body: JSON.stringify({error:"Root ADB is not ready"}) });
      } else await request.continue();
    });
    page.on("response", async response => {
      if (response.url().endsWith("/api/prepare/verify-boot")) {
        const result = await response.json();
        if (result.complete) packageUnavailable = false;
      }
    });
    page.on("pageerror", error => console.error("PAGE", error.message));
    page.on("response", async response => {
      if (response.url().includes("/api/prepare")) {
        const data = await response.json().catch(() => ({}));
        console.log("PREP", response.url().split("/api/")[1], response.status(), data.error || data.route?.id || data.usb_state?.state || "state");
      }
    });
    await page.goto(success.url);
    await openDetails(page);
    await openDetails(page);
    await enterFlash(page);
    await page.locator("#prepare-detail").filter({ hasText: "默认安全路径" }).waitFor();
    assert.equal(await page.locator("#prepare-verify-boot").isVisible(), false, "initial fresh state must not expose verify-boot after the capability pass");
    assert.match(await page.locator("#prepare-boot").innerText(), /启动验证：尚未开始/);
    assert.equal(await page.locator("#prepare-route").inputValue(), "legacy-engineering", "legacy route remains the default");
    await page.locator("#prepare-route").selectOption(SELF);
    // The self-built route no longer takes a candidate ABL file: it derives the
    // candidate after the EDL backup, so only the loader hash is shown.
    await page.locator("#prepare-materials").filter({ hasText: "Firehose loader SHA-256" }).waitFor();
    assert.equal(await page.locator("#prepare-include-userdata").isDisabled(), true, "self-built route must preserve userdata");
    await page.locator("#prepare-identify").click();
    await page.getByText("序列号 A1B2C3D4").waitFor();
    assert.equal(await page.locator("#prepare-verify-boot").isVisible(), false, "fresh 9008 state has no boot session: verify-boot must stay hidden");
    assert.match(await page.locator("#prepare-boot").innerText(), /启动验证：尚未开始/);
    const userdataAttempt = await api(page, "prepare/unlock", {
      serial: "A1B2C3D4", confirm: "A1B2C3D4", include_userdata: true, confirm_userdata: "A1B2C3D4",
    });
    assert.equal(userdataAttempt.status, 400);
    assert.match(userdataAttempt.body.error, /userdata/);
    const unknownRoute = await api(page, "prepare/route", { route: "../../arbitrary-manifest" });
    assert.equal(unknownRoute.status, 400, "server only accepts the status-listed route IDs");
    await page.locator("#prepare-unlock").click();
    await page.locator("#prepare-boot").filter({ hasText: "启动验证通过" }).waitFor();
    const text = await page.locator("#prepare-result-detail").innerText();
    assert.match(text, /D1 SHA-256/);
    assert.match(text, /cmdline：.*mp_state=engineering/);
    const simulation = JSON.parse(await readFile(join(success.state, "simulation.json"), "utf8"));
    assert.equal(simulation.unlock_calls, 1);
    assert.ok(unavailableReads >= 2, "preparation must continue while package status is unavailable before Root ADB");
    assert.equal(simulation.userdata_writes, 0);
    if (process.env.A5_ROOT_SCREENSHOTS) await page.screenshot({ path: join(process.env.A5_ROOT_SCREENSHOTS, "root-success.png"), fullPage: true });
    await page.close();
  } finally { success.server.kill(); }

  const badCmdline = await start("bad-cmdline");
  try {
    const page = await browser.newPage();
    page.on("dialog", dialog => dialog.accept());
    page.on("pageerror", error => console.error("PAGE", error.message));
    page.on("response", async response => {
      if (response.url().includes("/api/prepare")) {
        const data = await response.json().catch(() => ({}));
        console.log("PREP", response.url().split("/api/")[1], response.status(), data.error || data.route?.id || data.usb_state?.state || "state");
      }
    });
    await page.goto(badCmdline.url);
    await openDetails(page);
    assert.equal(await enterFlash(page), "extensions", "fresh fixture state without an active boot session should initialize on Extensions");
    await page.locator("#prepare-detail").filter({ hasText: "默认安全路径" }).waitFor();
    await page.locator("#prepare-route").selectOption(SELF);
    await page.locator("#prepare-identify").click();
    await page.locator("#prepare-unlock").click();
    await page.locator("#prepare-boot").filter({ hasText: /失败|重新检测|重插/ }).waitFor();
    assert.doesNotMatch(await page.locator("#prepare-boot").innerText(), /启动验证通过/);
    if (process.env.A5_ROOT_SCREENSHOTS) await page.screenshot({ path: join(process.env.A5_ROOT_SCREENSHOTS, "root-bad-cmdline.png"), fullPage: true });
    await page.close();
  } finally { badCmdline.server.kill(); }

  const qdl = await start("qdl-900e");
  try {
    const page = await browser.newPage();
    page.on("pageerror", error => console.error("PAGE", error.message));
    page.on("response", async response => {
      if (response.url().includes("/api/prepare")) {
        const data = await response.json().catch(() => ({}));
        console.log("PREP", response.url().split("/api/")[1], response.status(), data.error || data.route?.id || data.usb_state?.state || "state");
      }
    });
    await page.goto(qdl.url);
    await openDetails(page);
    await enterFlash(page);
    await page.locator("#prepare-usb").filter({ hasText: "900e/QDL" }).waitFor();
    assert.equal(await page.locator("#prepare-unlock").isDisabled(), true);
    // Explicit readonly polling must not mutate the virtual Firehose state.
    const poll = await page.evaluate(async () => {
      const session = document.querySelector('meta[name="a5-session"]').content;
      return Promise.all([0, 1, 2].map(() => fetch("/api/prepare/usb-state", { headers: { "x-a5-session": session } }).then(response => response.status)));
    });
    assert.deepEqual(poll, [200, 200, 200]);
    const simulation = JSON.parse(await readFile(join(qdl.state, "simulation.json"), "utf8"));
    assert.equal(simulation.writes, 0, "readonly USB polling must never write");
    if (process.env.A5_ROOT_SCREENSHOTS) await page.screenshot({ path: join(process.env.A5_ROOT_SCREENSHOTS, "root-qdl-900e.png"), fullPage: true });
    await page.close();
  } finally { qdl.server.kill(); }
  console.log("PASS browser: legacy default, explicit self-built D1 route, cmdline gate, 900e write guard, and readonly USB polling");
} finally {
  await browser.close();
}
