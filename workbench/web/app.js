const $ = id => document.getElementById(id);
const sessionMeta = document.querySelector('meta[name="a5-session"]');
let session = sessionMeta?.content || "";
const names = {
  foundation: ["Foundation", "启动、依赖与安装恢复"],
  a5CLI: ["a5CLI", "命令行与双屏诊断"],
  "photo-enhance": ["照片强化", "照片 LUT、实时取景、2x、裁切与 JPEG+RAW"],
  "devtools-ui": ["工程界面", "FactoryMode 与二次下拉调试页"],
};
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

async function apiResponse(action, options) {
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
  return /Selected camera|no engineering Root ADB|Root ADB|does not have Root/i.test(error?.message || "");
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
    message(failure.message, true);
    throw failure;
  }
  if (!result.data || typeof result.data !== "object" || Array.isArray(result.data)) {
    const failure = apiError(result.response.status, "响应不是有效的 JSON 回执。", !isRead);
    message(failure.message, true);
    throw failure;
  }
  return result.data;
}

function post(action, values) {
  return request(action, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(values) });
}

function message(text, error = false) {
  const node = $("message");
  node.hidden = !text;
  node.textContent = text;
  node.dataset.tone = error ? "error" : "normal";
}

function make(tag, attributes = {}, content) {
  const node = document.createElement(tag);
  Object.assign(node, attributes);
  if (content) node.textContent = content;
  return node;
}

function renderPrepare() {
  const summary = $("prepare-summary"), detail = $("prepare-detail");
  if (!summary) return;
  if (!prepare) { summary.textContent = "正在读取设备准备状态…"; detail.textContent = ""; return; }
  if (prepare.error) { summary.textContent = "设备准备工具不可用：" + prepare.error; detail.textContent = ""; return; }
  const inventory = prepare.inventory || {};
  const stateInfo = prepare.state || {};
  document.body.dataset.preparePhase = stateInfo.phase || "";
  const materials = prepare.materials || {};
  const route = prepare.route || {};
  const deps = prepare.dependencies || {};
  const usb = prepare.usb_state || {};
  const phases = { ordinary: "普通 USB", edl: "9008/EDL", root_adb: "Root ADB", multiple: "多台设备", unavailable: "未检测", absent: "未检测", none: "未连接" };
  const next = stateInfo.steps?.[stateInfo.next]?.label || stateInfo.next
    || (usb.state === "dji-normal-no-adb" ? "进入 9008 / EDL" : "无");
  summary.textContent = `相机：${phases[inventory.mode] || inventory.mode || "未知"} · 准备阶段：${phases[stateInfo.phase] || stateInfo.phase || "未知"} · 下一步：${next}`;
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
  const materialRows = [
    `路线：${route.label || route.id || "未选择"}`,
    `devinfo：${route.devinfo_mode || materials.devinfo_generation || "未说明"}`,
    ablHash ? `候选 ABL SHA-256：${ablHash}` : "候选 ABL：等待材料状态",
    loaderHash ? `Firehose loader SHA-256：${loaderHash}` : "Firehose loader：等待材料状态",
  ];
  $("prepare-materials").textContent = materialRows.join(" · ");
  const usbWords = { "adb-ready": "ADB 已就绪", "fastboot-ready": "Fastboot 已就绪（本流程不用）",
    "dji-normal-no-adb": "DJI 普通 USB，ADB 未就绪", "edl-9008": "9008/EDL 已就绪",
    "qdl-900e": "900e/QDL 中间态", absent: "未发现相机 USB", "usb-other": "发现其他 USB 设备" };
  $("prepare-usb").textContent = `USB 状态：${usbWords[usb.state] || usb.state || "未检测"}${usb.message ? " · " + usb.message : ""}${usb.authorization_hint ? " · " + usb.authorization_hint : ""}`;
  $("prepare-usb").dataset.state = usb.state || "";
  const guard = prepare.data_guard || {};
  const extensions = prepare.extensions_installed;
  $("prepare-guard").textContent = extensions === true
    ? "数据保护：检测到已安装扩展；默认保留当前 /data 与扩展配置。写入 userdata 必须再次输入本机序列号。"
    : "数据保护：" + (guard.message || (guard.status === "clear" ? "未检测到已安装扩展；默认仍不写 userdata。" : "状态未知；默认不写 userdata。"));
  const boot = prepare.boot_verification || stateInfo.boot_verification || {};
  const bootWords = { pending: "等待启动验证（尚未完成）", ok: "启动验证通过", repaired: "已修复并通过启动验证", needs_replug: "需现场重插/唤醒后重新检测", failed: "启动验证失败；请保留回执并现场处理" };
  $("prepare-boot").textContent = boot.status ? "启动验证：" + (bootWords[boot.status] || boot.status) + (boot.message ? " · " + boot.message : "") : "启动验证：尚未开始";
  $("prepare-boot").dataset.status = boot.status || "";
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
  $("prepare-unlock").disabled = busy || usb.state === "qdl-900e" || inventory.mode !== "edl" || ["ok", "in-progress", "failed"].includes(stateInfo.steps?.prepare?.status) || !!prepareWarning || !(materials.ready_for_default ?? materials.ready) || !stateInfo.serial || (include.checked && $("prepare-userdata-confirm").value !== stateInfo.serial);
  $("prepare-verify-boot").disabled = busy || !["pending", "needs_replug", "failed"].includes(boot.status);
  $("prepare-repair").disabled = busy || !boot.repair_available || !stateInfo.serial;
  $("prepare-restore").disabled = busy || !prepare.restore?.available;
  $("prepare-reset").disabled = busy;
  const restoreUserdata = $("prepare-restore-userdata");
  $("prepare-restore-userdata-confirm-label").hidden = !restoreUserdata.checked;
  $("prepare-restore-userdata-confirm").disabled = busy || !restoreUserdata.checked;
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
    if (prepare) prepare.usb_state = result.usb_state || result;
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

async function refreshPrepare() {
  try { prepare = await request("prepare"); }
  catch (error) { prepare = { error: error.message }; }
  renderPrepare();
  if (!prepare.error) await refreshUsbState();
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
      if (!expectedNoRoot(error)) message(error.message, true);
    }
    if (action === "restore" && result.plan) message("恢复计划已生成，核对后再确认写入。");
    else if (action === "verify-boot" || action === "repair") {
      const boot = result.boot_verification || {};
      message(boot.status === "ok" ? "启动验证通过。" : boot.status === "repaired" ? "原厂启动已修复并通过验证。" : boot.message || "启动尚未验证，请查看设备准备状态。", !result.complete);
    } else if (action === "unlock" || action === "restore") {
      if (result.ok === true && result.warning) {
        message(`写入已完成，但后续状态整理出现警告：${result.warning}${result.session ? `（会话：${result.session}）` : ""}。请继续启动验证或检查当前状态。`, true);
      } else message("写入已校验，正在继续确认启动状态。");
    }
    else if (action === "identify") message("已核对相机身份，进入 9008 后可继续准备。");
    else if (action === "route") message(`准备路线已切换为${prepare?.route?.label || "所选路线"}。`);
    else if (action === "reset") message("本机准备进度已归档。");
    return result;
  } catch (error) {
    await refreshPrepare();
    message(error.message, true);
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
  holder.append(make("strong", {}, `恢复计划：${plan.mode === "stock" ? "原厂恢复" : "会话回滚"}`));
  if (plan.session) holder.append(make("div", {}, "会话：" + plan.session));
  holder.append(make("div", {}, "计划 SHA-256：" + plan.plan_sha256));
  const list = make("ul");
  for (const [name, entry] of entries) list.append(make("li", {}, `${name} · ${entry.sha256 || "无哈希"}`));
  holder.append(list);
  holder.hidden = false;
  $("prepare-restore-confirm").hidden = false;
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
    list.append(row);
  }
  renderNative();
  const targetBanner=$("target-test-banner");
  if (targetBanner) {targetBanner.hidden=!state?.targetTest;targetBanner.textContent="TARGET TEST / NOT FOR PUBLICATION · Phase A · ADAPTERS DISABLED";}
  const connection = $("connection");
  const usb = prepare?.usb_state || {};
  const usbReady = ["adb-ready", "fastboot-ready", "dji-normal-no-adb", "edl-9008", "qdl-900e"].includes(usb.state);
  connection.textContent = state?.mode === "fixture" ? "模拟设备"
    : state ? "相机已连接"
    : usb.state === "edl-9008" ? "9008/EDL 已连接"
    : usb.state === "dji-normal-no-adb" ? "普通 USB 已连接"
    : usb.state === "qdl-900e" ? "900e 中间态"
    : usb.state === "adb-ready" ? "ADB 已连接"
    : "等待设备";
  connection.dataset.tone = state?.mode === "fixture" ? "demo" : (state || usbReady) ? "connected" : "";
  $("engineering").hidden = !!state?.targetTest || !state?.installed?.["devtools-ui"];
  $("engineering-toggle").checked = !!state?.engineeringEnabled;
  controls();
  renderPrepare();
}

function renderNative() {
  const section = $("native-section"), list = $("native-packages"), native = nativeState(), entries = nativeEntries();
  list.replaceChildren();
  section.hidden = !native.supported && !native.pending && !entries.length && !native.error;
  if (section.hidden) return;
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

function controls() {
  const native = nativeState(), mixed = selectedKinds().size > 1;
  const blocked = busy || !state || state.pending || native.pending || !selected.size || mixed;
  $("install").disabled = blocked || [...selected].some(id => isNative(id) ? !nativeEntries().find(entry => entry.id === id)?.available : !state.available[id]);
  $("uninstall").disabled = !!state?.targetTest || blocked || [...selected].some(id => isNative(id) ? !nativeEntries().find(entry => entry.id === id)?.installed : !state.installed[id]);
  $("rollback").disabled = blocked;
  $("recover").hidden = !(state?.pending || native.pending);
  $("recover").disabled = busy;
  $("refresh").disabled = busy;
  $("import-submit").disabled = busy;
  $("engineering-toggle").disabled = busy || !!state?.pending;
  const hint = $("selection-hint");
  hint.hidden = !mixed;
  hint.textContent = mixed ? "四包与 native 能力包使用不同安装账本；请一次只选择一个分组。" : "";
}

async function refresh() {
  state = await request("state");
  selected = new Set([...selected].filter(id => state.available[id] || state.installed[id] || nativeEntries().some(entry => entry.id === id && (entry.available || entry.installed))));
  if (firstLoad && !Object.keys(state.installed).length) selected = new Set(["foundation", "a5CLI"]);
  firstLoad = false;
}

async function perform(operation, notice) {
  if (busy) return;
  busy = true;
  render();
  message(notice);
  try {
    const result = await operation();
    if (typeof result === "string") message(result);
  } catch (error) {
    message(error.message, true);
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
    state,
    preparation: prepare,
    note: "Review for serial numbers, local paths and media details before sharing.",
  };
  const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "action5-workbench-diagnostics.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  message("诊断文件已生成，请先检查内容再分享。");
});
$("refresh").addEventListener("click", () => perform(async () => {
  await refreshPrepare();
  try {
    await refresh();
    return "状态已更新。";
  } catch (error) {
    if (expectedNoRoot(error)) return "设备准备状态已更新；Root ADB 尚未就绪。";
    throw error;
  }
}, "正在读取状态…"));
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

for (const action of ["install", "uninstall", "rollback"]) {
  $(action).addEventListener("click", () => perform(async () => {
    const packages = [...selected];
    const plan = await post("plan", { action, packages });
    pendingPlan = { action, packages, token: plan.token };
    const details = plan.domain === "native" ? nativePlanDetails(plan) : plan.packages.map(id => {
      const type = action === "rollback" ? (plan.after[id] ? "恢复" : "撤销安装") :
        action === "uninstall" ? "卸载" : plan.before[id] ? "更新" : "安装";
      const version = plan.after[id] || plan.before[id];
      return make("li", {}, `${type} ${packageName(id)} ${version}`);
    });
    if (plan.storage) details.push(make("li", {}, `/data 余量 ${plan.storage.free_bytes} bytes；本次安全需求 ${plan.storage.required_bytes} bytes；inode ${plan.storage.free_inodes}/${plan.storage.required_inodes}；pending=${plan.storage.pending}`));
    $("plan").replaceChildren(...details);
    $("review").showModal();
    return "";
  }, "正在检查依赖…"));
}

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
  void perform(async () => {
    const receipt = await post("apply", plan);
    selected.clear();
    await refresh();
    return receipt.phase === "committed" ? "操作完成，设备已通过状态检查。" : "操作结束，请查看当前状态。";
  }, "正在处理能力包…");
});

$("engineering-toggle").addEventListener("change", event => {
  const enabled = event.target.checked;
  const previous = state.engineeringEnabled;
  state.engineeringEnabled = enabled;
  void perform(async () => {
    try {
      await post("engineering", { enabled });
    } catch (error) {
      state.engineeringEnabled = previous;
      throw error;
    }
    await refresh();
    return enabled ? "工程界面已启用。" : "工程界面已隐藏。";
  }, "正在更新机身工程界面…");
});
$("recover").addEventListener("click", () => perform(async () => {
  await request("recover", { method: "POST" });
  await refresh();
  return "恢复完成。";
}, "正在恢复…"));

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
  const serial = prepare?.state?.serial;
  if (!serial) { message("请先在普通 USB 模式下确认相机身份。", true); return; }
  const include_userdata = $("prepare-include-userdata").checked;
  const confirm_userdata = $("prepare-userdata-confirm").value;
  const dataChoice = include_userdata ? "将替换 userdata，当前扩展配置可能丢失。" : "保留当前 /data 与扩展配置。";
  if (!window.confirm(`将备份并准备相机 ${serial} 的工程引导。\n${dataChoice}\n写入后还需验证启动。是否继续？`)) return;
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
$("prepare-verify-boot").addEventListener("click", () => {
  void prepareOperation("verify-boot", { timeout: 120 }, "正在重新检测启动状态（最长 120 秒）…");
});
$("prepare-repair").addEventListener("click", () => {
  const serial = prepare?.state?.serial;
  if (!serial) { message("请先确认相机身份。", true); return; }
  void prepareOperation("repair", { serial, confirm: serial }, "正在修复原厂启动服务…");
});

window.addEventListener("pagehide", stopUsbPolling, { once: true });

for (const [id, button] of [["photo-enhance", "import-photo"], ["devtools-ui", "import-devtools"]]) {
  $(button).addEventListener("click", () => perform(async () => {
    const result = await post("import-bundled", { id });
    await refresh();
    return `已导入随包能力 ${packageName(result.id)} ${result.version}。`;
  }, "正在验证随包能力…"));
}

// A normal-USB camera is a valid starting state for preparation, but package
// status requires Root ADB. Do not turn that expected state into a red API
// error banner; the preparation panel owns the next action.
try {
  await refresh();
} catch (error) {
  const expected = expectedNoRoot(error);
  if (!expected) message(error.message, true);
  else {
    state = undefined;
    message("相机在普通 USB 或尚未 Root；先完成设备准备，能力包状态随后出现。", false);
  }
}
await refreshPrepare();
render();
