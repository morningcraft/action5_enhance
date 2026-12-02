import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { mkdtemp, mkdir, writeFile, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { once } from "node:events";
import { fileURLToPath, pathToFileURL } from "node:url";

const repo = fileURLToPath(new URL("../", import.meta.url));
const moduleFile = process.env.A5_PLAYWRIGHT;
if (!moduleFile) throw new Error("A5_PLAYWRIGHT must point to playwright-core/index.mjs");
const { chromium } = await import(pathToFileURL(moduleFile));
const chrome = process.env.A5_CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const bundles = resolve(process.env.A5_WORKBENCH_BUNDLES ?? join(repo, "dist/workbench-acceptance"));

async function startDirectEdl() {
  const root = await mkdtemp(join(tmpdir(), "a5-direct-edl-"));
  const camera = join(root, "camera");
  const state = join(root, "state");
  const init = spawnSync("python3", ["-B", join(repo, "tools/lifecycle.py"), "--fixture", camera, "init"], { encoding: "utf8" });
  assert.equal(init.status, 0, init.stdout + init.stderr);
  await mkdir(state, { recursive: true });
  await writeFile(join(state, "simulation.json"), JSON.stringify({ phase: "edl", unlock_calls: 0, restore_calls: 0, writes: 0 }));
  const server = spawn(process.execPath, [join(repo, "workbench/local-server.mjs"),
    "--fixture", camera, "--prep-fixture", "--prep-state", state, "--bundles", bundles],
    { stdio: ["ignore", "pipe", "inherit"] });
  const url = await Promise.race([
    once(server.stdout, "data").then(([value]) => value.toString().trim()),
    once(server, "exit").then(([code]) => { throw new Error("Workbench stopped: " + code); }),
  ]);
  return { server, state, url };
}

const browser = await chromium.launch({ executablePath: chrome, headless: true });
try {
  const fixture = await startDirectEdl();
  try {
    const page = await browser.newPage({ viewport: { width: 1200, height: 900 } });
    page.on("dialog", dialog => dialog.accept());
    await page.goto(fixture.url, { waitUntil: "domcontentloaded" });
    await page.locator("#prepare-summary").waitFor({ timeout: 15000 });
    await page.waitForTimeout(1200);
    assert.match(await page.locator("#prepare-summary").innerText(), /9008/);
    assert.equal(await page.locator("#prepare-identify").isVisible(), false, "normal USB identity must not be exposed in the main flow");
    assert.equal(await page.locator("#prepare-unlock").isDisabled(), false, "a confirmed EDL serial must enable preparation");
    await page.locator("#prepare-unlock").click();
    await page.locator("#prepare-boot").filter({ hasText: "启动验证通过" }).waitFor({ timeout: 30000 });
    const simulation = JSON.parse(await readFile(join(fixture.state, "simulation.json"), "utf8"));
    assert.equal(simulation.unlock_calls, 1, "direct EDL UI must run exactly one session");
    assert.ok(simulation.writes > 0, "direct EDL UI must exercise the virtual write path");
    console.log("PASS browser: direct 9008 unlock without normal-USB identity");
  } finally { fixture.server.kill(); }
} finally {
  await browser.close();
}
