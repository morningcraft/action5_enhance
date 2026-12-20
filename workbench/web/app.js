import { initI18n } from "./i18n.js";

const $ = id => document.getElementById(id);
const sessionMeta = document.querySelector('meta[name="a5-session"]');
let session = sessionMeta?.content || "";
const names = {
  foundation: ["Foundation", "启动、依赖与安装恢复"],
  a5CLI: ["a5CLI", "命令行与双屏诊断"],
  "photo-enhance": ["照片强化", "拍照 LUT、机内预览/直出、2x、1:1/2.39:1、JPEG+RAW"],
  "devtools-ui": ["工程界面能力包", "FactoryMode 与二次下拉调试页（安装包）"],
};
// Platform capabilities come from GET /api/capabilities (contract v1).  The
// fallback keeps an older macOS backend fully usable, but no UI branch may
// test the platform name itself.
const FULL_CAPABILITIES = {
  flash: true, edl: true, edlRead: false, edlWrite: false, adb: true, packageImport: true, packageInstall: true,
  nativeExtension: true, shutdown: true, fileImport: true, diagnosticsExport: true,
  download: true, clipboard: true, screenAlwaysOn: false, usbPermissionPrompt: false, cloud: true,
};
let platform = { contract_version: 1, platform: "macos", app_version: "", capabilities: { ...FULL_CAPABILITIES } };
function cap(name) { return platform.capabilities?.[name] === true; }
let state;
let prepare;
let busy = false;
let selected = new Set();
let firstLoad = true;
let pendingPlan;
let pendingRestorePlan;
let usbPollTimer;
let usbPollGeneration = 0;
let usbPollInFlight = false;
let prepareWarning;
let prepareWarningSession;
let lastRawError = "";
let activeMode = "flash";
let modeInitialized = false;
let operationActive = false;
let operationStarted = 0;
let operationTimer;
let operationGeneration = 0;
let cloud = null;
let cloudChecking = false;
let cloudImporting = null;
let cloudStatusLoaded = false;

function packageName(id) { return names[id]?.[0] || id; }
function nativeState() { return state?.native || {}; }
function nativeEntries() {
  const native = nativeState(), available = native.available || {}, installed = native.installed || {};
  const ids = new Set([...Object.keys(available), ...(installed.id ? [installed.id] : Object.keys(installed))]);
  return [...ids].map(id => ({ id, available: available[id], installed: installed.id === id ? installed : typeof installed[id] === "string" ? { id, version: installed[id] } : installed[id], runtime: native.runtime?.packages?.[id] }));
}
function isNative(id) { return nativeEntries().some(entry => entry.id === id); }
function selectedKinds() { return new Set([...selected].map(id => isNative(id) ? "native" : "four")); }

function errorBody(data, text, fallback) {
  if (data && typeof data.error === "string" && data.error) {
    return Object.keys(data).some(key => key !== "error") ? text.trim() : data.error;
  }
  return text.trim() || fallback || "工作台操作失败。";
}

async function apiResponse(action, options = {}) {
  const response = await fetch("/api/" + action, {
    ...options,
    headers: { ...options.headers, "x-a5-session": session },
  });
  const text = await response.text();
  let data;
  try { data = text ? JSON.parse(text) : undefined; } catch { /* Errors may be plain text. */ }
  return { response, data, body: errorBody(data, text, response.statusText) };
}

async function refreshSession() {
  const response = await fetch("/", { cache: "no-store" });
  if (!response.ok) throw new Error(`会话刷新返回 HTTP ${response.status}`);
  const html = await response.text();
  const token = new DOMParser().parseFromString(html, "text/html")
    .querySelector('meta[name="a5-session"]')?.content;
  if (!token) throw new Error("会话刷新页面未提供 Workbench session。");
  session = token;
  if (sessionMeta) sessionMeta.content = token;
}

function expectedNoRoot(error) {
  return /Selected camera|no engineering Root ADB|Root ADB|does not have Root|Waiting for the selected USB camera|no unique ADB transport|未检测到\s*Root\s*ADB|未检测到相机|等待相机连接/i.test(error?.message || "");
}

function apiError(status, body, isWrite) {
  const suffix = isWrite && status === 403
    ? " 未自动重试写入；请刷新页面并检查当前状态。"
    : "";
  return new Error(`API ${status}: ${body}${suffix}`);
}

async function request(action, options = {}) {
  const isRead = (options.method || "GET").toUpperCase() === "GET";
  let result = await apiResponse(action, options);
  if (!result.response.ok && isRead && result.response.status === 403 && result.data?.error === "Invalid Workbench session") {
    try {
      await refreshSession();
      result = await apiResponse(action, options);
    } catch (error) {
      const failure = apiError(403, result.body, false);
      failure.message += `（刷新会话失败：${error.message}）`;
      message(failure.message, true);
      throw failure;
    }
  }
  if (!result.response.ok) {
    const failure = apiError(result.response.status, result.body, !isRead);
    if (!expectedNoRoot(failure)) {
      rememberRawError(failure);
      message(friendlyError(failure), true);
    }
    throw failure;
  }
  if (!result.data || typeof result.data !== "object" || Array.isArray(result.data)) {
    const failure = apiError(result.response.status, "响应不是有效的 JSON 回执。", !isRead);
    rememberRawError(failure);
    message(friendlyError(failure), true);
    throw failure;
  }
  return result.data;
}

function post(action, values) {
  return request(action, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(values) });
}

async function loadCapabilities() {
  try {
    let result = await apiResponse("capabilities");
    if (!result.response.ok && result.response.status === 403 && result.data?.error === "Invalid Workbench session") {
      await refreshSession();
      result = await apiResponse("capabilities");
    }
    if (!result.response.ok || !result.data || typeof result.data !== "object") return;
    if (result.data.contract_version !== 1 || !result.data.capabilities) return;
    platform = {
      contract_version: result.data.contract_version,
      platform: result.data.platform === "android" ? "android" : "macos",
      app_version: result.data.app_version || "",
      web_dist_sha256: result.data.web_dist_sha256 || "",
      capabilities: { ...FULL_CAPABILITIES, ...result.data.capabilities },
    };
  } catch { /* Older backend: keep the macOS capability table. */ }
}

function renderAppVersion() {
  const node = $("footer-version");
  if (!node) return;
  const raw = String(platform.app_version || "");
  const match = raw.match(/\d+(?:\.\d+)+/);
  node.textContent = match ? "v" + match[0] : (raw || "—");
}

function applyCapabilities() {
  document.body.dataset.platform = platform.platform;
  const extensionsTab = $("mode-extensions");
  if (extensionsTab) extensionsTab.hidden = !cap("packageInstall");
  if (!cap("packageInstall") && activeMode === "extensions") activeMode = "flash";
  // prepare-verify-boot is session-dependent: renderPrepare() owns its hidden
  // state.  Unhiding it here for EDL capability would re-show a disabled stale
  // button after the first render until the next USB poll.
  for (const id of ["prepare-unlock", "prepare-identify", "prepare-repair", "prepare-reset"]) {
    const button = $(id);
    if (button) button.hidden = !cap("edl");
  }
  for (const selector of [".restore-flow", ".danger-zone"]) {
    const section = document.querySelector(selector);
    if (section) section.hidden = !cap("edl");
  }
  for (const selector of ["#import"]) {
    const section = document.querySelector(selector);
    if (section) section.hidden = !cap("packageImport");
  }
  const cloudPanel = $("cloud-panel");
  if (cloudPanel) cloudPanel.hidden = !cap("cloud");
  const diagnostics = $("diagnostics");
  if (diagnostics) diagnostics.hidden = !cap("diagnosticsExport");
  const bootLine = $("prepare-boot");
  if (bootLine) bootLine.hidden = !cap("edl");
  const shutdown = $("shutdown");
  if (shutdown) shutdown.hidden = !cap("shutdown");
  const limited = !cap("edl");
  document.body.dataset.capabilityMode = limited ? "limited" : "full";
  if (limited) {
    const flow = document.querySelector(".flow");
    if (flow) flow.hidden = true;
    const preview = $("public-preview-note");
    if (preview) preview.hidden = true;
    const advanced = document.querySelector("details.advanced-actions");
    if (advanced) advanced.hidden = true;
    const edlCapable = cap("edlRead") || cap("edlWrite");
    const modeFlash = $("mode-flash");
    if (modeFlash) modeFlash.textContent = "设备状态";
    const prepareTitle = $("prepare-title");
    if (prepareTitle) prepareTitle.textContent = edlCapable ? "设备准备" : "设备连接";
    const prepareKicker = document.querySelector(".prepare-head .panel-kicker");
    if (prepareKicker) prepareKicker.textContent = "设备状态";
    const prepareHelp = document.querySelector(".prepare-head > div > p:last-child");
    if (prepareHelp) prepareHelp.textContent = edlCapable
      ? "支持 9008 只读备份与写入解锁；扩展包安装也可用。写入会先备份并校验，失败自动回滚。"
      : "当前版本只读取这台设备的 USB 连接状态；不会写入相机。";
  }
  const reconnectNote = $("usb-reconnect-note");
  if (reconnectNote) {
    const strong = reconnectNote.querySelector("strong");
    const span = reconnectNote.querySelector("span");
    if (platform.platform === "android") {
      reconnectNote.hidden = false;
      if (strong) strong.textContent = "C to C 线接反？";
      if (span) span.textContent = "手机在充电 = 主从反了。拔掉重插，直到相机被充电、手机弹出 USB 权限。";
    } else if (strong) {
      strong.textContent = "刷新后没有连接？";
      if (span) span.textContent = "重新插拔数据线，相机 USB 菜单选“仅充电”，再点刷新。";
    }
  }
  const note = $("capability-note");
  if (note) {
    let text = "";
    if (!cap("edl") && cap("edlWrite")) text = "Android 端支持 9008 只读备份与写入解锁：会先备份、写入后回读校验，失败自动回滚，userdata 不写。进入 9008 时请按住深刷线按钮，直到本页显示“9008/EDL 已连接”再松开——手机端通常比电脑慢。";
    else if (!cap("edl") && cap("edlRead")) text = "Android 端支持 9008 只读备份（GPT/ABL/devinfo），不会写入分区；刷机与扩展包安装尚未开放。进入 9008 时请按住深刷线按钮，直到本页显示“9008/EDL 已连接”再松开——手机端通常比电脑慢。";
    else if (!cap("edl") && !cap("adb")) text = "Android 端当前只提供设备连接状态；9008/EDL 刷机与扩展包安装将在后续版本开放。进入 9008 时请按住深刷线按钮，直到本页显示“9008/EDL 已连接”再松开——手机端通常比电脑慢。";
    else if (!cap("edl")) text = "当前平台版本暂不提供 9008/EDL 刷机；可以继续查看设备状态。";
    else if (!cap("adb")) text = "当前平台版本暂不提供 Root ADB；扩展包安装不可用。";
    note.hidden = !text;
    note.textContent = text;
  }
  renderAppVersion();
  renderModes();
}

function message(text, error = false) {
  const node = $("message");
  if (node) {
    node.hidden = !text;
    node.textContent = text;
    node.dataset.tone = error ? "error" : "normal";
  }
}

function rememberRawError(error) {
  lastRawError = String(error?.message || error || "");
  const node = $("prepare-raw-error");
  if (node) {
    node.hidden = !lastRawError;
    node.textContent = lastRawError;
  }
  const detail = $("status-detail-raw");
  if (detail) {
    detail.hidden = !lastRawError;
    detail.textContent = lastRawError;
  }
}

function clearRawError() {
  lastRawError = "";
  const node = $("prepare-raw-error");
  if (node) {
    node.hidden = true;
    node.textContent = "";
  }
  const detail = $("status-detail-raw");
  if (detail) {
    detail.hidden = true;
    detail.textContent = "";
  }
}

function packageFeedback(text, error = false) {
  const node = $("package-feedback");
  if (!node) return;
  node.hidden = !text;
  node.dataset.tone = error ? "error" : "normal";
  node.textContent = text || "";
}

function friendlyError(error) {
  const raw = String(error?.message || error || "").replace(/^API \d+:\s*/, "");
  if (/未检测到\s*Root\s*ADB|adb_failed/i.test(raw)) {
    return "等待相机连接：请用数据线连接已 Root 的相机，并在系统弹窗允许 USB 访问。";
  }
  if (/Waiting for the selected USB camera|Selected camera is missing|no unique ADB transport/i.test(raw)) {
    return "相机连接已中断。请重新插拔 USB 线，并在相机 USB 菜单选择“仅充电”。";
  }
  if (/Sahara error state/i.test(raw)) {
    return "相机停在 Sahara 错误状态。请拔掉电池后重新进入 9008，再试一次。";
  }
  if (/Firehose configure failed.*timed out/i.test(raw)) {
    return "进入 Firehose 超时，写入尚未开始。请确认 9008 连接稳定，必要时重新插拔深刷线再试。";
  }
  if (/USBError|Pipe error|Input\/Output Error/i.test(raw)) {
    return "USB 通信中断，写入尚未开始。请重新插拔深刷线或换一个直连 USB 口。";
  }
  if (/Invalid Workbench session/i.test(raw)) {
    return "工作台会话已刷新，请重新加载页面后再试。";
  }
  if (/identify the camera/i.test(raw)) {
    return "还没有完成设备确认。请确认 9008 相机后重试。";
  }
  if (/edl_serial_mismatch|写入目标序列号无效|无法从 USB 描述符确认相机序列号|请求序列号.*不一致/i.test(raw)) {
    return "无法确认 9008 相机的 8 位序列号，写入尚未开始。请重新插拔深刷线，等页面重新显示“9008/EDL 已连接”后再试。";
  }
  if (/ADB 写入失败.*(USB 包头|USB 负载)|USB 包头传输被拒绝|USB 负载传输被拒绝/i.test(raw)) {
    return "安装过程中 ADB/USB 连接断开了，本次安装未确认完成。请重新插拔数据线，等页面重新显示“相机已 Root”后再刷新；若仍提示有未完成操作，先点“恢复中断操作”，不要直接重复安装。";
  }
  if (/no completed change to roll back|rollback.*history|history.*rollback/i.test(raw)) {
    return "所选能力包没有可回退的历史版本。回退不是撤销卸载；只有在之前有安装/卸载记录时才能恢复上一版本。";
  }
  return raw.split("\n")[0].slice(0, 220) || "操作失败，请查看诊断信息。";
}

function make(tag, attributes = {}, content) {
  const node = document.createElement(tag);
  Object.assign(node, attributes);
  if (content) node.textContent = content;
  return node;
}

function rootReady() {
  const usb = prepare?.usb_state || {};
  const disconnected = !usb.state || ["absent", "none", "usb-other", "unavailable"].includes(usb.state);
  return !disconnected && (usb.state === "adb-ready" || prepare?.adb?.ready === true ||
    prepare?.state?.phase === "root_adb");
}

// The bridge returns the neutral default {"status":"pending"} even before a
// preparation session exists.  Treat that as "not started" unless there is an
// actual boot session to verify, and share this interpretation between the
// preparation panel and the initial mode selector.
function bootState(data = prepare) {
  const stateInfo = data?.state || {};
  const boot = data?.boot_verification || stateInfo.boot_verification || {};
  const bootStarted = Boolean(data?.boot_session || stateInfo.boot_session ||
    data?.restore_pending || stateInfo.restore_pending ||
    ["ok", "repaired", "needs_replug", "failed"].includes(boot.status));
  return { boot, bootStatus: bootStarted ? boot.status : undefined };
}

function renderPrepare() {
  const summary = $("prepare-summary"), detail = $("prepare-detail");
  if (!summary) return;
  if (!prepare) { summary.textContent = "正在读取设备准备状态…"; detail.textContent = ""; return; }
  if (prepare.expectedNoRoot) {
    summary.textContent = "等待相机连接";
    detail.textContent = "连接已 Root 的相机并在系统弹窗允许 USB 访问。";
    return;
  }
  if (prepare.error) {
    const text = /Waiting for the selected USB camera|Selected camera is missing|no unique ADB transport/i.test(prepare.error)
      ? "相机连接已中断，请重新插拔 USB 线"
      : "设备准备工具不可用：" + prepare.error;
    summary.textContent = text;
    detail.textContent = "";
    return;
  }
  const inventory = prepare.inventory || {};
  const stateInfo = prepare.state || {};
  document.body.dataset.preparePhase = stateInfo.phase || "";
  const materials = prepare.materials || {};
  const route = prepare.route || {};
  const deps = prepare.dependencies || {};
  const usb = prepare.usb_state || {};
  const phases = { ordinary: "普通 USB", edl: "9008/EDL", root_adb: "Root ADB", multiple: "多台设备", unavailable: "未检测", absent: "未检测", none: "未连接" };
  const edlSerial = inventory.edl?.[0]?.serial || "";
  const targetSerial = stateInfo.serial || edlSerial;
  let summaryText, guidanceText;
  const { boot, bootStatus } = bootState();
  const restorePending = !["ok", "repaired"].includes(bootStatus) &&
    (!!prepare.restore_pending || !!stateInfo.restore_pending ||
     /[/\\]restore-/.test(stateInfo.boot_session || prepare.boot_session || ""));
  const bootNeedsAttention = ["pending", "needs_replug", "failed"].includes(bootStatus);
  if (restorePending) {
    summaryText = bootStatus === "needs_replug" ? "恢复已写入，等待相机重新开机" : "恢复已写入，等待相机启动确认";
    guidanceText = "请断开深刷线，让相机完全关机；改用普通 USB 数据线开机，并在相机 USB 菜单选择“仅充电”。然后点“重新检测启动状态”。";
  } else if (rootReady()) {
    if (cap("packageInstall")) {
      summaryText = "可以安装扩展包";
      guidanceText = "设备已 Root；切换到“扩展包”选择要安装的能力。刷机和恢复操作仍在当前页。";
    } else {
      summaryText = "Root ADB 已连接";
      guidanceText = "相机已 Root 且 ADB 就绪；扩展包安装将在后续版本开放。";
    }
  } else if (usb.state === "edl-9008") {
    if (cap("edl")) {
      summaryText = "9008 相机已连接，可以开始备份并解锁";
      guidanceText = "将先备份当前 ABL 与 devinfo，再写入解锁信息和工程引导。不会写 userdata。";
    } else if (cap("edlWrite")) {
      summaryText = "9008/EDL 已连接，可备份或写入解锁";
      guidanceText = "可先点“读取并备份（只读）”；写入解锁会先备份 ABL/devinfo、回读校验，失败自动回滚，不写 userdata。";
    } else {
      summaryText = "9008/EDL 已连接（只读）";
      guidanceText = "已检测到 9008。现在可以松开深刷线按钮；可点“读取并备份（只读）”，不会写入相机。";
    }
  } else if (usb.state === "qdl-900e") {
    summaryText = "相机停在 900e 中间态";
    guidanceText = "请拔掉相机、长按电源，再重新进入 9008；不要在这个状态重复操作。";
  } else if (usb.state === "multiple") {
    summaryText = "发现多台 USB 设备";
    guidanceText = "只保留要操作的相机，断开其他 USB 设备后点“刷新”。";
  } else if (usb.state === "dji-normal-no-adb") {
    if (cap("edl")) {
      summaryText = "普通 USB 已连接，等待进入 9008";
      guidanceText = "要刷机或解锁，请用深刷线进入 9008。已 Root 的相机可以直接切到“扩展包”。";
    } else if (cap("edlRead") || cap("edlWrite")) {
      summaryText = "相机已连接（普通 USB）";
      guidanceText = "扩展包可直接使用；刷机或解锁请用深刷线进入 9008。";
    } else {
      summaryText = "相机已连接（普通 USB）";
      guidanceText = "当前版本只读取连接状态，不会写入相机。";
    }
  } else if (!usb.state || usb.state === "absent" || usb.state === "usb-other") {
    summaryText = "等待相机连接";
    if (cap("edl")) {
      guidanceText = "普通 USB 用于查看和扩展包；刷机请用深刷线进入 9008。";
    } else if (cap("edlRead") || cap("edlWrite")) {
      guidanceText = "把相机用 USB 连接到这台设备；若要进入 9008，请按住深刷线按钮，直到本页显示“9008/EDL 已连接”再松开。";
    } else {
      guidanceText = "把相机用 USB 连接到这台设备。";
    }
  } else {
    summaryText = "设备已连接，请查看当前状态";
    guidanceText = "按当前提示继续；复杂细节在“诊断信息”里。";
  }
  summary.textContent = summaryText;
  summary.title = summaryText;
  const guidance = $("prepare-guidance");
  if (guidance) guidance.textContent = guidanceText;
  const usbDetail = $("status-detail-usb");
  if (usbDetail) usbDetail.textContent = (usb.state || "unknown") + (stateInfo.phase ? " · " + stateInfo.phase : "");
  const phaseDetail = $("status-detail-phase");
  if (phaseDetail) phaseDetail.textContent = stateInfo.serial ? stateInfo.serial : "—";
  const parts = [];
  if (stateInfo.serial) parts.push("序列号 " + stateInfo.serial);
  parts.push("材料：默认安全路径 " + (materials.ready_for_default ?? materials.ready ? "已就绪" : "未就绪") + (route.allows_userdata === false ? "；本路线保留 userdata" : "；含 userdata " + (materials.ready_for_full ? "已就绪" : "未就绪")));
  if (materials.directory) parts.push("目录 " + materials.directory);
  if (materials.missing?.length) parts.push("缺少材料 " + materials.missing.join("、"));
  if (materials.mismatched?.length) parts.push("校验未通过 " + materials.mismatched.join("、"));
  if (materials.devinfo_generation === "pending-contract") parts.push("devinfo 使用本地覆盖文件，自动生成待验证");
  parts.push("依赖：pyusb=" + (deps.pyusb ? "有" : "无") + " edlclient=" + (deps.edlclient ? "有" : "无") + " adb=" + (deps.adb ? "有" : "无"));
  if (prepare.restore?.available) parts.push("可恢复会话：" + prepare.restore.session);
  detail.textContent = parts.join(" · ");
  const routeSelect = $("prepare-route");
  const routes = Array.isArray(prepare.routes) ? prepare.routes : [];
  routeSelect.replaceChildren(...routes.map(item => make("option", { value: item.id }, item.label || item.id)));
  routeSelect.value = route.id || "";
  routeSelect.disabled = busy || !routes.length || prepare.route_change_allowed === false;
  const hashes = materials.hashes || {};
  const expected = materials.expected || {};
  const ablHash = hashes.abl || hashes.abl_sha256 || hashes["self-built-abl-2026-11-30.img"] ||
    expected.abl || expected["self-built-abl-2026-11-30.img"];
  const loaderHash = hashes.loader || hashes.loader_sha256 || hashes.RedMagicCommon_8Gen2_devprg ||
    expected.loader || expected.RedMagicCommon_8Gen2_devprg;
  const derivedRoute = route.id === "self-built-engineering-2026-12-01";
  const materialRows = [
    `路线：${route.label || route.id || "未选择"}`,
    `devinfo：${route.devinfo_mode || materials.devinfo_generation || "未说明"}`,
    derivedRoute
      ? "候选 ABL：EDL 备份后从本机 stock 现场派生（payload SHA-256 70d12636…）"
      : (ablHash ? `候选 ABL SHA-256：${ablHash}` : "候选 ABL：等待材料状态"),
    loaderHash ? `Firehose loader SHA-256：${loaderHash}` : "Firehose loader：等待材料状态",
  ];
  $("prepare-materials").textContent = materialRows.join(" · ");
  const usbWords = { "adb-ready": "ADB 已就绪", "fastboot-ready": "Fastboot 已就绪（本流程不用）",
    "dji-normal-no-adb": cap("adb") ? "DJI 普通 USB，ADB 未就绪" : "DJI 普通 USB（只读状态）", "edl-9008": cap("edl") ? "9008/EDL 已就绪" : "9008/EDL 已连接",
    "qdl-900e": "900e/QDL 中间态", multiple: "发现多台设备", absent: "未发现相机 USB", "usb-other": "发现其他 USB 设备" };
  $("prepare-usb").textContent = `USB 状态：${usbWords[usb.state] || usb.state || "未检测"}${usb.message ? " · " + usb.message : ""}${usb.authorization_hint ? " · " + usb.authorization_hint : ""}`;
  $("prepare-usb").dataset.state = usb.state || "";
  const guard = prepare.data_guard || {};
  const extensions = prepare.extensions_installed;
  const liveAdb = !!prepare.adb || usb.state === "adb-ready";
  $("prepare-guard").textContent = !cap("adb")
    ? "数据保护：当前平台只读 USB 状态，不会写入相机数据。"
    : !liveAdb
    ? "数据保护：当前是普通 USB，未读取扩展安装状态；默认不写 userdata。"
    : extensions === true
      ? "数据保护：检测到已安装扩展；默认保留当前 /data 与扩展配置。写入 userdata 必须再次输入本机序列号。"
      : "数据保护：" + (guard.message || (guard.status === "clear" ? "未检测到已安装扩展；默认仍不写 userdata。" : "状态未知；默认不写 userdata。"));
  const bootWords = { pending: "等待启动验证（尚未完成）", ok: "启动验证通过", repaired: "已修复并通过启动验证", needs_replug: "需现场重插/唤醒后重新检测", failed: "启动验证失败；请保留回执并现场处理" };
  $("prepare-boot").textContent = bootStatus ? "启动验证：" + (bootWords[bootStatus] || bootStatus) + (boot.message ? " · " + boot.message : "") : "启动验证：尚未开始";
  $("prepare-boot").dataset.status = bootStatus || "";
  const rootPhase = stateInfo.phase === "root_adb";
  $("prepare-unlock").hidden = rootPhase || !cap("edl");
  $("prepare-verify-boot").hidden = !cap("edl") || !["pending", "needs_replug", "failed"].includes(bootStatus);
  const primaryActions = $("prepare-unlock")?.closest(".primary-actions");
  if (primaryActions) primaryActions.hidden = !cap("edl") || (rootPhase && $("prepare-verify-boot").hidden);
  const preparation = prepare.preparation_result || {};
  const rawCmdline = boot.cmdline || preparation.cmdline || "";
  const cmdlineValidity = boot.cmdline_valid ?? boot.cmdline_ok ?? preparation.cmdline_valid;
  const evidence = [];
  const warning = prepareWarning || prepare.warning;
  const warningSession = prepareWarningSession || prepare.session || preparation.session;
  if (warning) evidence.push(`状态整理警告：${warning}`);
  if (warningSession) evidence.push(`会话：${warningSession}`);
  if (preparation.route || route.id) evidence.push(`路线：${preparation.route || route.id}`);
  if (typeof preparation.devinfo_generated === "boolean") evidence.push(`D1：${preparation.devinfo_generated ? "已从本机备份生成" : "未生成/已存在"}`);
  if (preparation.devinfo_sha256) evidence.push(`D1 SHA-256：${preparation.devinfo_sha256}`);
  if (preparation.abl_sha256) evidence.push(`ABL SHA-256：${preparation.abl_sha256}`);
  if (preparation.devinfo?.status) evidence.push(`devinfo：${preparation.devinfo.status}`);
  if (rawCmdline) evidence.push(`cmdline：${rawCmdline}`);
  if (cmdlineValidity !== undefined) evidence.push(`cmdline 判定：${cmdlineValidity ? "符合 engineering / secure_debug" : "不符合"}`);
  $("prepare-result-detail").textContent = evidence.join("\n") || "尚无写入回执。";
  const include = $("prepare-include-userdata");
  const includeConfirm = $("prepare-userdata-confirm-label");
  const selfBuilt = route.id === "self-built-engineering-2026-12-01" || route.devinfo_mode === "minimal-unlock";
  if (selfBuilt && include.checked) include.checked = false;
  include.disabled = busy || selfBuilt || !(materials.ready_for_full ?? materials.ready);
  includeConfirm.hidden = !include.checked;
  $("prepare-userdata-confirm").disabled = busy || !include.checked;
  $("prepare-refresh").disabled = busy;
  $("prepare-identify").disabled = busy || inventory.mode === "multiple";
  $("prepare-unlock").disabled = busy || restorePending || usb.state === "qdl-900e" || inventory.mode !== "edl" || ["ok", "in-progress", "failed"].includes(stateInfo.steps?.prepare?.status) || !!prepareWarning || !(materials.ready_for_default ?? materials.ready) || !targetSerial || (include.checked && $("prepare-userdata-confirm").value !== targetSerial);
  $("prepare-verify-boot").disabled = busy || !["pending", "needs_replug", "failed"].includes(bootStatus);
  $("prepare-repair").disabled = busy || !boot.repair_available || !stateInfo.serial;
  $("prepare-restore").disabled = busy || restorePending || !prepare.restore?.available;
  $("prepare-reset").disabled = busy || restorePending;
  const edlReadPanel = $("edl-read");
  const edlResultBox = $("edl-read-result");
  const hasEdlResult = !!edlResultBox && !edlResultBox.hidden && edlResultBox.textContent.trim().length > 0;
  if (edlReadPanel) edlReadPanel.hidden = !(cap("edlRead") && (usb.state === "edl-9008" || hasEdlResult));
  const edlReadButton = $("edl-read-run");
  if (edlReadButton) {
    edlReadButton.hidden = usb.state !== "edl-9008";
    edlReadButton.disabled = busy || usb.state !== "edl-9008";
  }
  const edlReadHelp = document.querySelector(".edl-read-help");
  if (edlReadHelp) edlReadHelp.hidden = usb.state !== "edl-9008";
  const edlWritePanel = $("edl-write");
  const edlWriteBox = $("edl-write-result");
  const hasWriteResult = !!edlWriteBox && !edlWriteBox.hidden && edlWriteBox.textContent.trim().length > 0;
  if (edlWritePanel) edlWritePanel.hidden = !(cap("edlWrite") && (usb.state === "edl-9008" || hasWriteResult));
  const edlWriteButton = $("edl-write-run");
  if (edlWriteButton) {
    edlWriteButton.hidden = usb.state !== "edl-9008";
    edlWriteButton.disabled = busy || usb.state !== "edl-9008";
  }
  const edlWriteHelp = document.querySelector("#edl-write .edl-read-help");
  if (edlWriteHelp) edlWriteHelp.hidden = usb.state !== "edl-9008";
  const adbPanel = $("adb-verify");
  const adbBox = $("adb-verify-result");
  const hasAdbResult = !!adbBox && !adbBox.hidden && adbBox.textContent.trim().length > 0;
  const adbReady = cap("adb") && (stateInfo.phase === "root_adb" || usb.state === "adb-ready");
  if (adbPanel) adbPanel.hidden = !(adbReady || hasAdbResult);
  const adbButton = $("adb-verify-run");
  if (adbButton) {
    adbButton.hidden = !adbReady;
    adbButton.disabled = busy || !adbReady;
  }
  const adbHelp = document.querySelector("#adb-verify .edl-read-help");
  if (adbHelp) adbHelp.hidden = !adbReady;
  $("prepare-restore-mode").disabled = busy || restorePending;
  $("prepare-original-manifest").disabled = busy || restorePending;
  const restoreUserdata = $("prepare-restore-userdata");
  restoreUserdata.disabled = busy || restorePending;
  $("prepare-restore-userdata-confirm-label").hidden = !restoreUserdata.checked;
  $("prepare-restore-userdata-confirm").disabled = busy || !restoreUserdata.checked;
  refreshConnection();
}

function stopUsbPolling() {
  if (usbPollTimer) clearInterval(usbPollTimer);
  usbPollTimer = undefined;
  usbPollGeneration += 1;
}

async function refreshUsbState() {
  if (usbPollInFlight || !prepare) return;
  const snapshot = prepare;
  const generation = usbPollGeneration;
  usbPollInFlight = true;
  try {
    const result = await request("prepare/usb-state");
    if (generation !== usbPollGeneration || snapshot !== prepare) return;
    if (prepare) {
      const previous = prepare.usb_state || {};
      const nextState = result.usb_state?.state || "";
      const changed = Boolean(nextState && nextState !== previous.state);
      prepare.usb_state = result.usb_state || result;
      // The lightweight USB poll must not erase the authoritative 9008 target
      // serial supplied by /prepare. Keep it until a new value replaces it.
      if (!prepare.usb_state.target_serial && previous.target_serial) {
        prepare.usb_state.target_serial = previous.target_serial;
      }
      if (changed) {
        // /prepare/usb-state is intentionally a small poll. A Root ADB
        // transition also changes state.phase, prepare.adb and the package
        // catalog, so refresh the full preparation/state instead of leaving
        // the extension gate on a stale "not rooted" snapshot.
        try { await refresh(); } catch { state = undefined; }
        await refreshPrepare(false);
        render();
        return;
      }
    }
    renderPrepare();
  } catch { /* Read-only polling is advisory; the boot receipt remains authoritative. */ }
  finally { usbPollInFlight = false; }
}

async function verifyBootWithUsbPolling() {
  stopUsbPolling();
  void refreshUsbState();
  usbPollTimer = setInterval(() => void refreshUsbState(), 2000);
  try { return await prepareOperation("verify-boot", { timeout: 120 }, "正在验证相机启动状态（最长 120 秒）…"); }
  finally { stopUsbPolling(); }
}

async function refreshPrepare(pollUsb = true) {
  try { prepare = await request("prepare"); }
  catch (error) {
    const expected = expectedNoRoot(error);
    prepare = { error: error.message, expectedNoRoot: expected };
    if (expected) clearRawError(); else rememberRawError(error);
  }
  renderPrepare();
  if (pollUsb && !prepare.error) await refreshUsbState();
}

async function prepareOperation(action, values, notice) {
  if (busy) return;
  busy = true;
  render();
  message(notice);
  try {
    const result = await post("prepare/" + action, values);
    if (action === "unlock" && result.written === false) {
      throw new Error("设备准备回执明确表示尚未写入；请检查当前状态，切勿重复写入。");
    }
    if (result.ok === true && result.warning) {
      prepareWarning = result.warning;
      prepareWarningSession = result.session;
    }
    await refreshPrepare();
    // Package status needs Root ADB, which may still be returning after reset.
    // A missing package readback must not cancel the preparation boot check,
    // and must not leave the expected no-root 400 as a red page banner.
    try { await refresh(); } catch (error) {
      state = undefined;
      if (!expectedNoRoot(error)) {
        rememberRawError(error);
        message(friendlyError(error), true);
      }
    }
    clearRawError();
    if (action === "restore" && result.plan) message("恢复预览已生成；只有确认预览后才会写入。");
    else if (action === "verify-boot" || action === "repair") {
      const boot = result.boot_verification || {};
      message(boot.status === "ok" ? "启动验证通过。" : boot.status === "repaired" ? "原厂启动已修复并通过验证。" : boot.message || "启动尚未验证，请查看设备准备状态。", !result.complete);
    } else if (action === "unlock" || action === "restore") {
      if (action === "unlock" && result.ok === true) showPostWriteGuide("pc");
      if (result.ok === true && result.warning) {
        message(`写入已完成，但后续状态整理出现警告：${result.warning}${result.session ? `（会话：${result.session}）` : ""}。请继续启动验证或检查当前状态。`, true);
      } else message(action === "unlock" ? "写入已校验；请按页面步骤换普通数据线、唤醒相机，再验证启动。" : "恢复已校验，正在继续确认启动状态。");
    }
    else if (action === "identify") message("已核对相机身份，进入 9008 后可继续准备。");
    else if (action === "route") message(`准备路线已切换为${prepare?.route?.label || "所选路线"}。`);
    else if (action === "reset") message("本机准备进度已归档。");
    return result;
  } catch (error) {
    await refreshPrepare();
    rememberRawError(error);
    message(friendlyError(error), true);
    return null;
  } finally {
    busy = false;
    render();
  }
}

function renderRestorePlan(plan) {
  const holder = $("prepare-restore-plan");
  holder.replaceChildren();
  if (!plan) { holder.hidden = true; $("prepare-restore-confirm").hidden = true; return; }
  const entries = Object.entries(plan.entries || {});
  holder.append(make("strong", {}, `将恢复：${/stock/i.test(plan.mode || "") ? "原始材料分区" : "本次准备前的 ABL/devinfo"}`));
  if (plan.session) holder.append(make("div", {}, "来源：" + plan.session));
  holder.append(make("div", {}, "预览校验 SHA-256：" + plan.plan_sha256));
  const list = make("ul");
  for (const [name, entry] of entries) list.append(make("li", {}, `${name} · ${entry.sha256 || "无哈希"}`));
  holder.append(list);
  holder.hidden = false;
  $("prepare-restore-confirm").hidden = false;
}

function extensionsReady() {
  return Boolean(cap("packageInstall") && state && (state.mode === "fixture" || rootReady()));
}

async function refreshAll() {
  message("正在刷新设备状态…");
  try { await refresh(); } catch { state = undefined; }
  await refreshPrepare(false);
  render();
}

function renderModes() {
  const ready = extensionsReady();
  // Mode is chosen once after the initial device/prepare reads.  It never
  // switches underneath the user while a flash operation is completing.

  const gate = $("extensions-gate"), content = $("extensions-content");
  if (gate) {
    gate.hidden = ready;
    if (!ready) {
      const root = rootReady();
      const kicker = $("extensions-gate-kicker");
      const title = $("extensions-gate-title");
      const detail = $("extensions-gate-detail");
      const action = $("switch-flash");
      if (kicker) kicker.textContent = root ? "Root ADB 已连接" : "需要先完成解锁";
      if (title) title.textContent = root ? "正在读取扩展包状态" : "这台相机还没有 Root ADB";
      const authHint = prepare?.usb_state?.authorization_hint ? " 请在手机弹窗允许 USB 访问。" : "";
      if (detail) detail.textContent = root
        ? (prepare?.error ? "读取扩展包状态失败：" + prepare.error : "已识别 Root ADB，正在读取相机上的能力包状态。请稍候，或点下方刷新。" + authHint)
        : "扩展包安装要求相机已经完成刷机、解锁并通过启动验收。先回到“刷机与解锁”。";
      if (action) {
        action.textContent = root ? "刷新状态" : "去刷机与解锁";
        action.dataset.action = root ? "refresh" : "flash";
      }
    }
  }
  if (content) content.hidden = !ready;
  const flash = $("flash-mode"), ext = $("extensions-mode");
  if (flash) flash.hidden = activeMode !== "flash";
  if (ext) ext.hidden = activeMode !== "extensions" || !cap("packageInstall");
  document.body.dataset.mode = activeMode;
  for (const [id, mode] of [["mode-flash", "flash"], ["mode-extensions", "extensions"]]) {
    const button = $(id);
    if (!button) continue;
    button.setAttribute("aria-selected", String(activeMode === mode));
    button.dataset.active = String(activeMode === mode);
  }
  // EDL/9008 notes belong to the device-preparation page only; the extensions
  // page never performs EDL operations.
  const capabilityNote = $("capability-note");
  if (capabilityNote) capabilityNote.hidden = activeMode !== "flash" || !capabilityNote.textContent.trim();
}

function chooseInitialMode() {
  if (modeInitialized) return;
  modeInitialized = true;
  if (!cap("packageInstall") || !extensionsReady()) return;
  const { bootStatus } = bootState();
  const prepareStatus = prepare?.state?.steps?.prepare?.status;
  // prepare.status() reports every untouched step as "pending"; only count a
  // pending/failed/in-progress prepare step after the user has actually made
  // progress (for example identify) so a fresh Root-ADB camera opens extensions.
  const hasProgress = (prepare?.state?.completed?.length ?? 0) > 0;
  const activeFlight = !!prepare?.state?.boot_session ||
    (hasProgress && ["pending", "failed", "in-progress"].includes(prepareStatus)) ||
    ["pending", "needs_replug", "failed"].includes(bootStatus);
  if (!activeFlight) activeMode = "extensions";
}

function setMode(mode) {
  activeMode = mode === "extensions" ? "extensions" : "flash";
  renderModes();
}

function refreshConnection() {
  const connection = $("connection");
  if (!connection) return;
  const usb = prepare?.usb_state || {};
  const usbReady = ["adb-ready", "fastboot-ready", "dji-normal-no-adb", "edl-9008", "qdl-900e"].includes(usb.state);
  connection.textContent = state?.mode === "fixture" ? "模拟设备"
    : prepare?.error ? "等待相机连接"
    : rootReady() ? "相机已 Root"
    : usb.authorization_hint ? "等待 USB 授权"
    : usb.state === "edl-9008" ? "9008/EDL 已连接"
    : usb.state === "dji-normal-no-adb" ? "普通 USB 已连接"
    : usb.state === "qdl-900e" ? "900e 中间态"
    : usb.state === "multiple" ? "发现多台设备"
    : usb.state === "adb-ready" ? "ADB 已连接"
    : "等待设备";
  connection.dataset.tone = state?.mode === "fixture" ? "demo"
    : ["qdl-900e", "multiple"].includes(usb.state) || usb.authorization_hint ? "warn"
    : usbReady ? "connected" : "";
}

function cloudErrorText(error) {
  return String(error?.message || error || "在线目录不可用").replace(/^Error:\s*/, "");
}

function versionParts(value) {
  return String(value ?? "").split(/[^0-9]+/).filter(Boolean).map(Number);
}

function versionNewer(online, local) {
  const a = versionParts(online), b = versionParts(local);
  if (!a.length) return false;
  if (!b.length) return true;
  for (let i = 0; i < Math.max(a.length, b.length); i += 1) {
    const left = a[i] ?? 0, right = b[i] ?? 0;
    if (left !== right) return left > right;
  }
  return false;
}

function localPackageVersion(id) {
  return state?.available?.[id]?.version || state?.installed?.[id] || null;
}

function renderCloud() {
  const panel = $("cloud-panel");
  if (!panel) return;
  panel.hidden = !cap("cloud") || !extensionsReady() || !state;
  if (panel.hidden) return;
  const status = $("cloud-status"), updates = $("cloud-updates");
  const button = $("cloud-check");
  button.disabled = busy || cloudChecking;
  button.textContent = cloudChecking ? "检查中…" : "检查更新";
  status.classList.remove("error");
  updates.replaceChildren();
  if (cloudChecking) {
    status.textContent = "正在读取签名目录…";
    return;
  }
  if (!cloudStatusLoaded) {
    status.textContent = "正在读取本地目录缓存…";
    return;
  }
  if (!cloud || cloud.ok === false) {
    status.textContent = cloud ? `在线目录不可用：${cloudErrorText(cloud.error)}。本地包仍可使用。` : "尚未检查在线目录。";
    if (cloud) status.classList.add("error");
    return;
  }
  const source = cloud.source ? `来源 ${cloud.source}` : "在线目录";
  if (cloud.expired) {
    status.textContent = `${source} 的目录已过期；本地包仍可使用。请检查更新。`;
    status.classList.add("error");
    return;
  }
  if (cloud.stale) {
    status.textContent = `${source} 暂不可达，正在使用上次缓存${cloud.error ? `（${cloudErrorText(cloud.error)}）` : ""}。`;
  } else if (cloud.fetched_at) {
    status.textContent = `${source} · ${new Date(cloud.fetched_at).toLocaleString()}`;
  } else {
    status.textContent = source;
  }
  // Defensive filter: a catalog entry only deserves an action when it is
  // actually newer than the APK-bundled/installed version.  This also keeps an
  // older backend from rendering redundant "download and import" rows.
  const list = (Array.isArray(cloud.updates) ? cloud.updates : []).filter(entry => {
    const local = localPackageVersion(entry.id);
    return !local || versionNewer(entry.version, local);
  });
  if (!list.length) {
    status.textContent += " · 本地已是最新";
    return;
  }
  status.textContent += ` · 发现 ${list.length} 个更新`;
  for (const entry of list) {
    const info = entry.package || {};
    const local = localPackageVersion(entry.id);
    const row = make("div", { className: "cloud-row" });
    const main = make("div", { className: "cloud-row-main" });
    main.append(
      make("strong", {}, `${packageName(entry.id)} ${entry.version}`),
      make("span", {}, `在线版本${local ? `（本机 ${local}）` : ""}${info.profile ? ` · ${info.profile}` : ""}${info.size ? ` · ${info.size} B` : ""}`),
    );
    const install = make("button", { type: "button", className: "primary" }, cloudImporting === entry.id ? "下载中…" : "下载并导入");
    install.disabled = busy || !!cloudImporting;
    install.addEventListener("click", () => void importCloud(entry.id));
    row.append(main, install);
    updates.append(row);
  }
}

async function loadCloudStatus() {
  cloudStatusLoaded = false;
  try {
    const result = await request("cloud/status");
    if (result?.ok) cloud = result;
    else cloud = null;
  } catch { cloud = null; }
  cloudStatusLoaded = true;
  renderCloud();
}

async function checkCloud() {
  if (cloudChecking || busy) return;
  cloudChecking = true;
  renderCloud();
  try {
    cloud = await post("cloud/check", {});
    cloudStatusLoaded = true;
  } catch (error) {
    cloud = { ok: false, error: cloudErrorText(error) };
    cloudStatusLoaded = true;
  } finally {
    cloudChecking = false;
    renderCloud();
  }
}

async function importCloud(id) {
  if (!id || cloudImporting || busy) return;
  cloudImporting = id;
  renderCloud();
  try {
    const result = await post("cloud/import", { id });
    await refresh();
    packageFeedback(`已下载并导入 ${packageName(result.id)} ${result.version}；请在列表中勾选后安装。`);
  } catch (error) {
    packageFeedback(`在线能力包导入失败：${friendlyError(error)}`, true);
  } finally {
    cloudImporting = null;
    renderCloud();
  }
}

function render() {
  const list = $("packages");
  list.replaceChildren();
  for (const [id, [name, summary]] of Object.entries(names)) {
    const installed = state?.installed?.[id];
    const available = state?.available?.[id]?.version;
    const checkbox = make("input", { id: "package-" + id, type: "checkbox", checked: selected.has(id),
      disabled: busy || !state || state.pending || !(available || installed) });
    checkbox.addEventListener("change", () => {
      if (checkbox.checked) selected.add(id);
      else selected.delete(id);
      controls();
    });
    const label = make("label", { htmlFor: checkbox.id });
    label.append(make("strong", {}, name), make("span", { className: "detail" }, summary));
    const status = make("div", { className: "version", id: "status-" + id });
    if (installed) status.append(make("div", {}, "已安装 " + installed));
    if (available && available !== installed) status.append(make("div", {}, "可安装 " + available));
    if (!installed && !available) status.append(make("div", {}, "未导入"));
    const row = make("div", { className: "feature" });
    row.append(checkbox, label, status);
    if (id === "devtools-ui" && installed && !state?.targetTest) {
      row.append(makeEngineeringInline());
    }
    list.append(row);
  }
  renderNative();
  const targetBanner=$("target-test-banner");
  if (targetBanner) {targetBanner.hidden=!state?.targetTest;targetBanner.textContent="TARGET TEST / NOT FOR PUBLICATION · Phase A · ADAPTERS DISABLED";}
  refreshConnection();
  controls();
  renderPrepare();
  renderCloud();
  renderModes();
}

function renderNative() {
  const section = $("native-section"), list = $("native-packages"), native = nativeState(), entries = nativeEntries();
  list.replaceChildren();
  // Do not put low-level native runtime diagnostics in the normal package view.
  // If native is unsupported and there is nothing to install, keep this section
  // out of the user's way entirely.
  if (!entries.length && !native.pending && !native.supported) {
    section.hidden = true;
    return;
  }
  section.hidden = false;
  if (native.error) list.append(make("p", { className: "selection-hint error" }, "Native 状态不可用：" + native.error));
  if (native.pending) list.append(make("p", { className: "selection-hint" }, "Native 能力包事务尚未完成；请使用“恢复中断操作”。"));
  if (!entries.length && !native.error) list.append(make("p", { className: "selection-hint" }, native.supported ? "尚未导入 native 能力包。" : "当前 Foundation 不支持 native 能力包。"));
  for (const entry of entries) {
    const info = entry.available || entry.installed || {}, sdk = info.sdk || {}, runtime = entry.runtime;
    const checkbox = make("input", { id: "native-package-" + entry.id, type: "checkbox", checked: selected.has(entry.id), disabled: busy || !state || state.pending || native.pending || !(entry.available || entry.installed) });
    checkbox.addEventListener("change", () => { if (checkbox.checked) selected.add(entry.id); else selected.delete(entry.id); controls(); });
    const label = make("label", { htmlFor: checkbox.id });
    label.append(make("strong", {}, entry.id), make("span", { className: "detail" }, `SDK ${sdk.api || "—"} · ABI ${sdk.abi || "—"} · ${sdk.profile || "—"} · slots ${(sdk.slots || []).join(", ") || "—"}`));
    const status = make("div", { className: "version native-status" });
    if (entry.installed) status.append(make("div", {}, "已安装 " + (entry.installed.version || "—")));
    if (info.version && (!entry.installed || info.version !== entry.installed.version)) status.append(make("div", {}, "可安装 " + info.version));
    if (runtime) {
      status.append(make("div", {}, `运行时：${runtime.loaded ? "已加载" : "未加载"} · ${runtime.fused ? "已熔断" : "未熔断"} · 失败 ${runtime.failures ?? 0}`));
      if (runtime.archive_sha256) status.append(make("div", {}, "归档 SHA-256 " + runtime.archive_sha256));
      if (runtime.last_error) status.append(make("div", { className: "error" }, "错误：" + runtime.last_error));
      const log = make("button", { className: "native-log", type: "button", disabled: busy }, "查看离线运行日志");
      log.addEventListener("click", () => void showNativeLog(entry.id));
      status.append(log);
    }
    if (!status.childNodes.length) status.append(make("div", {}, "未导入"));
    const row = make("div", { className: "feature" });
    row.append(checkbox, label, status);
    list.append(row);
  }
}

function makeEngineeringInline() {
  const box = make("div", { className: "engineering-inline" });
  const copy = make("div", { className: "engineering-copy" });
  copy.append(
    make("strong", {}, "工程界面显示"),
    make("span", {}, "安装完成后可启用机身 FactoryMode 与二次下拉调试页。"),
  );
  const label = make("label", { className: "engineering-switch" });
  const toggle = make("input", { type: "checkbox", id: "engineering-toggle" });
  toggle.checked = !!state?.engineeringEnabled;
  toggle.disabled = busy || !!state?.pending;
  toggle.addEventListener("change", () => void setEngineering(toggle.checked, toggle));
  label.append(toggle, "显示 FactoryMode 和工程调试页");
  box.append(copy, label);
  return box;
}

async function setEngineering(enabled, checkbox) {
  if (!state) {
    if (checkbox) checkbox.checked = false;
    return;
  }
  const previous = !!state.engineeringEnabled;
  state.engineeringEnabled = enabled;
  await perform(async () => {
    try {
      await post("engineering", { enabled });
    } catch (error) {
      state.engineeringEnabled = previous;
      if (checkbox) checkbox.checked = previous;
      throw error;
    }
    await refresh();
    return enabled ? "工程界面已启用。" : "工程界面已隐藏。";
  }, "正在更新机身工程界面…");
}

function controls() {
  const native = nativeState(), mixed = selectedKinds().size > 1;
  const blocked = busy || !state || state.pending || native.pending || !selected.size || mixed;
  $("install").disabled = blocked || [...selected].some(id => isNative(id) ? !nativeEntries().find(entry => entry.id === id)?.available : !state.available[id]);
  $("uninstall").disabled = !!state?.targetTest || blocked || [...selected].some(id => isNative(id) ? !nativeEntries().find(entry => entry.id === id)?.installed : !state.installed[id]);
  $("rollback").disabled = blocked;
  $("uninstall-all").disabled = busy || !state || state.pending || native.pending || !Object.keys(state.installed || {}).length;
  $("recover").hidden = !(state?.pending || native.pending);
  $("recover").disabled = busy;
  $("refresh").disabled = busy;
  $("import-submit").disabled = busy;
  const engineeringToggle = document.querySelector(".engineering-inline input[type=checkbox]");
  if (engineeringToggle) engineeringToggle.disabled = busy || !!state?.pending;
  const hint = $("selection-hint");
  hint.hidden = !mixed;
  hint.textContent = mixed ? "四包与 native 能力包使用不同安装账本；请一次只选择一个分组。" : "";
}

async function refresh() {
  try {
    state = await request("state");
  } catch (error) {
    state = undefined;
    throw error;
  }
  selected = new Set([...selected].filter(id => state.available[id] || state.installed[id] || nativeEntries().some(entry => entry.id === id && (entry.available || entry.installed))));
  if (firstLoad && !Object.keys(state.installed).length) selected = new Set(["foundation", "a5CLI"]);
  firstLoad = false;
}

function cancelTransientStatus() {
  operationGeneration += 1;
  operationActive = false;
  clearInterval(operationTimer);
  operationTimer = undefined;
  const box = $("operation-progress");
  if (box) box.hidden = true;
  packageFeedback("");
}

function beginOperation(title, detail) {
  operationGeneration += 1;
  operationActive = true;
  operationStarted = Date.now();
  message("");
  const box = $("operation-progress");
  if (!box) return;
  box.hidden = false;
  box.dataset.tone = "active";
  $("operation-title").textContent = title;
  $("operation-detail").textContent = detail;
  $("operation-elapsed").textContent = "0s";
  clearInterval(operationTimer);
  operationTimer = setInterval(() => {
    if (!operationActive) return;
    $("operation-elapsed").textContent = Math.floor((Date.now() - operationStarted) / 1000) + "s";
  }, 1000);
}

function updateOperation(title, detail) {
  if (!operationActive) return;
  const box = $("operation-progress");
  if (!box) return;
  box.hidden = false;
  box.dataset.tone = "active";
  $("operation-title").textContent = title;
  $("operation-detail").textContent = detail;
  if (title.includes("等待相机")) {
    const connection = $("connection");
    if (connection) {
      connection.textContent = "相机连接中断";
      connection.dataset.tone = "warn";
    }
    const summary = $("prepare-summary");
    if (summary) summary.textContent = "等待相机重新连接";
  }
}

function finishOperation(title, detail, tone = "ok") {
  operationActive = false;
  clearInterval(operationTimer);
  operationTimer = undefined;
  const box = $("operation-progress");
  if (!box) return;
  box.hidden = false;
  box.dataset.tone = tone;
  $("operation-title").textContent = title;
  $("operation-detail").textContent = detail;
  $("operation-elapsed").textContent = "";
}

async function stateIsReachable() {
  try {
    const result = await apiResponse("state");
    return !!(result.response.ok && result.data && typeof result.data === "object");
  } catch {
    return false;
  }
}

async function cameraLinkReachable() {
  try {
    const result = await apiResponse("prepare");
    return !!(result.response.ok && result.data &&
      (result.data.adb?.ready === true || result.data.usb_state?.state === "adb-ready"));
  } catch {
    return false;
  }
}

async function waitForCameraReconnect(timeoutMs = 120000, generation = operationGeneration) {
  const started = Date.now();
  const fixtureMode = state?.mode === "fixture";
  let sawDisconnect = false;
  while (Date.now() - started < timeoutMs) {
    if (generation !== operationGeneration) return false;
    const seconds = Math.floor((Date.now() - started) / 1000);
    updateOperation("等待相机重新连接…", `相机可能正在重启，已等待 ${seconds} 秒。请不要拔线或重复点击。若相机已进入系统但仍未连接，请拔掉 USB 线重新插入，并在相机 USB 菜单选择“仅充电”。`);
    await new Promise(resolve => setTimeout(resolve, 2000));
    // The fixture does not emulate a real reboot's ADB disappearance; finish
    // its virtual reconnect quickly so offline acceptance remains testable.
    if (fixtureMode && seconds >= 2) return true;
    const reachable = await stateIsReachable();
    if (!reachable) {
      // /api/state also needs the package shell. During a camera reboot the
      // ADB link may already be alive while the package state call still fails;
      // treat that as "camera is back" so the page stops saying "installing".
      if (await cameraLinkReachable()) {
        sawDisconnect = true;
      } else {
        sawDisconnect = true;
        continue;
      }
    }
    // The camera may still answer for a moment after the write before the
    // reboot starts. If it never disconnects, stop waiting after a short grace
    // period; if it did disconnect, require a successful reconnect.
    if (sawDisconnect || seconds >= 8) {
      if (generation !== operationGeneration) return false;
      try {
        await refresh();
        await refreshPrepare();
      } catch { /* The next manual refresh can retry. */ }
      return true;
    }
  }
  return false;
}

async function perform(operation, notice) {
  if (busy) return;
  busy = true;
  render();
  message(notice);
  try {
    const result = await operation();
    packageFeedback("");
    if (typeof result === "string") message(result);
  } catch (error) {
    const friendly = friendlyError(error);
    if (operationActive) finishOperation("操作失败", friendly, "error");
    if (activeMode === "extensions") packageFeedback(friendly, true);
    rememberRawError(error);
    message(friendly, true);
  } finally {
    busy = false;
    render();
  }
}

$("diagnostics").addEventListener("click", () => {
  if (!window.confirm("将生成一份本地诊断文本，仅供你自己保存/提交；不会自动上传。继续？")) return;
  const report = {
    schema: 1,
    generated_at: new Date().toISOString(),
    build: $("public-preview-note")?.innerText || "",
    platform: {
      name: platform.platform,
      contract_version: platform.contract_version,
      app_version: platform.app_version,
      web_dist_sha256: platform.web_dist_sha256,
      capabilities: platform.capabilities,
    },
    state: state ?? null,
    preparation: prepare,
    last_raw_error: lastRawError || null,
    ui_message: $("message")?.textContent || null,
    ui_message_tone: $("message")?.dataset?.tone || null,
    note: "Review for serial numbers, local paths and media details before sharing.",
  };
  if (cap("download")) {
    const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "action5-workbench-diagnostics.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    message("诊断文件已生成，请先检查内容再分享。");
    return;
  }
  void (async () => {
    try {
      const result = await post("diagnostics", report);
      const folder = String(result.path || "").replace(/[\\/][^\\/]+$/, "");
      message(folder ? `诊断文件已保存到 ${folder}。` : "诊断文件已保存。");
      const node = $("message");
      if (node && result.path) node.title = result.path;
    } catch (error) {
      message(friendlyError(error), true);
    }
  })();
});
$("shutdown").addEventListener("click", async () => {
  if (busy) return;
  if (!window.confirm("退出工作台？相机的安装/刷机状态不会因此回滚。")) return;
  try {
    await request("shutdown", { method: "POST" });
    message("工作台已退出，可以关闭此页面。");
    document.body.classList.add("workbench-stopped");
  } catch (error) {
    message(friendlyError(error), true);
  }
});
$("status-details-toggle").addEventListener("click", () => {
  const box = $("status-details"), button = $("status-details-toggle");
  if (!box || !button) return;
  box.hidden = !box.hidden;
  button.setAttribute("aria-expanded", String(!box.hidden));
});

$("refresh").addEventListener("click", () => {
  cancelTransientStatus();
  message("正在刷新状态…");
  void perform(async () => {
  await refreshPrepare();
  try {
    await refresh();
    return "状态已更新。";
  } catch (error) {
    if (expectedNoRoot(error)) return "设备准备状态已更新；Root ADB 尚未就绪。";
    throw error;
  }
}, "正在读取状态…");
});
$("import").addEventListener("submit", event => {
  event.preventDefault();
  void perform(async () => {
    const archive = $("archive").files[0], signature = $("signature").files[0];
    if (!archive || !signature || signature.size !== 64) throw new Error("请同时选择能力包和配套签名。");
    const signed = btoa(String.fromCharCode(...new Uint8Array(await signature.arrayBuffer())));
    const result = await request("import", {
      method: "POST", body: archive,
      headers: { "content-type": "application/octet-stream", "x-a5-signature": signed },
    });
    $("import").reset();
    await refresh();
    return `已导入 ${packageName(result.id)} ${result.version}。`;
  }, "正在验证能力包…");
});

function requestPackagePlan(action, packages) {
  const label = { install: "安装", uninstall: "卸载", rollback: "回退" }[action];
  packageFeedback(`正在读取${label}方案…`);
  void perform(async () => {
    const plan = await post("plan", { action, packages });
    pendingPlan = { action, packages, token: plan.token };
    $("review-title").textContent = action === "install" ? "确认安装" : action === "uninstall" ? "确认卸载" : "确认回退";
    const details = plan.domain === "native" ? nativePlanDetails(plan) : plan.packages.map(id => {
      const type = action === "rollback" ? (plan.after[id] ? "回退到上一版本" : "回退并移除") :
        action === "uninstall" ? "卸载" : plan.before[id] ? "更新" : "安装";
      const version = plan.after[id] || plan.before[id];
      return make("li", {}, `${type} ${packageName(id)} ${version}`);
    });
    if (plan.storage) details.push(make("li", {}, `/data 余量 ${plan.storage.free_bytes} bytes；本次安全需求 ${plan.storage.required_bytes} bytes；inode ${plan.storage.free_inodes}/${plan.storage.required_inodes}；pending=${plan.storage.pending}`));
    $("plan").replaceChildren(...details);
    $("review").showModal();
    return "";
  }, "正在检查依赖…");
}

for (const action of ["install", "uninstall", "rollback"]) {
  $(action).addEventListener("click", () => requestPackagePlan(action, [...selected]));
}

$("uninstall-all").addEventListener("click", () => {
  const installed = Object.keys(state?.installed || {});
  if (!installed.length) {
    packageFeedback("当前没有已安装的扩展包。", true);
    return;
  }
  selected = new Set(installed);
  render();
  requestPackagePlan("uninstall", installed);
});

function nativePlanDetails(plan) {
  const details = [];
  for (const entry of plan.entries || []) {
    details.push(make("li", {}, `${entry.id} ${entry.version || "—"} · slots ${(entry.slots || []).join(", ") || "—"} · ABI ${entry.abi || "—"} · ${entry.profile || "—"}`));
    const libraries = (entry.libraries || []).map(library => `${library.path} (${library.sha256})`).join("；");
    if (libraries) details.push(make("li", {}, "库：" + libraries));
    if (entry.paths?.length) details.push(make("li", {}, "写入：" + entry.paths.join("；")));
  }
  if (plan.requiresFoundation) details.push(make("li", {}, "Foundation 要求：" + plan.requiresFoundation));
  if (plan.registerTrust?.length) details.push(make("li", {}, "登记信任锚：" + plan.registerTrust.join("；")));
  if (plan.removeTrust?.length) details.push(make("li", {}, "撤回信任锚：" + plan.removeTrust.join("；")));
  if (plan.writes?.length) details.push(make("li", {}, "事务写入：" + plan.writes.join("；")));
  return details.length ? details : [make("li", {}, "native 安装计划为空。")] ;
}

async function showNativeLog(id) {
  await perform(async () => {
    const result = await post("native-log", { id });
    const output = make("pre", { className: "native-log-output" }, result.text || "（无离线日志）");
    $("plan").replaceChildren(make("li", {}, `离线运行日志：${result.id || id}`), output);
    $("confirm").hidden = true;
    $("review").showModal();
    return "";
  }, "正在读取离线运行日志…");
}

$("dismiss").addEventListener("click", () => $("review").close());
$("review").addEventListener("close", () => { $("confirm").hidden = false; });
$("confirm").addEventListener("click", () => {
  const plan = pendingPlan;
  $("review").close();
  if (!plan) return;
  const verb = plan.action === "install" ? "安装" : plan.action === "uninstall" ? "卸载" : "回退";
  void perform(async () => {
    beginOperation(`正在${verb}能力包…`, "正在写入相机，请不要拔线或关机。");
    let receipt;
    let failure;
    try {
      receipt = await post("apply", plan);
    } catch (error) {
      failure = error;
    }
    if (failure) {
      finishOperation("操作失败", friendlyError(failure), "error");
      throw failure;
    }
    // The JSON request can complete while the camera is already rebooting.
    // Return the operation result immediately, then keep the progress panel live
    // while the page waits for the camera to come back.
    selected.clear();
    try { await refresh(); } catch { state = undefined; }
    updateOperation("相机正在重启", "写入已完成，正在等待相机重新连接；通常需要 10–60 秒。请不要拔线。");
    const generation = operationGeneration;
    void waitForCameraReconnect(120000, generation).then(reconnected => {
      if (generation !== operationGeneration) return;
      if (reconnected) {
        finishOperation("操作完成", `相机已重新连接，${verb}结果已更新。`, "ok");
      } else {
        finishOperation("等待相机重连", "写入可能已完成，但相机还没有重新连接。请拔掉 USB 线重新插入，并在相机 USB 菜单选择“仅充电”，再点刷新状态。", "warn");
      }
    });
    return "";
  }, "正在处理能力包…");
});

// The engineering toggle is created per devtools row in makeEngineeringInline()
// and only exists after that package is installed.
$("recover").addEventListener("click", () => perform(async () => {
  await request("recover", { method: "POST" });
  await refresh();
  return "恢复完成。";
}, "正在恢复…"));

$("mode-flash").addEventListener("click", () => setMode("flash"));
$("mode-extensions").addEventListener("click", () => setMode("extensions"));
$("switch-flash").addEventListener("click", () => {
  const action = $("switch-flash")?.dataset?.action;
  if (action === "refresh") void refreshAll();
  else setMode("flash");
});
async function copyText(text) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* WebView may deny the clipboard API; fall through. */ }
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.append(area);
    area.select();
    const copied = document.execCommand("copy");
    area.remove();
    return copied;
  } catch {
    return false;
  }
}

$("copy-diagnostics").addEventListener("click", async () => {
  const chunks = [
    $("prepare-detail")?.textContent || "",
    $("prepare-materials")?.textContent || "",
    $("prepare-result-detail")?.textContent || "",
    $("prepare-raw-error")?.textContent || "",
  ].filter(Boolean);
  if (await copyText(chunks.join("\n\n"))) {
    message("诊断信息已复制，可以粘贴给支持人员。");
  } else {
    message("复制失败；请打开诊断信息手动选择。", true);
  }
});
$("prepare-refresh").addEventListener("click", () => void refreshPrepare());
$("prepare-include-userdata").addEventListener("change", () => renderPrepare());
$("prepare-route").addEventListener("change", event => {
  if (busy) return;
  pendingRestorePlan = undefined;
  renderRestorePlan(null);
  void prepareOperation("route", { route: event.target.value }, "正在切换本地准备路线…");
});
$("prepare-userdata-confirm").addEventListener("input", () => renderPrepare());
$("prepare-restore-mode").addEventListener("change", () => {
  $("prepare-original-manifest-label").hidden = $("prepare-restore-mode").value !== "stock";
  pendingRestorePlan = undefined;
  renderRestorePlan(null);
});
function invalidateRestorePlan() {
  pendingRestorePlan = undefined;
  renderRestorePlan(null);
  renderPrepare();
}
$("prepare-restore-userdata").addEventListener("change", invalidateRestorePlan);
$("prepare-original-manifest").addEventListener("input", invalidateRestorePlan);
$("prepare-restore-userdata-confirm").addEventListener("input", invalidateRestorePlan);
$("prepare-identify").addEventListener("click", () => {
  void prepareOperation("identify", {}, "正在读取普通 USB 相机身份…");
});
$("prepare-unlock").addEventListener("click", () => {
  hidePostWriteGuide();
  const serial = prepare?.state?.serial || prepare?.inventory?.edl?.[0]?.serial;
  if (!serial) { message("没有检测到唯一的 9008 相机，请重新连接深刷线。", true); return; }
  const include_userdata = $("prepare-include-userdata").checked;
  const confirm_userdata = $("prepare-userdata-confirm").value;
  const dataChoice = include_userdata ? "将替换 userdata，当前扩展配置可能丢失。" : "保留当前 /data 与扩展配置。";
  if (!window.confirm(`检测到 9008 相机 ${serial}。\n将备份并准备这台相机的工程引导。\n${dataChoice}\n写入后还需验证启动。是否继续？`)) return;
  void (async () => {
    const result = await prepareOperation("unlock", { serial, confirm: serial, route: prepare?.route?.id,
      include_userdata, confirm_userdata }, "正在执行单次 9008 工程准备（默认保留数据）…");
    if (!result) return;
    await verifyBootWithUsbPolling();
  })();
});
$("prepare-restore").addEventListener("click", () => {
  void (async () => {
    if (busy) return;
    const mode = $("prepare-restore-mode").value;
    const original_manifest = $("prepare-original-manifest").value.trim();
    const include_userdata = $("prepare-restore-userdata").checked;
    const confirm_userdata = $("prepare-restore-userdata-confirm").value;
    const plan = await prepareOperation("restore", { yes: false, mode, original_manifest, include_userdata, confirm_userdata }, "正在生成恢复计划（不写入）…");
    if (!plan?.plan) return;
    pendingRestorePlan = { mode, original_manifest, include_userdata, confirm_userdata, plan: plan.plan };
    renderRestorePlan(plan.plan);
  })();
});
$("prepare-restore-confirm").addEventListener("click", () => {
  if (!pendingRestorePlan?.plan?.plan_sha256) return;
  void (async () => {
    const values = { ...pendingRestorePlan, yes: true, confirm: "RESTORE", plan_sha256: pendingRestorePlan.plan.plan_sha256 };
    delete values.plan;
    const result = await prepareOperation("restore", values, "正在执行已展示的恢复计划…");
    if (!result) return;
    pendingRestorePlan = undefined;
    renderRestorePlan(null);
    await verifyBootWithUsbPolling();
  })();
});
$("prepare-reset").addEventListener("click", () => {
  void prepareOperation("reset", {}, "正在重置准备进度…");
});
$("edl-read-run").addEventListener("click", () => {
  if (busy) return;
  if (!window.confirm("只读：将上传 Firehose loader，读取 GPT 并备份 ABL/devinfo；不会写入任何分区。继续？")) return;
  void (async () => {
    busy = true;
    render();
    beginOperation("正在读取 9008 分区…", "只读操作：不会写入相机。请保持深刷线连接。");
    try {
      const result = await request("edl/read", {
        method: "POST", headers: { "content-type": "application/json" }, body: "{}",
      });
      const lines = [];
      if (result.session) lines.push("会话：" + result.session);
      if (result.sahara?.serial) lines.push("Sahara 序列号：" + result.sahara.serial);
      for (const part of result.partitions || []) {
        lines.push(`${part.name} · LUN${part.lun} · ${part.sectors} 扇区 · ${part.bytes} bytes · ${part.sha256 || "无 SHA-256"}`);
      }
      if (result.directory) lines.push("保存目录：" + result.directory);
      if (result.reset === true) lines.push("已请求退出 9008。");
      const box = $("edl-read-result");
      if (box) {
        box.hidden = false;
        box.textContent = lines.join("\n") || JSON.stringify(result, null, 2);
      }
      finishOperation("只读读取完成", "备份已保存到手机；未写入任何分区。", "ok");
      message("只读读取完成；未写入任何分区。");
    } catch (error) {
      finishOperation("读取失败", friendlyError(error), "error");
      rememberRawError(error);
      message(friendlyError(error), true);
    } finally {
      busy = false;
      render();
    }
  })();
});
$("adb-verify-run").addEventListener("click", () => {
  if (busy) return;
  if (!window.confirm("通过 USB ADB 执行只读验证（id / cmdline / 服务状态），不会改动相机。继续？")) return;
  void (async () => {
    busy = true;
    render();
    beginOperation("正在验证 Root…", "通过 USB ADB 执行只读命令；不会写入相机。");
    try {
      const result = await request("adb/verify", {
        method: "POST", headers: { "content-type": "application/json" }, body: "{}",
      });
      const lines = [];
      if (result.serial) lines.push("序列号：" + result.serial);
      lines.push(result.root ? "Root：是（uid=0）" : "Root：否");
      if (result.id) lines.push("id：" + result.id.split("\n")[0]);
      if (result.cmdline) lines.push("cmdline：" + result.cmdline);
      if (result.cmdline_ok !== undefined) lines.push("cmdline 判定：" + (result.cmdline_ok ? "符合 engineering" : "不符合"));
      if (result.services) lines.push("服务：" + Object.entries(result.services).map(([k, v]) => k + "=" + v).join(" · "));
      if (result.boot_id) lines.push("boot_id：" + result.boot_id);
      if (result.timings) lines.push("耗时：" + JSON.stringify(result.timings));
      const box = $("adb-verify-result");
      if (box) { box.hidden = false; box.textContent = lines.join("\n"); }
      finishOperation("Root 验证完成", result.root ? "相机已 Root 且 cmdline/服务符合工程启动。" : "已连接 ADB，但未确认 Root。", result.root ? "ok" : "warn");
      message(result.root ? "Root 验证通过。" : "ADB 已连接，但 Root 判定未通过；请查看结果。", !result.root);
    } catch (error) {
      finishOperation("Root 验证失败", friendlyError(error), "error");
      rememberRawError(error);
      message(friendlyError(error), true);
    } finally {
      busy = false;
      render();
    }
  })();
});
function showPostWriteGuide(mode) {
  const section = $("post-write-guide");
  if (!section) return;
  const title = $("post-write-title");
  const steps = $("post-write-steps");
  const hint = $("post-write-hint");
  const content = mode === "android"
    ? [
        "拔掉深刷线 / 9008 工程线（它会继续把相机保持在 9008）。",
        "换普通 USB-C 数据线接回手机；优先 USB 3.0/全功能数据线，细充电线可能只枚举 USB 2 导致 Root ADB 验证失败。",
        "让相机开机，等待 30–60 秒；App 出现“Root ADB 已连接”后再点“验证 Root 状态”。",
        "若页面仍显示 9008，拔掉数据线后按相机电源键重启，再重新连接。",
      ]
    : [
        "拔掉深刷线 / 9008 工程线。",
        "换普通 USB-C 数据线接回电脑；优先 USB 3.0/全功能线。",
        "按相机电源键唤醒并等待启动，页面显示 Root ADB 后点“验证启动状态”。",
        "若仍停在 9008 或未识别，重新插拔数据线后再次刷新；不要重复执行解锁写入。",
      ];
  if (title) title.textContent = mode === "android" ? "9008 写入完成：下一步换线验 Root" : "9008 写入完成：下一步换线验启动";
  if (steps) {
    steps.replaceChildren(...content.map((text) => {
      const item = document.createElement("li");
      item.textContent = text;
      return item;
    }));
  }
  if (hint) hint.textContent = "写入已经回读校验；换线、唤醒和重启都不会重复写入分区。";
  section.hidden = false;
}

function validWriteSerial(value) {
  const text = String(value || "").trim().toUpperCase();
  return /^[0-9A-F]{8}$/.test(text) ? text : "";
}

function writeTargetSerial() {
  const candidates = [
    prepare?.usb_state?.target_serial,
    prepare?.state?.serial,
    prepare?.inventory?.edl?.[0]?.serial,
  ];
  for (const item of prepare?.inventory?.usb || []) {
    const match = String(item?.product || "").match(/SN:([0-9A-Fa-f]{8})(?![0-9A-Fa-f])/);
    if (match) candidates.push(match[1]);
    candidates.push(item?.serial);
  }
  for (const value of candidates) {
    const serial = validWriteSerial(value);
    if (serial) return serial;
  }
  return "";
}

function hidePostWriteGuide() {
  const section = $("post-write-guide");
  if (section) section.hidden = true;
}

$("edl-write-run").addEventListener("click", async () => {
  if (busy) return;
  hidePostWriteGuide();
  await refreshPrepare();
  const serial = writeTargetSerial();
  if (!serial) {
    message("无法从 9008 设备读取 8 位序列号。请重新插拔深刷线，确认相机显示 9008/EDL 已连接后再试；不会写入。", true);
    return;
  }
  if (!window.confirm(`写入解锁会把候选 ABL 写入相机、把 devinfo 改为解锁标志。\n目标：${serial}\n会先备份，每次写入后回读校验，失败自动回滚；userdata 不写。是否继续？`)) return;
  if (!window.confirm("最后确认：写入期间请保持深刷线连接和 App 前台。开始写入？")) return;
  void (async () => {
    busy = true;
    render();
    beginOperation("正在写入解锁…", "先备份 ABL/devinfo，再写入并回读校验；不要拔线。");
    try {
      const result = await request("edl/write", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ confirm: "WRITE", serial }),
      });
      const lines = [];
      if (result.session) lines.push("会话：" + result.session);
      if (result.target?.serial) lines.push("目标：" + result.target.serial);
      const devinfo = result.devinfo || {};
      if (devinfo.before_sha256) lines.push(`devinfo：${devinfo.before_sha256} → ${devinfo.after_sha256 || "—"}（flags ${JSON.stringify(devinfo.flags_before || {})} → ${JSON.stringify(devinfo.flags_after || {})}）`);
      if (result.abl?.candidate_sha256) lines.push("候选 ABL：" + result.abl.candidate_sha256);
      if (result.abl?.slots_written?.length) lines.push("已写入槽：" + result.abl.slots_written.join(", "));
      if (result.abl?.slots_unchanged?.length) lines.push("无需写入槽：" + result.abl.slots_unchanged.join(", "));
      for (const [name, entry] of Object.entries(result.writes || {})) lines.push(`回读校验：${name} ${entry.sha256}`);
      if (result.directory) lines.push("回执目录：" + result.directory);
      lines.push(result.reset === true ? "已请求退出 9008；相机重启后请等待启动。" : "未请求 reset；请按提示处理。");
      const box = $("edl-write-result");
      if (box) { box.hidden = false; box.textContent = lines.join("\n"); }
      showPostWriteGuide("android");
      finishOperation("写入完成", result.reset === true ? "已回读校验；请按页面步骤换普通数据线并验 Root。" : "已回读校验；请按提示处理。", "ok");
      message("写入完成并已回读校验；userdata 未写。下一步：拔深刷线、换普通数据线、验证 Root。");
      await refreshPrepare().catch(() => {});
    } catch (error) {
      finishOperation("写入失败", friendlyError(error), "error");
      rememberRawError(error);
      message(friendlyError(error), true);
    } finally {
      busy = false;
      render();
    }
  })();
});
$("prepare-verify-boot").addEventListener("click", () => {
  void prepareOperation("verify-boot", { timeout: 120 }, "正在重新检测启动状态（最长 120 秒）…");
});
$("prepare-repair").addEventListener("click", () => {
  const serial = prepare?.state?.serial;
  if (!serial) { message("请先确认相机身份。", true); return; }
  void prepareOperation("repair", { serial, confirm: serial }, "正在修复原厂启动服务…");
});

window.addEventListener("pagehide", stopUsbPolling, { once: true });

let idleUsbTimer;
function startUsbWatch() {
  if (idleUsbTimer) return;
  idleUsbTimer = setInterval(() => {
    if (document.hidden || busy || operationActive || !prepare || prepare.error) return;
    void refreshUsbState();
  }, 5000);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && prepare && !prepare.error) void refreshUsbState();
  });
}

$("cloud-check").addEventListener("click", () => void checkCloud());

// A normal-USB camera is a valid starting state for preparation, but package
// status requires Root ADB. Do not turn that expected state into a red API
// error banner; the preparation panel owns the next action.
initI18n();
await loadCapabilities();
applyCapabilities();
try {
  await refresh();
} catch (error) {
  const expected = expectedNoRoot(error);
  state = undefined;
  if (expected) { clearRawError(); message("", false); }
  else message(friendlyError(error), true);
}
await refreshPrepare();
render();
void loadCloudStatus();
chooseInitialMode();
applyCapabilities();
renderModes();
startUsbWatch();
document.body.dataset.initialized = "true";
