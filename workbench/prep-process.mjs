import { spawn as nodeSpawn } from "node:child_process";
import { chmod, mkdir, readdir, stat, unlink, writeFile } from "node:fs/promises";
import { homedir, tmpdir } from "node:os";
import { join } from "node:path";
import { StringDecoder } from "node:string_decoder";

const OUTPUT_LIMIT = 256 * 1024;
const TAIL_LIMIT = 500;
const RECENT_OUTPUT_LIMIT = 4 * 1024;
const LOG_LIMIT = 32;

export class PrepProcessError extends Error {
  constructor(message, { diagnostics, logPath = null, cause } = {}) {
    super(message, cause ? { cause } : undefined);
    this.name = "PrepProcessError";
    this.diagnostics = diagnostics;
    this.logPath = logPath;
  }
}

function tail(value, limit = TAIL_LIMIT) {
  return String(value ?? "").slice(-limit);
}

// Diagnostics are local, but they can still be copied into issue reports.  Keep
// the useful shape of a path or device reply while removing machine identities.
export function redactDiagnostics(value) {
  let text = String(value ?? "");
  const home = homedir().replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const temp = tmpdir().replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  text = text.replace(new RegExp(home, "g"), "<home>");
  text = text.replace(new RegExp(temp, "g"), "<tmp>");
  text = text.replace(/\/Users\/[^/\s"']+/gi, "<home>");
  text = text.replace(/[A-Za-z]:\\Users\\[^\\\s"']+/gi, "<home>");
  text = text.replace(/\/(?:private\/)?tmp(?:\/[^\s"']*)?/gi, "<tmp>");
  text = text.replace(/\/var\/folders(?:\/[^\s"']*)?/gi, "<tmp>");
  text = text.replace(/\/data(?:\/[^\s"']*)?/gi, "<device-data>");
  text = text.replace(/(["']?(?:serial|camera(?:_id)?)["']?\s*[:=]\s*["']?)[^\s,"'}\]]+/gi, "$1<redacted>");
  text = text.replace(/(^|[^A-Za-z0-9])SN\s*[:=]\s*[0-9a-f]{8,}\b/gi, "$1SN:<redacted>");
  text = text.replace(/\bBearer\s+[A-Za-z0-9._~+\/-]+=*/gi, "Bearer <redacted>");
  text = text.replace(/(["'](?:x-a5-session|session[_-]?token|token)["']\s*:\s*["'])[^"']*(["'])/gi, "$1<redacted>$2");
  text = text.replace(/\b(?:session[_-]?token|token)\s*([:=])\s*[A-Za-z0-9._~+\/-]+=*/gi, "token$1<redacted>");
  return text;
}

function diagnosticTail(value) {
  return tail(redactDiagnostics(value));
}

function errorText(error) {
  if (error instanceof Error) return error.message;
  if (typeof error === "string") return error;
  try { return JSON.stringify(error); } catch { return String(error ?? ""); }
}

async function prepareLogDirectory(stateDir) {
  const directory = join(stateDir, "logs");
  await mkdir(directory, { recursive: true, mode: 0o700 });
  await chmod(directory, 0o700);
  return directory;
}

async function pruneLogs(directory) {
  const entries = await readdir(directory, { withFileTypes: true });
  const logs = await Promise.all(entries.filter(entry => entry.isFile() && entry.name.startsWith("prep-"))
    .map(async entry => ({ name: entry.name, info: await stat(join(directory, entry.name)) })));
  logs.sort((a, b) => b.info.mtimeMs - a.info.mtimeMs);
  await Promise.all(logs.slice(LOG_LIMIT - 1).map(entry => unlink(join(directory, entry.name)).catch(() => {})));
}

async function writeFailureLog(stateDir, record) {
  if (!stateDir) return null;
  try {
    const directory = await prepareLogDirectory(stateDir);
    await pruneLogs(directory);
    const filePath = join(directory, `prep-${Date.now()}-${process.pid}-${Math.random().toString(16).slice(2)}.json`);
    await writeFile(filePath, JSON.stringify(record) + "\n", { encoding: "utf8", mode: 0o600 });
    await chmod(filePath, 0o600);
    return filePath;
  } catch {
    return null; // Diagnostics must not hide the process result.
  }
}

function describe(diagnostics) {
  const bits = [
    `action ${diagnostics.action ?? "unknown"}`,
    `exit code ${diagnostics.code ?? "unknown"}`,
    `signal ${diagnostics.signal ?? "none"}`,
    diagnostics.stdout_empty ? "stdout empty" : "stdout present",
  ];
  if (diagnostics.stdout_overflow) bits.push("stdout exceeded diagnostic limit");
  if (diagnostics.spawn_error) bits.push(`spawn error ${diagnostics.spawn_error}`);
  if (diagnostics.reported_error) bits.push(`reported error ${diagnostics.reported_error}`);
  return `process result needs checking (${bits.join("; ")})`;
}

export async function runPrepProcess({ python, args = [], env, stateDir, action, timeout, spawnImpl = nodeSpawn }) {
  const diagnostics = { action: action ?? "unknown", code: null, signal: null, stdout_empty: true,
    stdout_overflow: false, stdout_bytes: 0, stderr_bytes: 0, stdout_tail: "", stderr_tail: "" };
  let child;
  try {
    child = spawnImpl(python, args, { env, stdio: ["ignore", "pipe", "pipe"], timeout });
  } catch (error) {
    diagnostics.spawn_error = redactDiagnostics(error?.message || String(error));
    const logPath = await writeFailureLog(stateDir, { type: "prep-process-failure", at: new Date().toISOString(), diagnostics });
    throw new PrepProcessError(describe(diagnostics), { diagnostics, logPath, cause: error });
  }

  return new Promise((resolve, reject) => {
    let settled = false;
    let stdout = "";
    let stdoutRecent = "";
    let stderr = "";
    let spawnError = null;
    const stdoutDecoder = new StringDecoder("utf8");
    const stderrDecoder = new StringDecoder("utf8");
    const finish = async (result, error) => {
      if (settled) return;
      settled = true;
      diagnostics.stdout_empty = diagnostics.stdout_bytes === 0;
      diagnostics.stdout_tail = diagnosticTail(stdoutRecent);
      diagnostics.stderr_tail = diagnosticTail(stderr);
      if (!error) return resolve(result);
      if (spawnError) diagnostics.spawn_error = redactDiagnostics(spawnError.message || String(spawnError));
      const logPath = await writeFailureLog(stateDir, { type: "prep-process-failure", at: new Date().toISOString(), diagnostics });
      reject(new PrepProcessError(describe(diagnostics), { diagnostics, logPath, cause: error }));
    };
    const appendText = (field, value, bytes) => {
      if (field === "stdout") {
        diagnostics.stdout_bytes += bytes;
        if (diagnostics.stdout_bytes > OUTPUT_LIMIT) diagnostics.stdout_overflow = true;
        if (stdout.length < OUTPUT_LIMIT) stdout += value.slice(0, OUTPUT_LIMIT - stdout.length);
        stdoutRecent = tail(stdoutRecent + value, RECENT_OUTPUT_LIMIT);
      } else {
        diagnostics.stderr_bytes += bytes;
        stderr = tail(stderr + value, TAIL_LIMIT);
      }
    };
    const append = (field, data) => {
      const isBuffer = Buffer.isBuffer(data);
      const bytes = isBuffer ? data.length : Buffer.byteLength(String(data));
      const decoder = field === "stdout" ? stdoutDecoder : stderrDecoder;
      appendText(field, isBuffer ? decoder.write(data) : String(data), bytes);
    };
    child.stdout?.on("data", data => append("stdout", data));
    child.stderr?.on("data", data => append("stderr", data));
    child.once("error", error => { spawnError = error; });
    child.once("close", (code, signal) => {
      appendText("stdout", stdoutDecoder.end(), 0);
      appendText("stderr", stderrDecoder.end(), 0);
      diagnostics.code = typeof code === "number" ? code : null;
      diagnostics.signal = signal ?? null;
      if (spawnError) return void finish(null, spawnError);
      if (diagnostics.stdout_overflow) return void finish(null, new Error("invalid process completion"));
      let payload;
      try { payload = JSON.parse(stdout); } catch (error) { return void finish(null, error); }
      if (payload === null || Array.isArray(payload) || typeof payload !== "object")
        return void finish(null, new Error("invalid JSON receipt"));
      if (payload.ok === false && typeof payload.error === "string")
        diagnostics.reported_error = diagnosticTail(payload.error);
      if (code !== 0 || signal || payload.ok !== true)
        return void finish(null, new Error("invalid process completion"));
      return void finish(payload, null);
    });
  });
}

export async function logRequestFailure({ stateDir, method, path, host, origin, sessionPresent, sessionLength, status, error }) {
  const record = {
    type: "prep-request-failure", at: new Date().toISOString(),
    method: String(method ?? ""), path: redactDiagnostics(path), host: redactDiagnostics(host), origin: redactDiagnostics(origin),
    session_present: Boolean(sessionPresent), session_length: Number.isFinite(sessionLength) ? sessionLength : 0,
    status: Number.isInteger(status) ? status : null, error: redactDiagnostics(errorText(error)),
  };
  return writeFailureLog(stateDir, record);
}
