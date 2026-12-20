import { createServer } from "node:http";
import { createHash, createPublicKey, randomBytes, timingSafeEqual, verify } from "node:crypto";
import { access, mkdir, mkdtemp, readdir, readFile, rmdir, unlink, writeFile } from "node:fs/promises";
import { homedir, tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { spawn } from "node:child_process";
import { parseArgs, isDeepStrictEqual } from "node:util";
import { runPrepProcess, PrepProcessError, logRequestFailure } from "./prep-process.mjs";
import { createCloudSource } from "./cloud-source.mjs";
import {
  CONTRACT_VERSION, capabilitiesFor, capabilitiesPayload, missingCapabilities,
  platformName, routeEntry,
} from "./contract.mjs";

const root = fileURLToPath(new URL("../", import.meta.url));
const { values } = parseArgs({ options: {
  fixture: { type: "string" }, camera: { type: "string" }, imports: { type: "string" },
  bundles: { type: "string", default: join(root, "dist/workbench-acceptance") },
  "trust-key": { type: "string", multiple: true, default: [] },
  "release-key": { type: "string" },
  "operator-confirmation": { type: "string" },
  "prep-python": { type: "string" },
  "prep-state": { type: "string" },
  "prep-fixture": { type: "boolean", default: false },
  images: { type: "string" },
  "native-host-fixture": { type: "boolean", default: false },
  "native-policy": { type: "string" },
  "web-dist": { type: "string" },
  platform: { type: "string" },
  "capabilities-file": { type: "string" },
  "diagnostics-dir": { type: "string" },
  label: { type: "string", default: "0.5.2.1 · 2026-12-20" },
  public: { type: "boolean", default: false },
  port: { type: "string", default: "0" },
}});
const port = Number(values.port);
if (Boolean(values.fixture) === Boolean(values.camera) || !/^\d+$/.test(values.port) ||
    !Number.isInteger(port) || port > 65535 || (port > 0 && port < 1024)) {
  throw new Error("Use one of --fixture or --camera, with an optional local port");
}
if (values["native-host-fixture"] && !values.fixture) throw new Error("Host native fixtures cannot target a camera");
if (values["prep-fixture"] && !values.fixture) throw new Error("Preparation fixture requires --fixture");
const target = values.fixture ? ["--fixture", resolve(values.fixture)] : ["--camera", values.camera];
const imports = resolve(values.imports ?? join(homedir(), "Library/Application Support/Action5 Workbench/Packages"));
const prepPython = values["prep-python"] ?? process.env.A5_PREP_PYTHON ?? process.env.A5_PYTHON ?? "python3";
const prepState = resolve(values["prep-state"] ?? process.env.A5_PREP_STATE_DIR ??
  (values.fixture ? join(tmpdir(), `a5-workbench-prep-${process.pid}`) :
    join(homedir(), "Library/Application Support/Action5 Workbench/Prep")));
const prepImages = resolve(values.images ?? process.env.A5_IMAGES_DIR ??
  join(homedir(), "Library/Application Support/Action5 Workbench/Images"));
const bundles = resolve(values.bundles);
const platform = platformName(values.platform);
const capabilityOverrides = values["capabilities-file"]
  ? JSON.parse(await readFile(resolve(values["capabilities-file"]), "utf8"))
  : {};
const capabilities = capabilitiesFor(platform, capabilityOverrides);
const webRoot = values["web-dist"] ? resolve(values["web-dist"]) : join(root, "workbench/web");
let webDist = null;
try {
  const manifest = JSON.parse(await readFile(join(webRoot, "manifest.json"), "utf8"));
  if (typeof manifest.web_dist_sha256 === "string") webDist = manifest.web_dist_sha256;
} catch { /* A source tree without a built web-dist has no hash to report. */ }
const diagnosticsDir = resolve(values["diagnostics-dir"] ?? join(prepState, "diagnostics"));
const cloudCacheDir = join(prepState, "cloud");
const profile = JSON.parse(await readFile(join(root, "foundation/runtime/profile.json"), "utf8")).id;
let releaseKey = null, releasePem = null;
const releaseSignature = join(bundles, "build.json.sig");
let signedDefaults = false;
try { await access(releaseSignature); signedDefaults = true; } catch {}
if (signedDefaults || values["release-key"]) {
  const pem = values["release-key"] ?? join(root, "workbench/release-public.pem");
  releasePem = pem;
  releaseKey = createPublicKey(await readFile(pem));
  if (releaseKey.asymmetricKeyType !== "ed25519") throw new Error("Expected Ed25519 release key");
}
const keys = await Promise.all(values["trust-key"].map(async file => {
  const key = createPublicKey(await readFile(file));
  if (key.asymmetricKeyType !== "ed25519") throw new Error("Import trust requires an Ed25519 public key");
  return key;
}));
if (releaseKey) keys.push(releaseKey);

let signedTargetPolicy = null, signedPreviewPolicy = null;
async function verifyDefaults(selected = null) {
  if (!releaseKey) return;
  const [raw, signature] = await Promise.all([
    readFile(join(bundles, "build.json")), readFile(releaseSignature),
  ]);
  if (signature.length !== 64 || !verify(null, raw, releaseKey, signature))
    throw new Error("Default package manifest signature differs");
  const build = JSON.parse(raw);
  signedTargetPolicy = build.target_test_policy ?? null;
  signedPreviewPolicy = build.phase_b_policy ?? null;
  for (const [name, digest] of Object.entries(build.artifacts)) {
    if (!/^(a5-foundation|a5CLI)-[A-Za-z0-9.-]+[.]tar[.]gz$/.test(name))
      throw new Error("Unexpected default package filename");
    const id = name.startsWith("a5-foundation") ? "foundation" : "a5CLI";
    if (selected && !selected.includes(id)) continue;
    const file = join(bundles, name);
    const [contents, proof] = await Promise.all([readFile(file), readFile(file + ".sig")]);
    if (createHash("sha256").update(contents).digest("hex") !== digest ||
        proof.length !== 64 || !verify(null, contents, releaseKey, proof))
      throw new Error("Default package digest or signature differs");
  }
}
await verifyDefaults();
let targetTest = null;
try { await access(join(scriptsPath(), "target-test.json")); targetTest = true; } catch {}
function scriptsPath() { return join(root, "workbench"); }
let hasPreviewConfig=false;try {await access(join(root,"workbench/phase-b-preview.json"));hasPreviewConfig=true;}catch{}
if ((hasPreviewConfig||signedPreviewPolicy)&&!targetTest)throw new Error("Phase B policy requires a signed test candidate");
if (signedTargetPolicy && !targetTest) throw new Error("Signed TARGET TEST policy exists but its config is missing");
if (targetTest && !signedTargetPolicy) throw new Error("Target-test config is not bound to the signed default packages");
if (targetTest) {
  const gateArgs = ["-I", "-B", join(root,"workbench/target_gate.py"), "--root", root];
  if (values.camera) {
    if (!values["operator-confirmation"]) throw new Error("TARGET TEST requires explicit operator confirmation; use Start-Camera.command");
    gateArgs.push("--camera",values.camera.toUpperCase(),"--receipt",resolve(values["operator-confirmation"]),"--parent-pid",String(process.ppid));
  }
  if (values["native-host-fixture"] || values["native-policy"]) throw new Error("Phase A forbids native adapters and SDK installation");
  const validated = await new Promise((resolveGate,rejectGate)=> {
    const child=spawn(process.env.A5_PYTHON ?? "python3",gateArgs,{stdio:["ignore","pipe","pipe"]});let out="",err="";
    child.stdout.on("data",v=>out+=v);child.stderr.on("data",v=>err+=v);
    child.on("error",rejectGate);child.on("close",code=>code?rejectGate(new Error(err||"Invalid target-test confirmation")):resolveGate(JSON.parse(out)));
  });
  if (!isDeepStrictEqual(validated.policy,signedTargetPolicy)) throw new Error("Target-test signed policies differ");
  if (!isDeepStrictEqual(validated.preview_policy,signedPreviewPolicy)) throw new Error("Phase B signed policies differ");
  targetTest=validated.policy;
}
if (values.public && targetTest) throw new Error("Public Workbench refuses a test candidate");
if (values.public && !signedDefaults) console.warn("Public preview is using unsigned default packages; use a signed candidate for distribution.");


const token = randomBytes(24).toString("hex");
const scripts = join(root, "workbench");
await bootstrapBundledOptional();
const assets = new Map(await Promise.all([
  ["/", "index.html", "text/html"],
  ["/app.js", "app.js", "text/javascript"],
  ["/i18n.js", "i18n.js", "text/javascript"],
  ["/style.css", "style.css", "text/css"],
].map(async ([route, file, type]) => {
  let data = await readFile(join(webRoot, file), "utf8");
  if (route === "/") data = data.replace("WORKBENCH_SESSION", token).replace("WORKBENCH_BUILD_LABEL", values.label);
  return [route, { data, type }];
})));

function bridge(action, request) {
  return new Promise((resolveResult, reject) => {
    const processHandle = spawn(process.env.A5_PYTHON ?? "python3",
      ["-B", join(scripts, "package_bridge.py"), ...target,
       "--imports", imports, "--bundles", resolve(values.bundles),
       ...(targetTest && values.camera ? ["--operator-confirmation",resolve(values["operator-confirmation"]),"--confirmation-parent",String(process.ppid)] : []),
       ...(values.public ? [] : [...values["trust-key"], ...(releasePem ? [releasePem] : [])].flatMap(file => ["--trust-key",resolve(file)])),
       ...(values["native-host-fixture"] ? ["--native-host-fixture"] : []),
       ...(values["native-policy"] ? ["--native-policy",resolve(values["native-policy"])] : []), action],
      { stdio: ["pipe", "pipe", "pipe"], timeout: 220_000, env: { ...process.env, A5_NATIVE_OWNER_PID: String(process.pid) } });
    let output = "", stderr = "";
    processHandle.stdout.on("data", data => {
      output += data.toString();
      if (output.length > 128_000) processHandle.kill();
    });
    processHandle.stderr.on("data", data => { stderr = (stderr + data.toString()).slice(-400); });
    processHandle.stdin.on("error", () => {});
    processHandle.stdin.end(request === undefined ? "" : JSON.stringify(request));
    processHandle.on("error", reject);
    processHandle.on("close", () => {
      let result;
      try { result = JSON.parse(output); }
      catch { return reject(new Error(stderr || "Package bridge returned no receipt")); }
      if (!result.ok) return reject(new Error(result.error));
      return resolveResult(result.result);
    });
  });
}

function prepBridge(action, payload = {}) {
  // A fixture is explicit and uses a separate bridge.  The normal bridge is
  // never invoked by an offline Workbench, which keeps browser tests unable to
  // enumerate USB/ADB or open an EDL session.
  if (values.fixture && !values["prep-fixture"])
    return Promise.resolve({ ok: true, inventory: { mode: "fixture" },
      state: { phase: "offline", next: "离线验证" }, materials: { ready: false,
        ready_for_default: false, ready_for_full: false },
      dependencies: { pyusb: false, edlclient: false, adb: false }, restore: { available: false } });
  if (targetTest) return Promise.reject(new Error("Phase A forbids USB preparation/EDL actions"));
  const args = ["-B", join(root, values["prep-fixture"] ? "foundation/prep/fixture_bridge.py" : "foundation/prep/bridge.py"), action,
    "--state-dir", prepState, "--images-dir", prepImages];
  if (action === "unlock" && payload.serial) args.push("--serial", payload.serial);
  if (action === "unlock" && payload.expected_route) args.push("--expected-route", payload.expected_route);
  if (action === "route") {
    if (typeof payload.route !== "string") return Promise.reject(new Error("路线标识无效。"));
    args.push("--route", payload.route);
  }
  if (action === "unlock") {
    args.push(payload.include_userdata ? "--include-userdata" : "--skip-userdata");
    if (payload.include_userdata) args.push("--confirm-userdata", payload.confirm_userdata);
  }
  if (action === "verify-boot") args.push("--timeout", String(payload.timeout ?? 120));
  if (action === "repair" && payload.serial) args.push("--confirm-serial", payload.serial);
  if (action === "restore") {
    args.push("--mode", payload.mode ?? "session", payload.include_userdata ? "--include-userdata" : "--skip-userdata");
    if (payload.original_manifest) args.push("--original-manifest", payload.original_manifest);
    if (payload.plan_sha256) args.push("--plan-sha256", payload.plan_sha256);
    if (payload.include_userdata && payload.confirm_userdata) args.push("--confirm-userdata", payload.confirm_userdata);
    if (payload.yes === true) args.push("--yes");
  }
  const timeout = action === "unlock" || action === "verify-boot" || action === "repair" || (action === "restore" && payload.yes === true)
    ? 300_000 : 30_000;
  return runPrepProcess({ python: prepPython, args, action, stateDir: prepState, timeout,
    env: { ...process.env, A5_PREP_PYTHON: prepPython, A5_EDL_PYTHON: prepPython,
           A5_IMAGES_DIR: prepImages, A5_PREP_STATE_DIR: prepState } });
}

const restorePlans = new Map();
async function prepareAction(action, request) {
  if (targetTest) throw new Error("Phase A forbids USB preparation/EDL actions");
  if (action === "route") {
    const snapshot = await prepBridge("status");
    const route = request.route;
    if (typeof route !== "string" || !snapshot.routes?.some(item => item?.id === route))
      throw new Error("请选择工作台列出的路线。");
    // Restore plans bind the route and material state that was displayed.
    restorePlans.clear();
    return prepBridge("route", { route });
  }
  if (action === "identify" || action === "reset") return prepBridge(action);
  if (action === "unlock") {
    const snapshot = await prepBridge("status");
    // 9008 exposes the camera serial directly.  Accept that single EDL target
    // as the identity after the UI confirms it; normal-USB identify is only an
    // optional pre-binding, not a mandatory step.
    const edlSerial = snapshot.inventory?.edl?.[0]?.serial;
    const serial = edlSerial || snapshot.state?.serial;
    const selectedRoute = snapshot.route?.id;
    if (!serial) throw new Error("没有检测到唯一的 9008 相机，请重新连接深刷线。");
    if (request.confirm !== serial || (request.serial && request.serial !== serial)) {
      throw new Error("确认的相机序列号与当前 9008 设备不一致。");
    }
    if (request.route !== undefined && request.route !== selectedRoute)
      throw new Error("页面显示的准备路线已变化；请刷新后重新确认。\n");
    if (Object.hasOwn(request, "include_userdata") && typeof request.include_userdata !== "boolean")
      throw new Error("include_userdata 必须是布尔值。");
    const includeUserdata = request.include_userdata === true;
    if (snapshot.route?.devinfo_mode === "minimal-unlock" && includeUserdata)
      throw new Error("自研工程路线固定保留 userdata，不能加入 userdata 写入。");
    const materialsReady = includeUserdata ? snapshot.materials?.ready_for_full :
      (snapshot.materials?.ready_for_default ?? snapshot.materials?.ready);
    if (!materialsReady) throw new Error("所选 userdata 写入方式的工程材料未就绪；不会打开 9008 会话或写入相机。");
    if (includeUserdata && request.confirm_userdata !== serial)
      throw new Error("写入 userdata 需要单独确认相机序列号。");
    const receipt = await prepBridge("unlock", { serial, include_userdata: includeUserdata,
      confirm_userdata: request.confirm_userdata, expected_route: selectedRoute });
    return { ...receipt, complete: false, boot_verification: receipt.boot_verification || { status: "pending" } };
  }
  if (action === "verify-boot") return prepBridge("verify-boot", { timeout: request.timeout ?? 120 });
  if (action === "repair") {
    const serial = (await prepBridge("status")).state?.serial;
    if (!serial || request.serial !== serial || request.confirm !== serial)
      throw new Error("修复确认与已记录的相机序列号不一致。");
    return prepBridge("repair", { serial });
  }
  if (action === "restore") {
    const mode = request.mode === "stock" ? "stock" : request.mode === "session" ? "session" : null;
    if (!mode) throw new Error("恢复模式必须是 session 或 stock。");
    if (Object.hasOwn(request, "include_userdata") && typeof request.include_userdata !== "boolean")
      throw new Error("include_userdata 必须是布尔值。");
    const includeUserdata = request.include_userdata === true;
    const currentSerial = includeUserdata ? (await prepBridge("status")).state?.serial : null;
    if (includeUserdata && (!currentSerial || request.confirm_userdata !== currentSerial))
      throw new Error("恢复 userdata 需要再次输入已记录的相机序列号。");
    const params = { mode, include_userdata: includeUserdata,
      original_manifest: request.original_manifest || null };
    if (mode === "stock" && !params.original_manifest)
      throw new Error("原厂恢复需要选择本机自己的原始材料清单。");
    if (request.yes !== true) {
      const result = await prepBridge("restore", { ...params, yes: false });
      const digest = result.plan?.plan_sha256;
      if (!/^[a-f0-9]{64}$/.test(digest || "")) throw new Error("恢复计划缺少 SHA-256。");
      restorePlans.set(digest, { params, plan: result.plan });
      return result;
    }
    if (request.confirm !== "RESTORE") throw new Error("恢复确认缺失。");
    const cached = restorePlans.get(request.plan_sha256);
    if (!cached || !isDeepStrictEqual(cached.params, params))
      throw new Error("恢复计划已变化或不属于本次工作台；请重新生成计划。");
    restorePlans.delete(request.plan_sha256);
    const result = await prepBridge("restore", { ...params, yes: true, plan_sha256: request.plan_sha256,
      confirm_userdata: includeUserdata ? request.confirm_userdata : undefined });
    return { ...result, complete: false, boot_verification: result.boot_verification || { status: "pending" } };
  }
  throw new Error("Unsupported preparation action");
}

async function body(request, max) {
  if (Number(request.headers["content-length"] ?? 0) > max) throw new Error("Request is too large");
  const chunks = [];
  let total = 0;
  for await (const chunk of request) {
    total += chunk.length;
    if (total > max) throw new Error("Request is too large");
    chunks.push(chunk);
  }
  return Buffer.concat(chunks);
}

async function readJson(request, max = 16 * 1024) {
  if (request.headers["content-type"]?.split(";", 1)[0] !== "application/json")
    throw new Error("Expected JSON request");
  return JSON.parse((await body(request, max)).toString("utf8"));
}

async function saveDiagnostics(request) {
  const report = await readJson(request, 1024 * 1024);
  if (!report || typeof report !== "object" || Array.isArray(report))
    throw new Error("Diagnostics report must be a JSON object");
  await mkdir(diagnosticsDir, { recursive: true });
  const stamp = new Date().toISOString().replace(/[:.]/g, "-");
  const name = `action5-workbench-diagnostics-${stamp}.json`;
  const file = join(diagnosticsDir, name);
  await writeFile(file, JSON.stringify(report, null, 2), { mode: 0o600 });
  return { ok: true, name, path: file };
}

function errorCodeFor(status, message) {
  const text = String(message || "");
  if (/Invalid loopback/.test(text)) return "invalid_loopback";
  if (/Invalid Workbench session/.test(text)) return "invalid_session";
  if (/Invalid path/.test(text)) return "invalid_path";
  if (/route is unavailable|resource is unavailable/.test(text)) return "route_unavailable";
  if (/另一个操作尚未完成/.test(text)) return "operation_busy";
  if (status === 404) return "route_unavailable";
  return "operation_failed";
}

async function importPackage(request) {
  if (!keys.length) throw new Error("启动工作台时需要指定用于导入的开发者公钥。");
  if (request.headers["content-type"] !== "application/octet-stream")
    throw new Error("Choose a local capability archive");
  const field = request.headers["x-a5-signature"] ?? "";
  if (typeof field !== "string" || !/^[A-Za-z0-9+/]{86}==$/.test(field))
    throw new Error("需要选择与能力包配套的 Ed25519 签名文件。");
  const contents = await body(request, 16 * 1024 * 1024);
  const signature = Buffer.from(field, "base64");
  if (!keys.some(key => verify(null, contents, key, signature)))
    throw new Error("验签失败。请核对能力包、签名和受信公钥。");
  const digest = createHash("sha256").update(contents).digest("hex");
  const directory = await mkdtemp(join(tmpdir(), "a5-import-"));
  const file = join(directory, "capability.tar.gz");
  try {
    await writeFile(file, contents, { mode: 0o600, flag: "wx" });
    return await bridge("import", { file, sha256: digest, signature: field });
  } finally {
    await unlink(file).catch(() => {});
    await rmdir(directory);
  }
}

async function importBundledOptional(request) {
  if (targetTest) throw new Error("Test candidates must import optional packages through their signed cohort");
  const body = await readJson(request);
  const id = body.id;
  if (!["photo-enhance", "devtools-ui"].includes(id)) throw new Error("Unsupported bundled optional capability");
  const directory = join(bundles, "optional");
  const names = (await readdir(directory)).filter(name => (name.startsWith(id + "-") || name.startsWith("a5-" + id + "-")) && /[.]tar[.]gz$/.test(name));
  if (names.length !== 1) throw new Error("Bundled optional capability is missing or ambiguous: " + id);
  const file = join(directory, names[0]);
  const [contents, signature] = await Promise.all([readFile(file), readFile(file + ".sig")]);
  if (!keys.some(key => verify(null, contents, key, signature))) throw new Error("Bundled optional capability signature is not trusted");
  const digest = createHash("sha256").update(contents).digest("hex");
  return bridge("import", { file, sha256: digest, signature: signature.toString("base64") });
}

async function applyPlan(values) {
  if (values.action === "install") {
    const plan = await bridge("plan", values);
    if (plan.token !== values.token) throw new Error("安装方案已变化，请重新确认。");
    if (plan.domain === "native") return bridge("apply", values);
    await verifyDefaults(plan.packages);
    for (const id of ["photo-enhance", "devtools-ui"]) {
      const sha = plan.fingerprints[id];
      if (!sha) continue;
      if (!/^[a-f0-9]{64}$/.test(sha)) throw new Error("导入包记录无效。");
      const file = join(imports, sha + ".tar.gz");
      const [contents, signature] = await Promise.all([readFile(file), readFile(file + ".sig")]);
      if (createHash("sha256").update(contents).digest("hex") !== sha ||
          !keys.some(key => verify(null, contents, key, signature))) {
        throw new Error("安装前验签失败。请重新导入能力包。");
      }
    }
  }
  return bridge("apply", values);
}

function versionParts(value) {
  return String(value || "0").split(".").map(part => Number.parseInt(part, 10) || 0);
}
function compareVersions(left, right) {
  const a = versionParts(left), b = versionParts(right);
  for (let index = 0; index < Math.max(a.length, b.length); index += 1) {
    const difference = (a[index] || 0) - (b[index] || 0);
    if (difference) return difference;
  }
  return 0;
}

/**
 * Make the optional packages shipped inside the DMG directly usable without
 * the old "import bundled" detour. The APK has the same behavior in
 * PackageService.available(); macOS keeps the package lifecycle in Python, so
 * bootstrap the signed bundle into the local imports directory when it is
 * newer than what the user already has.
 */
async function cloudSelectionState() {
  try {
    const current = await bridge("state");
    const local = {};
    const installed = {};
    for (const [id, entry] of Object.entries(current.available || {})) {
      if (entry?.version) local[id] = entry.version;
    }
    for (const [id, entry] of Object.entries(current.installed || {})) {
      const version = typeof entry === "string" ? entry : entry?.version;
      if (version) installed[id] = version;
    }
    return { local, installed };
  } catch {
    return { local: {}, installed: {} };
  }
}

async function cloudImportArchive({ contents, signature }) {
  const sha256 = createHash("sha256").update(contents).digest("hex");
  const directory = await mkdtemp(join(tmpdir(), "a5-cloud-import-"));
  const file = join(directory, "capability.tar.gz");
  try {
    await writeFile(file, contents, { mode: 0o600, flag: "wx" });
    return await bridge("import", { file, sha256, signature });
  } finally {
    await unlink(file).catch(() => {});
    await rmdir(directory).catch(() => {});
  }
}

const cloudSource = createCloudSource({
  profile,
  publicKeyPem: await readFile(join(root, "workbench/capability-release-public.pem")),
  cacheDir: cloudCacheDir,
  importArchive: cloudImportArchive,
});

async function cloudCheck() {
  const selection = await cloudSelectionState();
  return cloudSource.check({ local: selection.local, installed: selection.installed });
}

async function cloudStatus() {
  const selection = await cloudSelectionState();
  return cloudSource.status(selection.local, selection.installed);
}

async function cloudImport(id) {
  if (typeof id !== "string" || !id) throw new Error("缺少能力包 id");
  const selection = await cloudSelectionState();
  return cloudSource.importPackage(id, selection);
}

async function bootstrapBundledOptional() {
  // Fixture acceptance deliberately starts with an empty import set; real
  // camera sessions get the DMG-shipped optional packages directly.
  if (targetTest || values.fixture) return;
  const directory = join(bundles, "optional");
  let names = [];
  try { names = await readdir(directory); } catch { return; }
  for (const id of ["photo-enhance", "devtools-ui"]) {
    const prefix = `a5-${id}-`;
    const candidates = names
      .filter(name => name.startsWith(prefix) && name.endsWith(".tar.gz"))
      .sort();
    if (!candidates.length) continue;
    const name = candidates.at(-1);
    const match = name.match(new RegExp(`^a5-${id}-([0-9.]+)-`));
    if (!match) continue;
    const bundledVersion = match[1];
    let importedVersion = "0.0.0";
    try {
      importedVersion = JSON.parse(await readFile(join(imports, `${id}.json`), "utf8")).version || "0.0.0";
    } catch { /* not imported yet */ }
    if (compareVersions(bundledVersion, importedVersion) <= 0) continue;
    const file = join(directory, name);
    const [contents, signature] = await Promise.all([readFile(file), readFile(file + ".sig")]);
    if (!keys.some(key => verify(null, contents, key, signature))) {
      console.warn(`Not bootstrapping ${id}: bundled signature is not trusted`);
      continue;
    }
    const sha256 = createHash("sha256").update(contents).digest("hex");
    try {
      await bridge("import", { file, sha256, signature: signature.toString("base64") });
      console.error(`Bootstrapped bundled optional package ${id} ${bundledVersion}`);
    } catch (error) {
      console.warn(`Could not bootstrap ${id}: ${error.message}`);
    }
  }
}

let authority, writing = false;
const server = createServer(async (req, res) => {
  res.setHeader("Cache-Control", "no-store");
  res.setHeader("X-Content-Type-Options", "nosniff");
  res.setHeader("Content-Security-Policy", "default-src 'self'; base-uri 'none'; frame-ancestors 'none'");
  res.setHeader("Referrer-Policy", "no-referrer");
  function respond(code, result, errorCode) {
    const payload = { ...result, contract_version: CONTRACT_VERSION };
    if (code >= 400 && !payload.code) payload.code = errorCode || errorCodeFor(code, result?.error);
    if (code >= 400) {
      const sessionHeader = req.headers["x-a5-session"];
      void logRequestFailure({ stateDir: prepState, method: req.method,
        path: (req.url || "").split("?")[0], host: req.headers.host || "",
        origin: req.headers.origin || "", sessionPresent: typeof sessionHeader === "string",
        sessionLength: typeof sessionHeader === "string" ? sessionHeader.length : 0,
        status: code, error: result }).catch(() => {});
    }
    res.writeHead(code, { "content-type": "application/json; charset=utf-8" });
    res.end(JSON.stringify(payload));
  }
  if (req.headers.host !== authority || (req.headers.origin && req.headers.origin !== `http://${authority}`))
    return respond(403, { error: "Invalid loopback request" });
  if (!req.url?.startsWith("/") || req.url.startsWith("//")) return respond(400, { error: "Invalid path" });
  const route = new URL(req.url, `http://${authority}`).pathname;
  const asset = assets.get(route);
  if (req.method === "GET" && asset) {
    res.writeHead(200, { "content-type": asset.type + "; charset=utf-8" });
    return res.end(asset.data);
  }
  if (req.method === "GET" && route === "/favicon.ico") {
    res.writeHead(204);
    return res.end();
  }
  if (!route.startsWith("/api/")) return respond(404, { error: "This Workbench resource is unavailable" });
  const provided = Buffer.from(typeof req.headers["x-a5-session"] === "string" ? req.headers["x-a5-session"] : "");
  if (provided.length !== token.length || !timingSafeEqual(provided, Buffer.from(token))) {
    return respond(403, { error: "Invalid Workbench session" });
  }
  const action = route.slice("/api/".length);
  const prepareRoute = route.startsWith("/api/prepare");
  const prepareName = prepareRoute ? action.slice("prepare".length).replace(/^\//, "") : "";
  const entry = routeEntry(req.method, route);
  if (!entry) return respond(404, { error: "This Workbench route is unavailable" });
  const missing = missingCapabilities(entry, capabilities);
  if (missing.length) {
    return respond(404, { error: `This platform does not provide: ${missing.join(", ")}`,
      code: "capability_unavailable", missing_capabilities: missing });
  }
  const mutating = entry.mutating === true;
  if (action === "capabilities") {
    return respond(200, capabilitiesPayload({ platform, appVersion: values.label, capabilities, webDist }));
  }
  if (action === "shutdown") {
    if (writing) return respond(409, { error: "另一个操作尚未完成，暂时不能退出。" });
    respond(200, { ok: true, message: "工作台已退出。" });
    server.close();
    setTimeout(() => process.exit(0), 150);
    return;
  }
  if (writing && mutating) return respond(409, { error: "另一个操作尚未完成。" });
  if (mutating) writing = true;
  try {
    if (targetTest && ["engineering","native-log"].includes(action)) throw new Error("Phase A permits only four-package migration/rollback");
    const result = action === "cloud/status" ? await cloudStatus() :
      action === "cloud/check" ? await cloudCheck() :
      action === "cloud/import" ? await cloudImport((await readJson(req)).id) :
      action === "cloud/clear-cache" ? (await cloudSource.clear(), { ok: true }) :
      action === "import" ? await importPackage(req) :
      action === "import-bundled" ? await importBundledOptional(req) :
      action === "apply" ? await applyPlan(await readJson(req)) :
      action === "diagnostics" ? await saveDiagnostics(req) :
      action === "prepare" ? await prepBridge("status") :
      action === "prepare/usb-state" ? await prepBridge("usb-state") :
      prepareRoute ? await prepareAction(prepareName, await readJson(req)) :
      await bridge(action, ["plan", "apply", "engineering", "native-log"].includes(action) ? await readJson(req) : undefined);
    return respond(200, action === "state" && targetTest ? {...result,targetTest,previewPolicy:signedPreviewPolicy,previewSessionActive:false} : result);
  } catch (error) {
    const message = error.message === "invalid journal scope"
      ? "该能力包没有由本工作台保存的回退历史；先卸载，或使用有历史记录的更新后再回退。"
      : error.message;
    return respond(400, { error: message, ...(error instanceof PrepProcessError ?
      { diagnostics: error.diagnostics, log_path: error.logPath, outcome: "needs-check" } : {}) });
  } finally {
    if (mutating) writing = false;
  }
});
server.requestTimeout = 225_000;
server.listen(port, "127.0.0.1", () => {
  authority = `127.0.0.1:${server.address().port}`;
  process.stdout.write(`http://${authority}/\n`);
});

// Fixture worker ownership ends with this Workbench instance; no camera side effects.
for (const signal of ["SIGTERM","SIGINT"]) process.on(signal, async () => {
  server.close();
  if (values.fixture && !targetTest) await bridge("native-stop").catch(() => {});
  process.exit(0);
});
