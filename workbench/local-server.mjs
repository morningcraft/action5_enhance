import { createServer } from "node:http";
import { createHash, createPublicKey, randomBytes, timingSafeEqual, verify } from "node:crypto";
import { access, mkdtemp, readdir, readFile, rmdir, unlink, writeFile } from "node:fs/promises";
import { homedir, tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { spawn } from "node:child_process";
import { parseArgs, isDeepStrictEqual } from "node:util";

const root = fileURLToPath(new URL("../", import.meta.url));
const { values } = parseArgs({ options: {
  fixture: { type: "string" }, camera: { type: "string" }, imports: { type: "string" },
  bundles: { type: "string", default: join(root, "dist/workbench-acceptance") },
  "trust-key": { type: "string", multiple: true, default: [] },
  "release-key": { type: "string" },
  "operator-confirmation": { type: "string" },
  "prep-python": { type: "string" },
  "prep-state": { type: "string" },
  images: { type: "string" },
  "native-host-fixture": { type: "boolean", default: false },
  "native-policy": { type: "string" },
  label: { type: "string", default: "1.1.0-rc.1" },
  public: { type: "boolean", default: false },
  port: { type: "string", default: "0" },
}});
const port = Number(values.port);
if (Boolean(values.fixture) === Boolean(values.camera) || !/^\d+$/.test(values.port) ||
    !Number.isInteger(port) || port > 65535 || (port > 0 && port < 1024)) {
  throw new Error("Use one of --fixture or --camera, with an optional local port");
}
if (values["native-host-fixture"] && !values.fixture) throw new Error("Host native fixtures cannot target a camera");
const target = values.fixture ? ["--fixture", resolve(values.fixture)] : ["--camera", values.camera];
const imports = resolve(values.imports ?? join(homedir(), "Library/Application Support/Action5 Workbench/Packages"));
const prepPython = values["prep-python"] ?? process.env.A5_PREP_PYTHON ?? process.env.A5_PYTHON ?? "python3";
const prepState = resolve(values["prep-state"] ?? process.env.A5_PREP_STATE_DIR ??
  join(homedir(), "Library/Application Support/Action5 Workbench/Prep"));
const prepImages = resolve(values.images ?? process.env.A5_IMAGES_DIR ??
  join(homedir(), "Library/Application Support/Action5 Workbench/Images"));
const bundles = resolve(values.bundles);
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
const assets = new Map(await Promise.all([
  ["/", "index.html", "text/html"],
  ["/app.js", "app.js", "text/javascript"],
  ["/style.css", "style.css", "text/css"],
].map(async ([route, file, type]) => {
  let data = await readFile(join(scripts, "web", file), "utf8");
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
  // Offline Workbench must never enumerate or command physical USB/ADB devices.
  if (values.fixture || targetTest) {
    if (action !== "status") return Promise.reject(new Error("模拟设备不访问物理 USB；设备准备请使用相机模式。"));
    return Promise.resolve({ ok: true, inventory: { mode: "fixture" },
      state: { phase: "offline", next: "离线验证" }, materials: { ready: false },
      dependencies: { pyusb: false, edlclient: false, adb: false }, restore: { available: false } });
  }
  return new Promise((resolveResult, reject) => {
    const args = ["-B", join(root, "foundation/prep/bridge.py"), action,
      "--state-dir", prepState, "--images-dir", prepImages];
    if (action === "unlock" && payload.serial) args.push("--serial", payload.serial);
    if (action === "restore" && payload.yes === true) args.push("--yes");
    const timeout = action === "unlock" || (action === "restore" && payload.yes === true)
      ? 300_000 : 30_000;
    const child = spawn(prepPython, args, {
      env: { ...process.env, A5_PREP_PYTHON: prepPython, A5_EDL_PYTHON: prepPython,
             A5_IMAGES_DIR: prepImages, A5_PREP_STATE_DIR: prepState },
      stdio: ["ignore", "pipe", "pipe"], timeout,
    });
    let output = "", stderr = "";
    child.stdout.on("data", data => {
      output += data.toString();
      if (output.length > 256_000) child.kill();
    });
    child.stderr.on("data", data => { stderr = (stderr + data.toString()).slice(-800); });
    child.on("error", reject);
    child.on("close", () => {
      let result;
      try { result = JSON.parse(output); }
      catch { return reject(new Error(stderr || "设备准备工具没有返回 JSON 回执。")); }
      if (!result.ok) return reject(new Error(result.error || "设备准备操作失败。"));
      return resolveResult(result);
    });
  });
}

async function prepareAction(action, values) {
  if (targetTest) throw new Error("Phase A forbids USB preparation/EDL actions");
  if (action === "identify" || action === "reset") return prepBridge(action);
  if (action === "unlock") {
    const snapshot = await prepBridge("status");
    const serial = snapshot.state?.serial;
    if (!serial) throw new Error("请先在普通 USB 模式下确认相机身份。");
    if (!snapshot.materials?.ready) throw new Error("工程材料未就绪；不会打开 9008 会话或写入相机。");
    if (values.confirm !== serial || values.serial !== serial) {
      throw new Error("解锁确认与已记录的相机序列号不一致。");
    }
    return prepBridge("unlock", { serial });
  }
  if (action === "restore") {
    if (values.yes === true && values.confirm !== "RESTORE") throw new Error("恢复确认缺失。");
    return prepBridge("restore", { yes: values.yes === true });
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

async function readJson(request) {
  if (request.headers["content-type"]?.split(";", 1)[0] !== "application/json")
    throw new Error("Expected JSON request");
  return JSON.parse((await body(request, 16 * 1024)).toString("utf8"));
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

let authority, writing = false;
const server = createServer(async (req, res) => {
  res.setHeader("Cache-Control", "no-store");
  res.setHeader("X-Content-Type-Options", "nosniff");
  res.setHeader("Content-Security-Policy", "default-src 'self'; base-uri 'none'; frame-ancestors 'none'");
  res.setHeader("Referrer-Policy", "no-referrer");
  function respond(code, result) {
    res.writeHead(code, { "content-type": "application/json; charset=utf-8" });
    res.end(JSON.stringify(result));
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
  const provided = Buffer.from(typeof req.headers["x-a5-session"] === "string" ? req.headers["x-a5-session"] : "");
  if (provided.length !== token.length || !timingSafeEqual(provided, Buffer.from(token))) {
    return respond(403, { error: "Invalid Workbench session" });
  }
  const action = route.slice("/api/".length);
  const prepareRoute = route.startsWith("/api/prepare");
  const prepareName = prepareRoute ? action.slice("prepare".length).replace(/^\//, "") : "";
  const allowed = route.startsWith("/api/") && (
    (req.method === "GET" && (action === "state" || action === "prepare")) ||
    (req.method === "POST" && (["plan", "apply", "import", "import-bundled", "engineering", "recover", "native-log"].includes(action) ||
      (prepareRoute && ["identify", "unlock", "restore", "reset"].includes(prepareName) &&
       route === "/api/prepare/" + prepareName))));
  if (!allowed) return respond(404, { error: "This Workbench route is unavailable" });
  const mutating = ["apply", "import", "import-bundled", "engineering", "recover"].includes(action) ||
    (prepareRoute && prepareName);
  if (writing && mutating) return respond(409, { error: "另一个操作尚未完成。" });
  if (mutating) writing = true;
  try {
    if (targetTest && ["engineering","native-log"].includes(action)) throw new Error("Phase A permits only four-package migration/rollback");
    const result = action === "import" ? await importPackage(req) :
      action === "import-bundled" ? await importBundledOptional(req) :
      action === "apply" ? await applyPlan(await readJson(req)) :
      action === "prepare" ? await prepBridge("status") :
      prepareRoute ? await prepareAction(prepareName, await readJson(req)) :
      await bridge(action, ["plan", "apply", "engineering", "native-log"].includes(action) ? await readJson(req) : undefined);
    return respond(200, action === "state" && targetTest ? {...result,targetTest,previewPolicy:signedPreviewPolicy,previewSessionActive:false} : result);
  } catch (error) {
    const message = error.message === "invalid journal scope"
      ? "该能力包没有由本工作台保存的回退历史；先卸载，或使用有历史记录的更新后再回退。"
      : error.message;
    return respond(400, { error: message });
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
