import assert from "node:assert/strict";
import { generateKeyPairSync, sign } from "node:crypto";
import { spawn, spawnSync } from "node:child_process";
import { mkdtemp, mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { once } from "node:events";

const repo = fileURLToPath(new URL("../", import.meta.url));
const builds = resolve(process.env.A5_ARTIFACTS ?? join(repo, "dist/workbench-acceptance"));
const moduleFile = process.env.A5_PLAYWRIGHT;
if (!moduleFile) throw new Error("A5_PLAYWRIGHT must point to playwright-core/index.mjs");
const { chromium } = await import(pathToFileURL(moduleFile));
const fixture = await mkdtemp(join(tmpdir(), "a5-workbench-browser-"));
const workbench = resolve(process.env.A5_WORKBENCH_ROOT ?? repo);
const builtin = resolve(process.env.A5_WORKBENCH_BUNDLES ?? builds);
const signed = process.env.A5_SIGNED_IMPORTS;
const camera = join(fixture, "camera"), imports = join(fixture, "imports");
const subprocess = (args) => {
  const result = spawnSync("python3", ["-B", ...args], { encoding: "utf8" });
  assert.equal(result.status, 0, result.stdout + result.stderr);
};
subprocess([join(workbench, "tools/lifecycle.py"), "--fixture", camera, "init"]);
const userFile = join(camera, "mnt/media_rw/emulated/A5Enhance/LUT/user.cube");
await mkdir(join(userFile, ".."), { recursive: true });
await writeFile(userFile, "fixture CUBE to preserve", { flag: "wx" });
const key = generateKeyPairSync("ed25519");
const publicPath = signed ? join(signed, "review-public.pem") : join(fixture, "acceptance-public.pem");
if (!signed) await writeFile(publicPath, key.publicKey.export({ type: "spki", format: "pem" }));
const allPackages = await readdir(builds);
const files = {};
for (const id of ["photo-enhance", "devtools-ui"]) {
  const pkg = allPackages.find(name => name.startsWith("a5-" + id + "-") && name.endsWith(".tar.gz"));
  assert.ok(pkg);
  const archive = join(signed ?? builds, pkg);
  const signature = signed ? archive + ".sig" : join(fixture, id + ".sig");
  if (!signed) await writeFile(signature, sign(null, await readFile(archive), key.privateKey));
  files[id] = { archive, signature };
}
const server = spawn(process.execPath, [join(workbench, "workbench/local-server.mjs"),
  "--fixture", camera, "--imports", imports, "--bundles", builtin, "--trust-key", publicPath],
  { stdio: ["ignore", "pipe", "inherit"] });
const serverUrl = (await Promise.race([
  once(server.stdout, "data").then(([value]) => value.toString().trim()),
  once(server, "exit").then(([code]) => { throw new Error("Workbench stopped: " + code); }),
]));
const browser = await chromium.launch({ executablePath: process.env.A5_CHROME ??
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1120, height: 770 } });
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto(serverUrl);
  await page.locator("#connection").filter({ hasText: "模拟设备" }).waitFor();
  assert.equal((await fetch(serverUrl + "api/state")).status, 403);
  assert.equal(await page.locator("#package-foundation").isChecked(), true);
  assert.equal(await page.locator("#package-a5CLI").isChecked(), true);

  async function operation(action, expected) {
    await page.locator("#" + action).click();
    await page.locator("#review").waitFor({ state: "visible" });
    for (const value of expected) assert.ok(await page.locator("#plan").getByText(value).isVisible());
    await page.locator("#confirm").click();
    await page.locator("#operation-progress").getByText("操作完成", { exact: false }).waitFor();
  }
  async function importPackage(id, signature, expected) {
    await page.locator("#archive").setInputFiles(files[id].archive);
    await page.locator("#signature").setInputFiles(signature ?? files[id].signature);
    await page.locator("#import-submit").click();
    await page.locator("#message").getByText(expected).waitFor();
  }
  const status = id => page.locator("#status-" + id);
  await operation("install", ["Foundation", "a5CLI"]);
  await status("foundation").getByText("已安装 0.4.2").waitFor();
  await status("a5CLI").getByText("已安装 0.4.0").waitFor();

  await importPackage("devtools-ui", files["photo-enhance"].signature, "验签失败。");
  await status("devtools-ui").getByText("未导入").waitFor();
  await importPackage("photo-enhance", null, "已导入 照片强化");
  await importPackage("devtools-ui", null, "已导入 工程界面");
  await page.locator("#package-photo-enhance").check();
  await page.locator("#package-devtools-ui").check();
  const importedDeveloper = JSON.parse(await readFile(join(imports, "devtools-ui.json"), "utf8"));
  const signatureCache = join(imports, importedDeveloper.sha256 + ".tar.gz.sig");
  const verifiedSignature = await readFile(signatureCache);
  await writeFile(signatureCache, Buffer.alloc(64));
  await page.locator("#install").click();
  await page.locator("#confirm").click();
  await page.locator("#message").getByText("安装前验签失败。").waitFor();
  assert.equal(await status("devtools-ui").getByText("已安装").isVisible(), false);
  await writeFile(signatureCache, verifiedSignature);
  await operation("install", ["照片强化", "工程界面"]);
  await status("photo-enhance").getByText("已安装 0.4.1").waitFor();
  await status("devtools-ui").getByText("已安装 0.4.0").waitFor();
  await page.locator("#package-photo-enhance").check();
  await operation("rollback", ["照片强化"]);
  assert.ok(await status("photo-enhance").getByText("可安装 0.4.1").isVisible());
  assert.ok(await status("devtools-ui").getByText("已安装 0.4.0").isVisible());
  await page.locator("#package-photo-enhance").check();
  await operation("rollback", ["照片强化"]);
  await status("photo-enhance").getByText("已安装 0.4.1").waitFor();
  await page.locator("#engineering-toggle").check();
  await page.locator("#message").getByText("工程界面已启用。").waitFor();
  const screenshot = process.env.A5_WORKBENCH_SCREENSHOT;
  if (screenshot) await page.screenshot({ path: screenshot, fullPage: true });

  await page.locator("#package-foundation").check();
  await page.locator("#uninstall").click();
  await page.locator("#message").getByText("请先卸载仍依赖 Foundation 的能力包", { exact: false }).waitFor();
  await page.locator("#package-foundation").uncheck();
  await page.locator("#package-devtools-ui").check();
  await operation("uninstall", ["工程界面"]);
  assert.equal(await page.locator(".engineering-inline").count(), 0);
  assert.ok(await status("photo-enhance").getByText("已安装 0.4.1").isVisible());
  assert.ok(await status("a5CLI").getByText("已安装 0.4.0").isVisible());

  await page.locator("#package-devtools-ui").check();
  await operation("rollback", ["工程界面"]);
  await status("devtools-ui").getByText("已安装 0.4.0").waitFor();
  assert.equal(await page.locator("#engineering-toggle").isChecked(), true);
  await page.locator("#package-devtools-ui").check();
  await operation("rollback", ["工程界面"]);
  assert.equal(await page.locator(".engineering-inline").count(), 0);
  await page.locator("#package-photo-enhance").check();
  await operation("uninstall", ["照片强化"]);
  assert.equal(await readFile(userFile, "utf8"), "fixture CUBE to preserve");
  assert.equal(await readFile(join(camera, "data/local/a5-2x/photo-lut.setting"), "utf8"), "0 60\n");
  await page.locator("#package-foundation").check();
  await page.locator("#package-a5CLI").check();
  await operation("uninstall", ["Foundation", "a5CLI"]);
  assert.ok(await status("a5CLI").getByText("可安装 0.4.0").isVisible());

  await page.locator("#package-foundation").check();
  await page.locator("#package-a5CLI").check();
  await operation("rollback", ["Foundation", "a5CLI"]);
  await status("foundation").getByText("已安装 0.4.2").waitFor();
  await page.locator("#package-foundation").check();
  await page.locator("#package-a5CLI").check();
  await operation("rollback", ["Foundation", "a5CLI"]);

  const api = async (path, action) => {
    const token = await page.locator('meta[name="a5-session"]').getAttribute("content");
    const response = await fetch(serverUrl + "api/" + path, {
      method: "POST", headers: { "x-a5-session": token, "content-type": "application/json" },
      body: JSON.stringify(action),
    });
    assert.ok(response.ok, await response.clone().text());
    return response.json();
  };
  const plan = await api("plan", { action: "install", packages: ["devtools-ui"] });
  assert.deepEqual(plan.packages, ["foundation", "devtools-ui"]);

  const foundationFile = allPackages.find(name => name.startsWith("a5-foundation-") && name.endsWith(".tar.gz"));
  const crash = spawnSync("python3", ["-B", "-c",
    "import os,sys;sys.path.insert(0,sys.argv[1]);from lifecycle import FixtureDevice;" +
    "FixtureDevice(sys.argv[2]).change(install=[sys.argv[3]],after_write=lambda _:os._exit(87))",
    join(repo, "foundation/host"), camera, join(builds, foundationFile)]);
  assert.equal(crash.status, 87);
  await page.locator("#refresh").click();
  await page.locator("#recover").click();
  await page.locator("#message").getByText("恢复完成。").waitFor();
  await page.setViewportSize({ width: 390, height: 780 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
  if (process.env.A5_WORKBENCH_MOBILE) await page.screenshot({ path: process.env.A5_WORKBENCH_MOBILE, fullPage: false });
  assert.deepEqual(errors, []);
  console.log("PASS browser: default install, signature rejection and both imports, combined install, engineering switch, dependency rejection, independent uninstall, copied CUBE/settings, auto-dependency plan, per-package rollback, undo uninstall, interrupted operation recovery, and narrow layout");
} finally {
  await browser.close();
  server.kill();
}
