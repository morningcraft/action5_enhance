#!/usr/bin/env node
// macOS CP1 smoke test.
//
// Finds (or builds) the packaged app, then runs the app twice against a fresh
// temporary fixture camera:
//   1. `--smoke-fixture`          windowed code path: WKWebView loads the shared
//                                 frontend and the page itself calls /api/capabilities
//   2. `--smoke-fixture --headless`  headless code path, no window
//
// Each run asserts:
//   - contract_version=1, platform=macos, every macOS capability true
//   - web_dist_sha256 equals the manifest inside the app Resources
//   - the app quits through applicationShouldTerminate and the server is gone
//   - no new `local-server.mjs` / `Action5Workbench` process survives
//
// Usage:
//   node workbench/macos/smoke-test.mjs [--no-build] [--build] [--app <path>]
import { spawn, spawnSync } from "node:child_process";
import { access, readFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const repo = resolve(here, "../..");
const args = process.argv.slice(2);

function flag(name) {
  return args.includes(name);
}
function option(name, fallback) {
  const index = args.indexOf(name);
  return index >= 0 && args[index + 1] ? args[index + 1] : fallback;
}

const appPath = resolve(option("--app", process.env.A5_APP ?? join(repo, "dist/macos/Action5 Workbench.app")));
const executable = join(appPath, "Contents/MacOS/Action5Workbench");
const manifestPath = join(appPath, "Contents/Resources/Action5-Workbench/dist/web-dist/manifest.json");
const TIMEOUT_MS = Number(process.env.A5_SMOKE_TIMEOUT_MS ?? 120_000);

const failures = [];
const notes = [];

function check(condition, message) {
  if (condition) {
    notes.push("ok   " + message);
  } else {
    failures.push(message);
    notes.push("FAIL " + message);
  }
}

async function exists(path) {
  try {
    await access(path);
    return true;
  } catch {
    return false;
  }
}

function command(command, commandArgs, options = {}) {
  return spawnSync(command, commandArgs, {
    cwd: repo,
    encoding: "utf8",
    stdio: options.stdio ?? ["ignore", "pipe", "pipe"],
    timeout: options.timeout ?? 30_000,
  });
}

function runningPids(pattern) {
  const result = command("/usr/bin/pgrep", ["-f", pattern]);
  if (result.status !== 0) return [];
  return result.stdout
    .split("\n")
    .map(value => value.trim())
    .filter(Boolean)
    .map(Number);
}

function readMarker(lines, name) {
  const line = lines.find(candidate => candidate.startsWith(name + " "));
  if (!line) return null;
  try {
    return JSON.parse(line.slice(name.length + 1));
  } catch {
    return null;
  }
}

async function buildIfNeeded() {
  const needBuild = flag("--build") || !(await exists(executable));
  if (!needBuild) {
    console.log("[smoke] using existing app:", appPath);
    return;
  }
  if (flag("--no-build")) {
    throw new Error(`app binary missing and --no-build was given: ${executable}`);
  }
  console.log("[smoke] app missing or --build requested; running workbench/macos/build.sh");
  const result = spawnSync("bash", [join(here, "build.sh")], {
    cwd: repo,
    stdio: "inherit",
    timeout: 30 * 60_000,
  });
  if (result.status !== 0) {
    throw new Error(`build.sh failed with status ${result.status}`);
  }
}

function runApp(label, extraArgs) {
  return new Promise((resolveRun, rejectRun) => {
    const started = Date.now();
    const child = spawn(executable, ["--smoke-fixture", ...extraArgs], {
      cwd: repo,
      stdio: ["ignore", "pipe", "pipe"],
      env: { ...process.env },
    });
    const stdoutChunks = [];
    const stderrChunks = [];
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      child.kill("SIGKILL");
    }, TIMEOUT_MS);
    child.stdout.on("data", chunk => stdoutChunks.push(chunk));
    child.stderr.on("data", chunk => stderrChunks.push(chunk));
    child.on("error", error => {
      clearTimeout(timer);
      rejectRun(error);
    });
    child.on("close", code => {
      clearTimeout(timer);
      const stdout = Buffer.concat(stdoutChunks).toString("utf8");
      const stderr = Buffer.concat(stderrChunks).toString("utf8");
      resolveRun({
        label,
        code,
        timedOut,
        elapsed: (Date.now() - started) / 1000,
        stdout,
        stderr,
        lines: stdout.split("\n").filter(Boolean),
      });
    });
  });
}

function assertRun(run, expected) {
  const result = readMarker(run.lines, "A5_SMOKE_RESULT");
  const shutdown = readMarker(run.lines, "A5_SMOKE_SHUTDOWN");
  const error = readMarker(run.lines, "A5_SMOKE_ERROR");
  const prefix = `[${run.label}] `;

  const ok = [];
  const bad = [];
  const record = (condition, message) => {
    (condition ? ok : bad).push(message);
  };

  record(!run.timedOut, "app exited before the 120 s timeout");
  record(run.code === 0, `app exit code 0 (got ${run.code})`);
  record(!error, `no A5_SMOKE_ERROR marker${error ? ": " + JSON.stringify(error) : ""}`);
  record(Boolean(result), "A5_SMOKE_RESULT marker present");
  record(Boolean(shutdown), "A5_SMOKE_SHUTDOWN marker present (quit path ran)");
  if (!result || !shutdown) {
    failures.push(prefix + bad.join("; "));
    notes.push("FAIL " + prefix + bad.join("; "));
    console.error("[smoke] raw stdout:\n" + run.stdout + "\n[smoke] raw stderr:\n" + run.stderr);
    return;
  }
  record(result.contract_version === 1, "contract_version === 1");
  record(result.platform === "macos", "platform === macos");
  record(result.capabilities_flash === true, "capabilities.flash === true");
  record(result.capabilities_edl === true, "capabilities.edl === true");
  record(result.capabilities_adb === true, "capabilities.adb === true");
  record(result.capabilities_shutdown === true, "capabilities.shutdown === true");
  record(typeof result.web_dist_sha256 === "string" && /^[0-9a-f]{64}$/.test(result.web_dist_sha256), "web_dist_sha256 present");
  record(result.web_dist_sha256 === expected.webHash, "web_dist_sha256 matches Resources manifest");
  record(result.state_ok === true, "/api/state returned 200 through the bundled Python bridge");
  record(result.fixture_init === "ok", "fixture camera created with bundled Python");
  record(/^v22\./.test(result.node_version), `bundled Node version (${result.node_version})`);
  record(/^Python 3\.12\./.test(result.python_version), `bundled Python version (${result.python_version})`);
  record(shutdown.stopped === true, "shutdown reported stopped=true");
  record(shutdown.server_running === false, "server process not running after quit");
  if (expected.mode === "webview") {
    record(result.mode === "webview", "ran the windowed/webview code path");
    record(result.webview_loaded === true, "WKWebView finished loading the shared frontend");
    record(result.webview_js_capabilities === true, "frontend fetch('/api/capabilities') and window.confirm() succeeded inside WKWebView");
    record(typeof result.webview_title === "string" && result.webview_title.length > 0, "WKWebView page title present");
  } else {
    record(result.mode === "headless", "ran the headless code path");
    record(result.webview_loaded === false, "headless mode did not create a window/webview");
  }

  for (const message of ok) notes.push("ok   " + prefix + message);
  for (const message of bad) {
    failures.push(prefix + message);
    notes.push("FAIL " + prefix + message);
  }
  console.log(
    `[smoke] ${run.label}: exit=${run.code} elapsed=${run.elapsed.toFixed(2)}s ` +
      `mode=${result.mode} contract=${result.contract_version} platform=${result.platform} ` +
      `web_dist=${String(result.web_dist_sha256).slice(0, 12)}…`
  );
  if (bad.length) {
    console.error("[smoke] raw stdout:\n" + run.stdout + "\n[smoke] raw stderr:\n" + run.stderr);
  }
}

async function main() {
  console.log("[smoke] repo:", repo);
  await buildIfNeeded();

  const info = command("/usr/bin/plutil", ["-p", join(appPath, "Contents/Info.plist")]);
  check(info.status === 0, "Info.plist readable by plutil");
  if (info.status === 0) {
    const plist = info.stdout;
    check(/CFBundleExecutable[\s\S]*?Action5Workbench/.test(plist), "CFBundleExecutable is Action5Workbench");
    check(/CFBundleIdentifier[\s\S]*?com\.action5\.workbench/.test(plist), "CFBundleIdentifier present");
    check(/NSHighResolutionCapable[\s\S]*?true/.test(plist), "NSHighResolutionCapable is true");
    check(/LSMinimumSystemVersion[\s\S]*?13\.0/.test(plist), "LSMinimumSystemVersion is 13.0");
  }
  const codesign = command("/usr/bin/codesign", ["-dv", "--verbose=2", appPath]);
  check(codesign.status === 0, "codesign -dv can read the app signature");

  const resources = join(appPath, "Contents/Resources/Action5-Workbench");
  check(!(await exists(join(resources, "workbench/android"))), "app Resources does not ship workbench/android");
  check(!(await exists(join(resources, "workbench/macos"))), "app Resources does not ship the macOS build tree");

  const manifest = JSON.parse(await readFile(manifestPath, "utf8"));
  const expected = { webHash: manifest.web_dist_sha256 };
  check(typeof expected.webHash === "string" && expected.webHash.length === 64, "web-dist manifest has web_dist_sha256");

  const baseline = {
    servers: new Set(runningPids("local-server.mjs")),
    apps: new Set(runningPids("Action5Workbench")),
    ourServers: new Set(runningPids("Action5 Workbench.app/Contents/Resources/Action5-Workbench/workbench/local-server.mjs")),
    ourPython: new Set(runningPids("Action5-Workbench/runtime/python")),
  };

  const webviewRun = await runApp("webview", []);
  assertRun(webviewRun, { mode: "webview", webHash: expected.webHash });

  const headlessRun = await runApp("headless", ["--headless"]);
  assertRun(headlessRun, { mode: "headless", webHash: expected.webHash });

  await new Promise(r => setTimeout(r, 800));
  const afterServers = runningPids("local-server.mjs");
  const newServers = afterServers.filter(pid => !baseline.servers.has(pid));
  check(newServers.length === 0, `no new local-server.mjs process after runs (new: ${newServers.join(",") || "none"})`);
  const afterApps = runningPids("Action5Workbench");
  const newApps = afterApps.filter(pid => !baseline.apps.has(pid));
  check(newApps.length === 0, `no Action5Workbench process survives (new: ${newApps.join(",") || "none"})`);
  const leftoverOurServers = runningPids(
    "Action5 Workbench.app/Contents/Resources/Action5-Workbench/workbench/local-server.mjs"
  );
  check(leftoverOurServers.length === 0, "no app-resource local-server.mjs process remains");
  const baselineOur = baseline.ourServers;
  const leftoverKnown = leftoverOurServers.filter(pid => !baselineOur.has(pid));
  check(leftoverKnown.length === 0, "no app-owned node process remains");
  const afterPython = runningPids("Action5-Workbench/runtime/python");
  const newPython = afterPython.filter(pid => !baseline.ourPython.has(pid));
  check(newPython.length === 0, `no bundled Python child process remains (new: ${newPython.join(",") || "none"})`);

  console.log("");
  for (const line of notes) console.log("[smoke] " + line);
  console.log("");
  if (failures.length) {
    console.error(`[smoke] FAIL: ${failures.length} assertion(s) failed`);
    for (const failure of failures) console.error("  - " + failure);
    process.exit(1);
  }
  console.log("[smoke] PASS: CP1 macOS app smoke test passed");
  console.log(`[smoke] app: ${appPath}`);
  console.log(`[smoke] web_dist_sha256: ${expected.webHash}`);
}

main().catch(error => {
  console.error("[smoke] fatal:", error?.stack || error);
  process.exit(1);
});
