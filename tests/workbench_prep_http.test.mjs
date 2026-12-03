import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, readFile, readdir } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const repo = fileURLToPath(new URL("../", import.meta.url));

async function server(scenario = "success") {
  const root = await mkdtemp(join(tmpdir(), "a5-prep-http-"));
  const camera = join(root, "camera"), stateDir = join(root, "prep");
  const init = spawnSync("python3", ["-B", join(repo, "tools/lifecycle.py"), "--fixture", camera, "init"], { encoding: "utf8" });
  assert.equal(init.status, 0, init.stdout + init.stderr);
  const child = spawn(process.execPath, [join(repo, "workbench/local-server.mjs"),
    "--fixture", camera, "--prep-fixture", "--prep-state", stateDir], {
    env: { ...process.env, A5_PREP_FIXTURE_SCENARIO: scenario }, stdio: ["ignore", "pipe", "inherit"],
  });
  const url = await Promise.race([
    once(child.stdout, "data").then(([bytes]) => bytes.toString().trim()),
    once(child, "exit").then(([code]) => { throw new Error("server exited " + code); }),
  ]);
  const html = await (await fetch(url)).text();
  const token = html.match(/name="a5-session" content="([a-f0-9]+)"/)?.[1];
  assert.ok(token);
  async function api(path, body) {
    const response = await fetch(url + "api/" + path, { method: body ? "POST" : "GET", headers: {
      "x-a5-session": token, ...(body ? { "content-type": "application/json" } : {}),
    }, ...(body ? { body: JSON.stringify(body) } : {}) });
    return { status: response.status, body: await response.json() };
  }
  return { child, stateDir, url, token, api };
}

for (const [scenario, code, empty] of [["stdout-empty", 0, true], ["stdout-nonzero", 9, false]]) {
  test("HTTP diagnostic for " + scenario, async () => {
    const app = await server(scenario);
    try {
      const reply = await app.api("prepare");
      assert.equal(reply.status, 400);
      assert.equal(reply.body.diagnostics.action, "status");
      assert.equal(reply.body.diagnostics.code, code);
      assert.equal(reply.body.diagnostics.stdout_empty, empty);
      assert.equal(reply.body.outcome, "needs-check");
      assert.ok(reply.body.log_path);
      const saved = JSON.parse(await readFile(reply.body.log_path, "utf8"));
      assert.equal(saved.diagnostics.action, "status");
    } finally { app.child.kill(); }
  });
}

for (const scenario of ["protocol-noise", "post-status-failed"]) {
  test("verified write remains successful for " + scenario, async () => {
    const app = await server(scenario);
    try {
      assert.equal((await app.api("prepare/identify", {})).status, 200);
      const write = await app.api("prepare/unlock", { serial: "A1B2C3D4", confirm: "A1B2C3D4" });
      assert.equal(write.status, 200, JSON.stringify(write.body));
      assert.equal(write.body.receipt.ok, true);
      assert.equal(write.body.complete, false);
      assert.ok(write.body.session);
      assert.equal(write.body.boot_verification.status, "pending");
      if (scenario === "post-status-failed") assert.match(write.body.warning, /verified/);
      const before = JSON.parse(await readFile(join(app.stateDir, "simulation.json"), "utf8"));
      const again = await app.api("prepare/unlock", { serial: "A1B2C3D4", confirm: "A1B2C3D4" });
      assert.equal(again.status, 400);
      const after = JSON.parse(await readFile(join(app.stateDir, "simulation.json"), "utf8"));
      assert.equal(after.writes, before.writes, "repeat preparation cannot program again");
    } finally { app.child.kill(); }
  });
}

test("fresh page has public assets and private APIs log redacted auth failures", async () => {
  const app = await server();
  try {
    assert.equal((await fetch(app.url + "app.js")).status, 200);
    assert.equal((await fetch(app.url + "favicon.ico")).status, 204);
    assert.equal((await app.api("prepare")).status, 200);
    const invalid = await fetch(app.url + "api/prepare", { headers: { "x-a5-session": "a".repeat(48) } });
    assert.equal(invalid.status, 403);
    assert.match((await invalid.json()).error, /Invalid Workbench session/);
    const foreign = await fetch(app.url + "api/prepare", { headers: { "x-a5-session": app.token, origin: "http://localhost:12345" } });
    assert.equal(foreign.status, 403);
    await foreign.json();
    let records = [];
    for (let count = 0; count < 30; count++) {
      const names = await readdir(join(app.stateDir, "logs")).catch(() => []);
      records = await Promise.all(names.map(name => readFile(join(app.stateDir, "logs", name), "utf8").then(JSON.parse).catch(() => null)));
      if (records.filter(row => row?.type === "prep-request-failure").length >= 2) break;
      await new Promise(resolve => setTimeout(resolve, 30));
    }
    const auth = records.filter(row => row?.type === "prep-request-failure");
    assert.equal(auth.length, 2);
    assert.ok(auth.every(row => row.path === "/api/prepare" && row.status === 403 && row.session_length === 48));
    assert.ok(auth.some(row => row.error.includes("Invalid Workbench session")));
    assert.doesNotMatch(JSON.stringify(records), new RegExp(app.token));
    assert.doesNotMatch(JSON.stringify(records), new RegExp("a".repeat(48)));
  } finally { app.child.kill(); }
});
