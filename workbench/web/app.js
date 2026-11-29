const $ = id => document.getElementById(id);
const session = document.querySelector('meta[name="a5-session"]').content;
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

function packageName(id) { return names[id]?.[0] || id; }
function nativeState() { return state?.native || {}; }
function nativeEntries() {
  const native = nativeState(), available = native.available || {}, installed = native.installed || {};
  const ids = new Set([...Object.keys(available), ...(installed.id ? [installed.id] : Object.keys(installed))]);
  return [...ids].map(id => ({ id, available: available[id], installed: installed.id === id ? installed : typeof installed[id] === "string" ? { id, version: installed[id] } : installed[id], runtime: native.runtime?.packages?.[id] }));
}
function isNative(id) { return nativeEntries().some(entry => entry.id === id); }
function selectedKinds() { return new Set([...selected].map(id => isNative(id) ? "native" : "four")); }

async function request(action, options = {}) {
  const response = await fetch("/api/" + action, {
    ...options,
    headers: { "x-a5-session": session, ...options.headers },
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error ?? "工作台操作失败。");
  return data;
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
  const materials = prepare.materials || {};
  const deps = prepare.dependencies || {};
  const phases = { ordinary: "普通 USB", edl: "9008/EDL", root_adb: "Root ADB", multiple: "多台设备", unavailable: "未检测", absent: "未检测" };
  const next = stateInfo.next || "无";
  summary.textContent = `相机：${phases[inventory.mode] || inventory.mode || "未知"} · 准备阶段：${stateInfo.phase || "未知"} · 下一步：${next}`;
  const parts = [];
  if (stateInfo.serial) parts.push("序列号 " + stateInfo.serial);
  parts.push("材料：" + (materials.ready ? "已就绪" : "未就绪" + (materials.missing?.length ? "（缺 " + materials.missing.join("、") + "）" : "")));
  if (materials.directory) parts.push("目录 " + materials.directory);
  parts.push("依赖：pyusb=" + (deps.pyusb ? "有" : "无") + " edlclient=" + (deps.edlclient ? "有" : "无") + " adb=" + (deps.adb ? "有" : "无"));
  if (prepare.restore?.available) parts.push("可恢复会话：" + prepare.restore.session);
  detail.textContent = parts.join(" · ");
  $("prepare-refresh").disabled = busy;
  $("prepare-identify").disabled = busy || inventory.mode === "multiple";
  $("prepare-unlock").disabled = busy || !materials.ready || !stateInfo.serial;
  $("prepare-restore").disabled = busy || !prepare.restore?.available;
  $("prepare-reset").disabled = busy;
}

async function refreshPrepare() {
  try { prepare = await request("prepare"); }
  catch (error) { prepare = { error: error.message }; }
  renderPrepare();
}

async function prepareOperation(action, values, notice) {
  if (busy) return;
  busy = true;
  render();
  message(notice);
  try {
    const result = await post("prepare/" + action, values);
    await refreshPrepare();
    await refresh();
    return result;
  } catch (error) {
    message(error.message, true);
    return null;
  } finally {
    busy = false;
    render();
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
    list.append(row);
  }
  renderNative();
  const targetBanner=$("target-test-banner");
  if (targetBanner) {targetBanner.hidden=!state?.targetTest;targetBanner.textContent="TARGET TEST / NOT FOR PUBLICATION · Phase A · ADAPTERS DISABLED";}
  const connection = $("connection");
  connection.textContent = state?.mode === "fixture" ? "模拟设备" : state ? "相机已连接" : "等待设备";
  connection.dataset.tone = state?.mode === "fixture" ? "demo" : state ? "connected" : "";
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
$("refresh").addEventListener("click", () => perform(async () => { await refresh(); return "状态已更新。"; }, "正在读取状态…"));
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
$("prepare-identify").addEventListener("click", () => {
  void prepareOperation("identify", {}, "正在读取普通 USB 相机身份…");
});
$("prepare-unlock").addEventListener("click", () => {
  const serial = prepare?.state?.serial;
  if (!serial) { message("请先在普通 USB 模式下确认相机身份。", true); return; }
  if (!prepare?.materials?.ready) { message("工程材料未就绪，请先按提示放置四件材料。", true); return; }
  if (!window.confirm(`将向相机写入解锁 devinfo、工厂 ABL 和工程 userdata。\n\n目标序列号：${serial}\n请确认这是你的实验机，且已备份。\n\n继续？`)) return;
  if (!window.confirm("最后一次确认：本次 9008 会话会写入并重启相机。继续执行？")) return;
  void prepareOperation("unlock", { serial, confirm: serial }, "正在执行单次 9008 工程准备…");
});
$("prepare-restore").addEventListener("click", () => {
  void (async () => {
    if (busy) return;
    const plan = await prepareOperation("restore", { yes: false }, "正在生成恢复计划…");
    if (!plan?.plan) return;
    const summary = JSON.stringify(plan.plan, null, 2).slice(0, 1500);
    if (!window.confirm(`恢复计划：\n${summary}\n\n确认写入原厂引导？`)) return;
    if (!window.confirm("最后一次确认：恢复会写入并重启相机。继续？")) return;
    await prepareOperation("restore", { yes: true, confirm: "RESTORE" }, "正在恢复原厂引导…");
  })();
});
$("prepare-reset").addEventListener("click", () => {
  if (!window.confirm("只重置本机准备进度记录，不会改动相机。继续？")) return;
  void prepareOperation("reset", {}, "正在重置准备进度…");
});

for (const [id, button] of [["photo-enhance", "import-photo"], ["devtools-ui", "import-devtools"]]) {
  $(button).addEventListener("click", () => perform(async () => {
    const result = await post("import-bundled", { id });
    await refresh();
    return `已导入随包能力 ${packageName(result.id)} ${result.version}。`;
  }, "正在验证随包能力…"));
}

await perform(async () => { await refresh(); return ""; }, "正在读取设备…");
await refreshPrepare();
