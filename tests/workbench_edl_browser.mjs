import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { mkdtemp, readFile, mkdir } from "node:fs/promises";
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


async function openDetails(page) {
  await page.evaluate(() => {
    for (const node of document.querySelectorAll('details')) node.open = true;
  });
}

async function start(scenario) {
  const root = await mkdtemp(join(tmpdir(), "a5-edl-browser-"));
  const camera = join(root, "camera"), state = join(root, "prep-state");
  const init = spawnSync("python3", ["-B", join(workbench, "tools/lifecycle.py"), "--fixture", camera, "init"], { encoding: "utf8" });
  assert.equal(init.status, 0, init.stdout + init.stderr);
  const server = spawn(process.execPath, [join(workbench, "workbench/local-server.mjs"),
    "--fixture", camera, "--prep-fixture", "--prep-state", state, "--bundles", bundles],
  { stdio: ["ignore", "pipe", "inherit"], env: { ...process.env, A5_PREP_FIXTURE_SCENARIO: scenario } });
  const url = await Promise.race([
    once(server.stdout, "data").then(([value]) => value.toString().trim()),
    once(server, "exit").then(([code]) => { throw new Error("Workbench stopped: " + code); }),
  ]);
  return { root, state, server, url };
}

if (process.env.A5_EDL_SCREENSHOTS) await mkdir(process.env.A5_EDL_SCREENSHOTS, { recursive: true });
const browser = await chromium.launch({ executablePath: chrome, headless: true });
try {
  const success = await start("success");
  try {
    const page = await browser.newPage({ viewport: { width: 1120, height: 860 } });
    page.on("dialog", dialog => dialog.accept());
    page.on("pageerror", error => console.error("PAGE", error.message));
    page.on("response", async response => {
      if (response.url().includes("/api/prepare")) {
        const body = await response.json().catch(() => ({}));
        console.log("PREP", response.status(), response.url().split("/api/")[1], body.error || body.state?.serial || body.boot_verification?.status || "none");
      }
    });
    await page.goto(success.url);
    await openDetails(page);
    await openDetails(page);
    await page.locator("#prepare-detail").filter({ hasText: "默认安全路径" }).waitFor();
    await page.locator("#prepare-identify").click();
    await page.getByText("序列号 A1B2C3D4").waitFor();
    assert.match(await page.locator("#prepare-detail").innerText(), /默认安全路径 已就绪/);
    await page.locator("#prepare-unlock").click();
    await page.locator("#prepare-boot").filter({ hasText: "启动验证通过" }).waitFor();
    assert.match(await page.locator("#prepare-boot").innerText(), /启动验证通过/);

    await page.locator("#prepare-restore-userdata").check();
    await page.locator("#prepare-restore").click();
    await page.locator("#message").getByText("恢复 userdata 需要再次输入已记录的相机序列号").waitFor();
    await page.locator("#prepare-restore-userdata").uncheck();
    await page.locator("#prepare-restore").click();
    await page.locator("#prepare-restore-plan").waitFor({ state: "visible" });
    assert.match(await page.locator("#prepare-restore-plan").innerText(), /预览校验 SHA-256/);
    if (process.env.A5_EDL_SCREENSHOTS) await page.screenshot({ path: join(process.env.A5_EDL_SCREENSHOTS, "edl-restore-plan.png"), fullPage: true });
    const planSha = (await page.locator("#prepare-restore-plan").innerText()).match(/[a-f0-9]{64}/)?.[0];
    assert.ok(planSha);
    let simulation = JSON.parse(await readFile(join(success.state, "simulation.json"), "utf8"));
    assert.equal(simulation.restore_calls, 0, "a plan preview must not write");
    await page.locator("#prepare-restore-confirm").click();
    await page.locator("#prepare-restore-plan").waitFor({ state: "hidden" });
    await page.locator("#prepare-boot").filter({ hasText: "启动验证通过" }).waitFor();
    simulation = JSON.parse(await readFile(join(success.state, "simulation.json"), "utf8"));
    assert.equal(simulation.restore_calls, 1, "only the visible plan confirmation may restore");
    const staleStatus = await page.evaluate(async sha => {
      const session = document.querySelector('meta[name="a5-session"]').content;
      const response = await fetch("/api/prepare/restore", { method: "POST", headers: {
        "x-a5-session": session, "content-type": "application/json" }, body: JSON.stringify({
        yes: true, mode: "session", include_userdata: false, confirm: "RESTORE", plan_sha256: sha }) });
      return response.status;
    }, planSha);
    assert.equal(staleStatus, 400, "a confirmed plan token cannot be replayed");
    if (process.env.A5_EDL_SCREENSHOTS) await page.screenshot({ path: join(process.env.A5_EDL_SCREENSHOTS, "edl-success.png"), fullPage: true });
    await page.close();
  } finally { success.server.kill(); }

  const failure = await start("needs_replug");
  try {
    const page = await browser.newPage({ viewport: { width: 1120, height: 860 } });
    page.on("dialog", dialog => dialog.accept());
    page.on("pageerror", error => console.error("PAGE", error.message));
    page.on("response", async response => {
      if (response.url().includes("/api/prepare")) {
        const body = await response.json().catch(() => ({}));
        console.log("PREP", response.status(), response.url().split("/api/")[1], body.error || body.state?.serial || body.boot_verification?.status || "none");
      }
    });
    await page.goto(failure.url);
    await openDetails(page);
    await openDetails(page);
    await page.locator("#prepare-detail").filter({ hasText: "默认安全路径" }).waitFor();
    await page.locator("#prepare-identify").click();
    await page.getByText("序列号 A1B2C3D4").waitFor();
    await page.locator("#prepare-unlock").click();
    await page.locator("#prepare-boot").filter({ hasText: "需现场重插/唤醒后重新检测" }).waitFor();
    assert.doesNotMatch(await page.locator("#prepare-boot").innerText(), /启动验证通过/);
    if (process.env.A5_EDL_SCREENSHOTS) await page.screenshot({ path: join(process.env.A5_EDL_SCREENSHOTS, "edl-needs-replug.png"), fullPage: true });
    await page.close();
  } finally { failure.server.kill(); }
  const repair = await start("repair");
  try {
    const page = await browser.newPage({ viewport: { width: 1120, height: 860 } });
    page.on("dialog", dialog => dialog.accept());
    await page.goto(repair.url);
    await openDetails(page);
    await openDetails(page);
    await page.locator("#prepare-detail").filter({ hasText: "默认安全路径" }).waitFor();
    await page.locator("#prepare-identify").click();
    await page.locator("#prepare-detail").filter({ hasText: "序列号 A1B2C3D4" }).waitFor();
    await page.locator("#prepare-unlock").click();
    await page.locator("#prepare-boot").filter({ hasText: "扩展启动文件缺失" }).waitFor();
    await page.locator("#prepare-repair").click();
    await page.locator("#prepare-boot").filter({ hasText: "已修复并通过启动验证" }).waitFor();
    const simulation = JSON.parse(await readFile(join(repair.state, "simulation.json"), "utf8"));
    assert.equal(simulation.unlock_calls, 1);
    assert.equal(simulation.repaired, true);
    if (process.env.A5_EDL_SCREENSHOTS) await page.screenshot({ path: join(process.env.A5_EDL_SCREENSHOTS, "edl-repaired.png"), fullPage: true });
    await page.close();
  } finally { repair.server.kill(); }
  console.log("PASS browser: fixture EDL guard, pending boot verification, visible two-step restore, needs-replug outcome, and startup repair");
} finally {
  await browser.close();
}
