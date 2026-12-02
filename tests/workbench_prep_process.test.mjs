import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtemp, readFile, stat } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { EventEmitter } from "node:events";
import test from "node:test";
import { PrepProcessError, logRequestFailure, redactDiagnostics, runPrepProcess } from "../workbench/prep-process.mjs";

async function state() { return mkdtemp(join(tmpdir(), "a5-prep-process-")); }
function node(script, extra = {}) { return { python: process.execPath, args: ["-e", script], env: process.env, action: "unlock", ...extra }; }
async function rejection(options) { try { await runPrepProcess(options); assert.fail("expected rejection"); } catch (error) { assert.ok(error instanceof PrepProcessError); return error; } }

test("accepts one normal JSON object, including warning receipts", async () => {
  const result = await runPrepProcess(node('console.log(JSON.stringify({ok:true, warning:"post status unavailable"}))'));
  assert.equal(result.ok, true);
});
test("preserves UTF-8 JSON split within a Chinese character", async () => {
  const value = "会话路径";
  const result = await runPrepProcess({ python: "ignored", args: [], env: process.env, action: "status", spawnImpl() {
    const child = new EventEmitter();
    child.stdout = new EventEmitter();
    child.stderr = new EventEmitter();
    queueMicrotask(() => {
      const bytes = Buffer.from(JSON.stringify({ ok: true, session: value }));
      const split = bytes.indexOf(Buffer.from("会")) + 1;
      child.stdout.emit("data", bytes.subarray(0, split));
      child.stdout.emit("data", bytes.subarray(split));
      child.emit("close", 0, null);
    });
    return child;
  }});
  assert.equal(result.session, value);
  assert.doesNotMatch(result.session, /�/);
});
test("diagnoses empty, malformed, and valid JSON with nonzero exit", async () => {
  for (const script of ["", "process.stdout.write('not json')", "console.log(JSON.stringify({ok:true})); process.exit(4)"]) {
    const error = await rejection({ ...node(script), stateDir: await state() });
    assert.match(error.message, /process result needs checking/);
    assert.equal(error.diagnostics.action, "unlock");
    assert.ok(error.logPath);
  }
});
test("preserves a normal Python CLI validation error while rejecting its code 1 receipt", async () => {
  const error = await rejection(node("console.log(JSON.stringify({ok:false,error:'工程材料未就绪'})); process.exit(1)"));
  assert.equal(error.diagnostics.reported_error, "工程材料未就绪");
  assert.match(error.message, /工程材料未就绪/);
  assert.match(error.message, /exit code 1/);
});
test("rejects JSON objects that are not explicit successful receipts", async () => {
  for (const source of ["console.log(JSON.stringify({debug:true}))", "console.log(JSON.stringify({ok:false}))", "console.log('[]')"]) {
    const error = await rejection(node(source));
    assert.match(error.message, /process result needs checking/);
  }
});
test("does not kill noisy stdout and reports bounded overflow", async () => {
  const marker = join(await state(), "finished");
  const script = `process.stdout.write('x'.repeat(270000) + 'TRAILING_MARKER'); require('fs').writeFileSync(${JSON.stringify(marker)}, 'yes')`;
  const error = await rejection({ ...node(script), stateDir: await state() });
  assert.equal(error.diagnostics.stdout_overflow, true);
  assert.match(error.diagnostics.stdout_tail, /TRAILING_MARKER/);
  assert.equal(await readFile(marker, "utf8"), "yes");
});
test("handles stderr noise and signals without duplicate settlement", async () => {
  const noisy = await runPrepProcess(node("console.error('noise'); console.log(JSON.stringify({ok:true}))"));
  assert.equal(noisy.ok, true);
  const signal = await rejection(node("process.kill(process.pid, 'SIGTERM')"));
  assert.equal(signal.diagnostics.signal, "SIGTERM");
});
test("captures spawn ENOENT", async () => {
  const error = await rejection({ python: "/definitely/missing-a5-python", args: [], env: process.env, action: "status", stateDir: await state() });
  assert.match(error.diagnostics.spawn_error, /ENOENT/);
});
test("redacts diagnostic secrets, paths, serials, and preserves secure structured logs", async () => {
  const secret = 'Bearer abc.def-123 /Users/example/private SN:ABCDEF12 {"serial":"CAMERA123","token":"quoted-secret","x-a5-session":"session-secret","session_token":"snake-secret"} /data/local/tmp';
  const redacted = redactDiagnostics(secret);
  assert.doesNotMatch(redacted, /abc\.def|raven|ABCDEF12|CAMERA123|quoted-secret|session-secret|snake-secret|\/data\/local/);
  const directory = await state();
  const error = await rejection({ ...node(`process.stderr.write(${JSON.stringify(secret)})`), stateDir: directory });
  const record = await readFile(error.logPath, "utf8");
  assert.doesNotMatch(record, /abc\.def|raven|ABCDEF12|CAMERA123|quoted-secret|session-secret|snake-secret/);
  assert.equal((await stat(error.logPath)).mode & 0o777, 0o600);
  assert.equal((await stat(join(directory, "logs"))).mode & 0o777, 0o700);
});
test("request logs retain metadata, never a session value", async () => {
  const directory = await state();
  const logPath = await logRequestFailure({ stateDir: directory, method: "GET", path: "/api/prepare", host: "127.0.0.1", origin: "http://127.0.0.1", sessionPresent: true, sessionLength: 42, status: 403, error: { error: "Invalid Workbench session", token: "secret-token", "x-a5-session": "also-secret" } });
  const record = await readFile(logPath, "utf8");
  assert.match(record, /session_present/);
  assert.match(record, /session_length/);
  assert.match(record, /Invalid Workbench session/);
  assert.doesNotMatch(record, /secret-token|also-secret/);
});


test("redacts the serial embedded in actual DJI and QUSB product-name shapes", () => {
  const raw = "OsmoAction5pro_SN:A1B2C3D4 QUSB_BULK_CID:0437_SN:A1B2C3D4";
  const redacted = redactDiagnostics(raw);
  assert.doesNotMatch(redacted, /A1B2C3D4/);
  assert.match(redacted, /OsmoAction5pro_SN:<redacted>/);
});
