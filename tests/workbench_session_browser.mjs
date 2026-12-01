import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { mkdtemp } from "node:fs/promises";
import { once } from "node:events";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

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

async function start() {
  const root = await mkdtemp(join(tmpdir(), "a5-session-browser-"));
  const camera = join(root, "camera"), state = join(root, "prep-state");
  const init = spawnSync("python3", ["-B", join(workbench, "tools/lifecycle.py"), "--fixture", camera, "init"], { encoding: "utf8" });
  assert.equal(init.status, 0, init.stdout + init.stderr);
  const server = spawn(process.execPath, [join(workbench, "workbench/local-server.mjs"),
    "--fixture", camera, "--prep-fixture", "--prep-state", state, "--bundles", bundles], {
    stdio: ["ignore", "pipe", "inherit"], env: { ...process.env, A5_PREP_FIXTURE_SCENARIO: "success" },
  });
  const url = await Promise.race([
    once(server.stdout, "data").then(([value]) => value.toString().trim()),
    once(server, "exit").then(([code]) => { throw new Error("Workbench stopped: " + code); }),
  ]);
  return { server, url };
}

function responseTrace(page) {
  const events = [];
  page.on("response", async response => {
    const url = new URL(response.url());
    if (!url.pathname.startsWith("/api/")) return;
    const body = response.status() >= 400 ? await response.text().catch(() => "") : "";
    // This test retains only API pathname/status and redacts values that could be session-like.
    events.push({ path: url.pathname, status: response.status(), body: body.replace(/[A-Za-z0-9_-]{24,}/g, "[redacted]") });
  });
  return events;
}

async function settlePrepare(page) {
  await page.locator("#prepare-summary").waitFor();
  await page.waitForFunction(() => !document.querySelector("#prepare-summary")?.textContent.includes("正在读取设备准备状态"));
}

const browser = await chromium.launch({ executablePath: chrome, headless: true });
try {
  const stale = await start();
  try {
    const page = await browser.newPage({ viewport: { width: 1120, height: 860 } });
    const trace = responseTrace(page);
    let replaceInitialMeta = true;
    await page.route("**/*", async route => {
      if (new URL(route.request().url()).pathname !== "/" || !replaceInitialMeta) return route.continue();
      replaceInitialMeta = false;
      const response = await route.fetch();
      const html = (await response.text()).replace(/(<meta name="a5-session" content=")[^"]+/, "$1stale-browser-session");
      await route.fulfill({ response, body: html });
    });
    await page.goto(stale.url);
    await openDetails(page);
    await openDetails(page);
    await settlePrepare(page);
    assert.doesNotMatch(await page.locator("#prepare-summary").innerText(), /正在读取设备准备状态/);
    const stale403 = trace.filter(event => event.status === 403 && event.body.includes("Invalid Workbench session"));
    assert.equal(stale403.length, 1, "one stale readonly request must recover with a refreshed session");
    assert.equal(trace.filter(event => event.status === 403 && !event.body.includes("Invalid Workbench session")).length, 0);
    if (process.env.A5_SESSION_SCREENSHOTS) await page.screenshot({ path: join(process.env.A5_SESSION_SCREENSHOTS, "session-stale-recovered.png"), fullPage: true });
    await page.close();
  } finally { stale.server.kill(); }

  const fresh = await start();
  try {
    const page = await browser.newPage();
    const trace = responseTrace(page);
    await page.goto(fresh.url);
    await openDetails(page);
    await openDetails(page);
    await settlePrepare(page);
    assert.equal(trace.filter(event => event.status === 403).length, 0, "fresh page must not produce a 403");
    await page.close();
  } finally { fresh.server.kill(); }

  const deniedRead = await start();
  try {
    const page = await browser.newPage();
    const trace = responseTrace(page);
    let prepareReads = 0;
    await page.route("**/api/prepare", route => {
      prepareReads++;
      return route.fulfill({ status: 403, contentType: "application/json", body: JSON.stringify({ error: "Invalid loopback request" }) });
    });
    await page.goto(deniedRead.url);
    await openDetails(page);
    await openDetails(page);
    await page.locator("#message").filter({ hasText: "Invalid loopback request" }).waitFor();
    assert.equal(prepareReads, 1, "generic loopback rejection must not trigger session recovery");
    assert.match(await page.locator("#prepare-summary").innerText(), /API 403: Invalid loopback request/);
    assert.match(await page.locator("#message").innerText(), /Invalid loopback request/);
    assert.equal(trace.filter(event => event.status === 403).length, 1);
    if (process.env.A5_SESSION_SCREENSHOTS) await page.screenshot({ path: join(process.env.A5_SESSION_SCREENSHOTS, "session-loopback-error.png"), fullPage: true });
    await page.close();
  } finally { deniedRead.server.kill(); }

  const deniedWrite = await start();
  try {
    const page = await browser.newPage();
    page.on("dialog", dialog => dialog.accept());
    let writes = 0;
    await page.route("**/api/prepare/identify", route => {
      writes++;
      return route.fulfill({ status: 403, contentType: "application/json", body: JSON.stringify({ error: "Invalid Workbench session" }) });
    });
    await page.goto(deniedWrite.url);
    await openDetails(page);
    await openDetails(page);
    await settlePrepare(page);
    await page.locator("#prepare-identify").click();
    await page.locator("#message").getByText("工作台会话已刷新，请重新加载页面后再试。").waitFor();
    assert.equal(writes, 1, "POST 403 must never be retried automatically");
    assert.match(await page.locator("#message").innerText(), /工作台会话已刷新/);
    await page.close();
  } finally { deniedWrite.server.kill(); }

  const warning = await start();
  try {
    const page = await browser.newPage();
    page.on("dialog", dialog => dialog.accept());
    await page.goto(warning.url);
    await openDetails(page);
    await openDetails(page);
    await settlePrepare(page);
    await page.locator("#prepare-route").selectOption(SELF);
    await page.locator("#prepare-identify").click();
    await page.getByText("序列号 A1B2C3D4").waitFor();
    let unlockWrites = 0;
    await page.route("**/api/prepare/unlock", route => {
      unlockWrites++;
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
        ok: true, written: true, warning: "post-session status failed", session: "prepare-warning-session",
      }) });
    });
    await page.locator("#prepare-unlock").click();
    await page.waitForFunction(() => document.querySelector("#prepare-result-detail")?.textContent.includes("状态整理警告：post-session status failed"));
    assert.equal(unlockWrites, 1);
    assert.match(await page.locator("#prepare-result-detail").textContent(), /会话：prepare-warning-session/);
    assert.equal(await page.locator("#prepare-unlock").isDisabled(), true, "warning state must not allow a duplicate unlock");
    if (process.env.A5_SESSION_SCREENSHOTS) await page.screenshot({ path: join(process.env.A5_SESSION_SCREENSHOTS, "session-write-warning.png"), fullPage: true });
    await page.close();
  } finally { warning.server.kill(); }

  const malformed = await start();
  try {
    const page = await browser.newPage();
    await page.route("**/api/prepare", route => route.fulfill({ status: 200, contentType: "text/html", body: "invalid JSON response" }));
    await page.goto(malformed.url);
    await openDetails(page);
    await settlePrepare(page);
    assert.match(await page.locator("#prepare-summary").innerText(), /API 200.*JSON/);
    assert.match(await page.locator("#message").innerText(), /响应不是有效的 JSON 回执/);
    await page.close();
  } finally { malformed.server.kill(); }

  console.log("PASS browser: stale readonly session recovery, fresh page, readable 403s, no POST retry, and write-warning retention");
} finally {
  await browser.close();
}
