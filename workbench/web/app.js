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
  const connection = $("connection");
  connection.textContent = state?.mode === "fixture" ? "模拟设备" : state ? "相机已连接" : "等待设备";
  connection.dataset.tone = state?.mode === "fixture" ? "demo" : state ? "connected" : "";
  $("engineering").hidden = !state?.installed?.["devtools-ui"];
  $("engineering-toggle").checked = !!state?.engineeringEnabled;
  controls();
  renderPrepare();
}

function controls() {
  const blocked = busy || !state || state.pending || !selected.size;
  $("install").disabled = blocked || [...selected].some(id => !state.available[id]);
  $("uninstall").disabled = blocked || [...selected].some(id => !state.installed[id]);
  $("rollback").disabled = blocked;
  $("recover").hidden = !state?.pending;
  $("recover").disabled = busy;
  $("refresh").disabled = busy;
  $("import-submit").disabled = busy;
  $("engineering-toggle").disabled = busy || !!state?.pending;
}

async function refresh() {
  state = await request("state");
  selected = new Set([...selected].filter(id => state.available[id] || state.installed[id]));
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
    return `已导入 ${names[result.id][0]} ${result.version}。`;
  }, "正在验证能力包…");
});

for (const action of ["install", "uninstall", "rollback"]) {
  $(action).addEventListener("click", () => perform(async () => {
    const packages = [...selected];
    const plan = await post("plan", { action, packages });
    pendingPlan = { action, packages, token: plan.token };
    const details = plan.packages.map(id => {
      const type = action === "rollback" ? (plan.after[id] ? "恢复" : "撤销安装") :
        action === "uninstall" ? "卸载" : plan.before[id] ? "更新" : "安装";
      const version = plan.after[id] || plan.before[id];
      return make("li", {}, `${type} ${names[id][0]} ${version}`);
    });
    $("plan").replaceChildren(...details);
    $("review").showModal();
    return "";
  }, "正在检查依赖…"));
}

$("dismiss").addEventListener("click", () => $("review").close());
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

await perform(async () => { await refresh(); return ""; }, "正在读取设备…");
await refreshPrepare();
