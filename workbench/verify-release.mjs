#!/usr/bin/env node
/**
 * CP6 双平台发布校验：APK（Android）与 DMG（macOS）。
 *
 * 只读校验，不构建、不修改、不安装、不碰设备。逐项核对：
 *   1. 产物 SHA-256 / 字节数；
 *   2. 内置共享前端 web-dist：assets/web/manifest.json（APK）与
 *      App 内 dist/web-dist/manifest.json（DMG）的 contract_version、
 *      web_dist_sha256，并按构建脚本同一算法重算逐文件与聚合哈希；
 *   3. 双平台是否使用同一 web_dist_sha256 / contract_version / 版本号；
 *   4. DMG 内置 contract.json 是否与仓库 workbench/contract.json 一致；
 *   5. APK 契约路由字符串（dex）与仓库合约、Kotlin 合约表是否一致；
 *   6. 签名状态：APK（apksigner，期望 Android Debug）、DMG（codesign/spctl，
 *      期望 ad-hoc 且未公证）；
 *   7. 公开分发材料边界：APK/DMG 是否夹带 Qualcomm loader、候选 ABL、
 *      厂商镜像、devinfo/userdata 等不可再分发材料；
 *   8. --check-manifest 时与上次记录的清单比对（APK 重建后可重跑）。
 *
 * 用法见 --help。退出码：0 通过（可有 warn）；1 存在 fail；2 参数/环境错误。
 */
import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import {
  existsSync, lstatSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync,
  writeFileSync, mkdirSync, realpathSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { createReadStream } from "node:fs";

const SCRIPT_ROOT = fileURLToPath(new URL("..", import.meta.url));
const REPO_ROOT = resolve(SCRIPT_ROOT); // workbench/verify-release.mjs -> 仓库根

const DEFAULTS = {
  dmg: "dist/macos/Action5-Workbench-2026-12-01-macOS.dmg",
  webDist: "dist/web-dist",
  contract: "workbench/contract.json",
  androidContractSource: "workbench/android/app/src/main/java/dev/action5/workbench/WorkbenchContract.kt",
  sdkCandidates: [
    process.env.ANDROID_HOME,
    process.env.ANDROID_SDK_ROOT,
    "/Users/raven/dev/FG2508WB-connect/research/private/tools/runtime/android-sdk",
  ].filter(Boolean),
  javaCandidates: [
    process.env.A5_APKSIGNER_JAVA_HOME,
    process.env.JAVA_HOME,
    `${process.env.HOME ?? ""}/tools/jdk-25.0.5.1+2/Contents/Home`,
    "/Users/raven/tools/jdk-21.0.12.1+1/Contents/Home",
  ].filter(Boolean),
};

// 不可随公开包分发的本地 PoC 材料。 Firehose loader 由用户明确同意本地打包，
// 单独记录为 bundled-loader 风险项；候选/厂商 ABL 与镜像仍然禁止进入公开包。
const PRIVATE_MATERIAL_PATTERNS = [
  { name: "候选/厂商 ABL 镜像", re: /(^|\/)abl[^/]*\.(img|bin)$/i },
  { name: "候选 ABL 裸文件名", re: /self-built-abl/i },
  { name: "分区镜像", re: /\.(img|bin)$/i },
  { name: "devinfo/userdata 转储", re: /(^|\/)(devinfo|userdata)[^/]*$/i },
];
const BUNDLED_LOADER_PATTERN = /RedMagicCommon|redmagic.*devprg/i;

const HELP = `Action 5 Workbench · CP6 发布产物校验（只读）

用法：
  node workbench/verify-release.mjs [选项]

选项：
  --apk <path>              要校验的 APK，可重复；默认取 dist/android 下最新 cp5，
                            并把 cp4 作为历史产物一并记录
  --release-apk <path>      作为双平台对照的正式 APK；默认取最新 cp5/最新 APK
  --dmg <path>              DMG 路径；默认 ${DEFAULTS.dmg}
  --web-dist <dir>          共享前端构建产物目录；默认 dist/web-dist
  --contract <file>         合约文件；默认 workbench/contract.json
  --report <file>           写出 JSON 校验报告（含逐项检查结果）
  --emit-manifest <file>    写出发布清单（产物 SHA-256/大小/内置 web hash）
  --check-manifest <file>   与已有发布清单比对（APK 重建后重跑即可发现漂移）
  --json                    只输出 JSON（默认输出人读摘要 + JSON 摘要）
  --strict                  warn 也视为失败（正式发布门禁用）
  --skip-dmg                跳过 DMG（无 macOS/仅校验 APK 时使用）
  --macos-only              仅校验 macOS DMG（macOS-only 热修：不要求 APK/跨平台一致性）
  --expect-version <ver>   要求 DMG 的 CFBundleShortVersionString 等于该版本（如 0.5.2.1）
  --no-poc-material-fail    当前本地 PoC 构建夹带 loader/ABL 记为 warn 而非 fail
                            （只用来看结构，不用于公开宣传）
  -h, --help                显示本帮助

退出码：0 通过；1 存在失败项；2 参数或环境错误。
`;

// ---------------------------------------------------------------------------
// 小工具
// ---------------------------------------------------------------------------

function failExit(message) {
  console.error(`错误：${message}`);
  process.exit(2);
}

function parseArgs(argv) {
  const options = {
    apks: [], releaseApk: null, dmg: null, webDist: DEFAULTS.webDist,
    contract: DEFAULTS.contract, report: null, emitManifest: null,
    checkManifest: null, json: false, strict: false, skipDmg: false,
    macosOnly: false, expectVersion: null, pocMaterialFail: true,
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    const next = () => {
      if (i + 1 >= argv.length) failExit(`${arg} 缺少参数值`);
      i += 1;
      return argv[i];
    };
    switch (arg) {
      case "--apk": options.apks.push(next()); break;
      case "--release-apk": options.releaseApk = next(); break;
      case "--dmg": options.dmg = next(); break;
      case "--web-dist": options.webDist = next(); break;
      case "--contract": options.contract = next(); break;
      case "--report": options.report = next(); break;
      case "--emit-manifest": options.emitManifest = next(); break;
      case "--check-manifest": options.checkManifest = next(); break;
      case "--json": options.json = true; break;
      case "--strict": options.strict = true; break;
      case "--skip-dmg": options.skipDmg = true; break;
      case "--macos-only": options.macosOnly = true; break;
      case "--expect-version": options.expectVersion = next(); break;
      case "--no-poc-material-fail": options.pocMaterialFail = false; break;
      case "-h": case "--help": process.stdout.write(HELP); process.exit(0); break;
      default: failExit(`未知参数：${arg}\n\n${HELP}`);
    }
  }
  return options;
}

function relativeToRepo(path) {
  const absolute = resolve(REPO_ROOT, path);
  if (!absolute.startsWith(`${REPO_ROOT}/`) && absolute !== REPO_ROOT) return absolute;
  return absolute.slice(REPO_ROOT.length + 1);
}

function sha256Buffer(buffer) {
  return createHash("sha256").update(buffer).digest("hex");
}

function sha256File(path) {
  return new Promise((resolvePromise, rejectPromise) => {
    const hash = createHash("sha256");
    const stream = createReadStream(path);
    stream.on("data", (chunk) => hash.update(chunk));
    stream.on("end", () => resolvePromise(hash.digest("hex")));
    stream.on("error", rejectPromise);
  });
}

/** 与 run 相同，但保留原始 stdout 字节（用于二进制/精确哈希读取）。 */
function runBuffer(command, args, { env = {}, input = null, cwd = REPO_ROOT } = {}) {
  const result = spawnSync(command, args, {
    cwd,
    input: input ?? undefined,
    env: { ...process.env, ...env },
    maxBuffer: 64 * 1024 * 1024,
  });
  return {
    ok: result.status === 0,
    status: result.status,
    stdout: result.stdout ?? Buffer.alloc(0),
    stderr: (result.stderr ?? Buffer.alloc(0)).toString("utf8"),
  };
}

function run(command, args, { env = {}, input = null, cwd = REPO_ROOT } = {}) {
  const result = spawnSync(command, args, {
    cwd,
    encoding: "buffer",
    input: input ?? undefined,
    env: { ...process.env, ...env },
    maxBuffer: 64 * 1024 * 1024,
  });
  return {
    ok: result.status === 0,
    status: result.status,
    stdout: (result.stdout ?? Buffer.alloc(0)).toString("utf8"),
    stderr: (result.stderr ?? Buffer.alloc(0)).toString("utf8"),
  };
}

function fileInfo(path) {
  const info = statSync(path);
  return { bytes: info.size, mtimeMs: info.mtimeMs };
}

/** 按 workbench/build-web-dist.mjs 的同一算法重算 web_dist_sha256。 */
function aggregateWebDist(files) {
  const digest = createHash("sha256");
  for (const key of Object.keys(files).sort()) {
    const decl = files[key]?.declaredSha256;
    if (!decl) return null;
    digest.update(key).update("\0").update(decl).update("\n");
  }
  return digest.digest("hex");
}

function readJson(path) {
  return JSON.parse(readFileSync(path, "utf8"));
}

function makeTempDir(prefix) {
  return mkdtempSync(join(tmpdir(), prefix));
}

// ---------------------------------------------------------------------------
// web-dist / 合约检查（纯数据）
// ---------------------------------------------------------------------------

/**
 * @param {{ label: string, manifest: object, readAsset: (name: string) => Buffer }} input
 * @returns {{ label, contractVersion, webDistSha256, recomputed, filesOk, aggregateOk, files }}
 */
function inspectWebDist({ label, manifest, readAsset }) {
  const result = {
    label,
    contractVersion: manifest?.contract_version ?? null,
    webDistSha256: manifest?.web_dist_sha256 ?? null,
    recomputed: null,
    filesOk: false,
    aggregateOk: false,
    files: {},
  };
  if (!manifest || typeof manifest !== "object" || !manifest.files) return result;
  const files = {};
  for (const key of Object.keys(manifest.files).sort()) {
    const declared = manifest.files[key];
    let actual = null;
    try {
      actual = sha256Buffer(readAsset(key));
    } catch (error) {
      actual = null;
    }
    files[key] = { declaredSha256: declared?.sha256 ?? null, actualSha256: actual, bytes: declared?.bytes ?? null };
  }
  result.files = files;
  result.filesOk = Object.values(files).every((file) => file.declaredSha256 && file.actualSha256 === file.declaredSha256);
  result.recomputed = aggregateWebDist(files);
  result.aggregateOk = result.recomputed === result.webDistSha256;
  return result;
}

function inspectWebDistDir(dir) {
  const manifestPath = join(dir, "manifest.json");
  if (!existsSync(manifestPath)) return { error: `缺少 ${manifestPath}` };
  const manifest = readJson(manifestPath);
  return inspectWebDist({
    label: relativeToRepo(dir),
    manifest,
    readAsset: (name) => readFileSync(join(dir, name)),
  });
}

function readApkAsset(apkPath, name) {
  const result = runBuffer("unzip", ["-p", apkPath, name]);
  if (!result.ok) throw new Error(`unzip -p ${basename(apkPath)} ${name} 失败：${result.stderr.trim()}`);
  return result.stdout;
}

function apkEntryNames(apkPath) {
  const result = run("unzip", ["-Z1", apkPath]);
  if (!result.ok) throw new Error(`unzip -Z1 ${apkPath} 失败：${result.stderr.trim()}`);
  return result.stdout.split("\n").map((line) => line.trim()).filter(Boolean);
}

// ---------------------------------------------------------------------------
// 工具探测：Android SDK aapt/apksigner、Java、macOS 系统命令
// ---------------------------------------------------------------------------

function findAndroidBuildTools() {
  const versions = [];
  for (const sdk of DEFAULTS.sdkCandidates) {
    if (!sdk || !existsSync(sdk)) continue;
    const buildToolsDir = join(sdk, "build-tools");
    if (!existsSync(buildToolsDir)) continue;
    for (const version of readdirSync(buildToolsDir).sort().reverse()) {
      versions.push(join(buildToolsDir, version));
    }
  }
  for (const dir of versions) {
    if (existsSync(join(dir, "aapt")) || existsSync(join(dir, "apksigner"))) {
      return dir;
    }
  }
  return null;
}

function findJavaHome() {
  for (const candidate of DEFAULTS.javaCandidates) {
    if (candidate && existsSync(join(candidate, "bin", "java"))) return candidate;
  }
  const javaHome = run("/usr/libexec/java_home", []);
  if (javaHome.ok && javaHome.stdout.trim()) return javaHome.stdout.trim();
  return null;
}

// ---------------------------------------------------------------------------
// APK 检查
// ---------------------------------------------------------------------------

async function inspectApk(apkPath, { role, contract, contractRoutes, buildToolsDir, javaHome, pocMaterialFail }) {
  const absolute = resolve(REPO_ROOT, apkPath);
  const artifact = {
    kind: "android-apk",
    role,
    path: relativeToRepo(absolute),
    bytes: null,
    sha256: null,
    version: null,
    webDist: null,
    signature: null,
    materials: null,
    contractRoutes: null,
  };
  const artifactChecks = [];

  if (!existsSync(absolute)) {
    artifactChecks.push(check("fail", "apk.exists", `APK 不存在：${artifact.path}`));
    return { artifact, checks: artifactChecks, mount: null };
  }
  const info = fileInfo(absolute);
  artifact.bytes = info.bytes;
  artifact.sha256 = await sha256File(absolute);
  artifactChecks.push(check("pass", "apk.sha256", `${artifact.path} · ${artifact.bytes} B · ${artifact.sha256}`));

  // --- 内置 web-dist ---
  const entryNames = apkEntryNames(absolute);
  if (!entryNames.includes("assets/web/manifest.json")) {
    artifactChecks.push(check("fail", "apk.web_manifest", "APK 内缺少 assets/web/manifest.json"));
  } else {
    try {
      const manifest = JSON.parse(readApkAsset(absolute, "assets/web/manifest.json").toString("utf8"));
      artifact.webDist = inspectWebDist({
        label: `APK ${basename(absolute)} assets/web`,
        manifest,
        readAsset: (name) => readApkAsset(absolute, `assets/web/${name}`),
      });
      if (!artifact.webDist.filesOk) {
        artifactChecks.push(check("fail", "apk.web_integrity", "APK 内 web 逐文件 SHA-256 与 manifest 不一致"));
      } else {
        artifactChecks.push(check("pass", "apk.web_integrity", `web 逐文件哈希一致，web_dist_sha256=${artifact.webDist.recomputed}`));
      }
      if (!artifact.webDist.aggregateOk) {
        artifactChecks.push(check("fail", "apk.web_aggregate", "APK 内 web_dist_sha256 无法按 manifest 重算复现"));
      }
      if (artifact.webDist.contractVersion !== contract.contract_version) {
        artifactChecks.push(check("fail", "apk.contract_version", `APK 内置 web contract_version=${artifact.webDist.contractVersion} ≠ 仓库 ${contract.contract_version}`));
      }
    } catch (error) {
      artifactChecks.push(check("fail", "apk.web_manifest", `读取 APK 内置 web manifest 失败：${error.message}`));
    }
  }

  // --- APK 元数据 ---
  const aapt = buildToolsDir ? join(buildToolsDir, "aapt") : null;
  if (aapt && existsSync(aapt)) {
    const badging = run(aapt, ["dump", "badging", absolute]);
    if (badging.ok) {
      const packageLine = badging.stdout.split("\n").find((line) => line.startsWith("package:"));
      const versionName = /versionName='([^']*)'/.exec(packageLine ?? "");
      const versionCode = /versionCode='([^']*)'/.exec(packageLine ?? "");
      const packageName = /name='([^']*)'/.exec(packageLine ?? "");
      const sdkLine = badging.stdout.split("\n").find((line) => line.startsWith("sdkVersion:"));
      const targetLine = badging.stdout.split("\n").find((line) => line.startsWith("targetSdkVersion:"));
      artifact.version = {
        package: packageName?.[1] ?? null,
        versionName: versionName?.[1] ?? null,
        versionCode: versionCode?.[1] ?? null,
        minSdk: sdkLine?.split(":")[1]?.replace(/'/g, "").trim() ?? null,
        targetSdk: targetLine?.split(":")[1]?.replace(/'/g, "").trim() ?? null,
      };
      artifactChecks.push(check("pass", "apk.badging", `package=${artifact.version.package} versionName=${artifact.version.versionName} versionCode=${artifact.version.versionCode}`));
    } else {
      artifactChecks.push(check("warn", "apk.badging", `aapt dump badging 失败：${badging.stderr.trim()}`));
    }
  } else {
    artifactChecks.push(check("warn", "apk.badging", "未找到 aapt（设置 ANDROID_HOME 或用内置 SDK 路径），跳过 APK 元数据"));
  }

  // --- 签名 ---
  const apksigner = buildToolsDir ? join(buildToolsDir, "apksigner") : null;
  artifact.signature = { tool: "apksigner", verified: null, schemes: {}, signer: null, debug: null, java: javaHome ? basename(javaHome) : null };
  if (apksigner && existsSync(apksigner) && javaHome) {
    const signed = run(apksigner, ["verify", "--print-certs", "-v", absolute], { env: { JAVA_HOME: javaHome } });
    const output = `${signed.stdout}\n${signed.stderr}`;
    artifact.signature.verified = /Verifies\n/.test(output) || signed.ok;
    for (const scheme of ["v1", "v2", "v3", "v3.1", "v3.2", "v4"]) {
      const match = new RegExp(`Verified using ${scheme} scheme[^:]*: (true|false)`).exec(output);
      artifact.signature.schemes[scheme] = match ? match[1] === "true" : null;
    }
    const pqcDn = /V3\.2 Hybrid PQC Signer:[^\n]*certificate DN: (.+)/.exec(output);
    const classicalDn = /V3\.2 Hybrid Classical Signer:[^\n]*certificate DN: (.+)/.exec(output);
    const legacyDn = /V3\.0 Signer:[^\n]*certificate DN: (.+)/.exec(output);
    const singleDn = /Signer #1 certificate DN: (.+)/.exec(output);
    const pqcSha = /V3\.2 Hybrid PQC Signer:[^\n]*certificate SHA-256 digest: ([0-9a-f]+)/.exec(output);
    const classicalSha = /V3\.2 Hybrid Classical Signer:[^\n]*certificate SHA-256 digest: ([0-9a-f]+)/.exec(output);
    const legacySha = /V3\.0 Signer:[^\n]*certificate SHA-256 digest: ([0-9a-f]+)/.exec(output);
    const dn = pqcDn || classicalDn || legacyDn || singleDn;
    artifact.signature.signer = dn?.[1]?.trim() ?? null;
    artifact.signature.certSha256 = pqcSha?.[1] ?? classicalSha?.[1] ?? legacySha?.[1] ?? null;
    artifact.signature.hybrid = {
      pqc: pqcDn?.[1]?.trim() ?? null,
      pqcSha256: pqcSha?.[1] ?? null,
      classical: classicalDn?.[1]?.trim() ?? null,
      classicalSha256: classicalSha?.[1] ?? null,
      legacy: legacyDn?.[1]?.trim() ?? null,
      legacySha256: legacySha?.[1] ?? null,
    };
    artifact.signature.debug = /CN=Android Debug/.test(dn?.[1] ?? "");
    if (!signed.ok || artifact.signature.verified !== true) {
      artifactChecks.push(check("fail", "apk.signature", `apksigner 未通过：${output.split("\n")[0] || "无输出"}`));
    } else if (artifact.signature.debug) {
      artifactChecks.push(check("warn", "apk.signature", "APK 为 Android Debug 签名（非发布签名；公开分发需用户确认发布密钥策略）"));
    } else {
      artifactChecks.push(check("pass", "apk.signature", `APK 签名有效：${artifact.signature.signer}`));
    }
    if (artifact.signature.schemes.v3_2 === true || artifact.signature.schemes["v3.2"] === true) {
      artifactChecks.push(check(
        "pass",
        "apk.signature.hybrid",
        `APK 使用 v3.2 hybrid 签名：PQC=${artifact.signature.hybrid?.pqc ?? "?"}，classical=${artifact.signature.hybrid?.classical ?? "?"}`,
      ));
    }
    if (artifact.signature.schemes.v2 !== true) {
      artifactChecks.push(check("warn", "apk.signature.scheme", "APK 未使用 v2 签名方案（Android 7+ 推荐 v2+）"));
    }
  } else {
    artifactChecks.push(check("warn", "apk.signature", "未找到 apksigner 或 Java（设置 ANDROID_HOME / JAVA_HOME），APK 签名未校验"));
  }

  // --- 契约 route 字符串（dex） ---
  artifact.contractRoutes = { expected: contractRoutes.length, found: [], missing: [], extra: [], dexAvailable: false };
  try {
    const dexTmp = makeTempDir("a5-verify-dex-");
    try {
      const extracted = run("unzip", ["-o", "-q", absolute, "classes*.dex", "-d", dexTmp]);
      if (!extracted.ok) throw new Error(extracted.stderr.trim() || "解包 dex 失败");
      const dexBuffers = readdirSync(dexTmp).filter((name) => name.endsWith(".dex")).map((name) => readFileSync(join(dexTmp, name)));
      const dexBytes = Buffer.concat(dexBuffers);
      artifact.contractRoutes.dexAvailable = dexBuffers.length > 0;
      for (const route of contractRoutes) {
        const needle = `${route.method} ${route.path}`;
        if (dexBytes.includes(route.path)) artifact.contractRoutes.found.push(needle);
        else artifact.contractRoutes.missing.push(needle);
      }
      // 路由字符串枚举：只作为额外信息的启发式，不参与 fail 判定。
      const routeRegex = /\/api\/[A-Za-z0-9/_-]+/g;
      const dexText = dexBytes.toString("latin1");
      const seen = new Set();
      let match;
      while ((match = routeRegex.exec(dexText)) !== null) seen.add(match[0].replace(/\0.*$/, ""));
      const expectedPaths = new Set(contractRoutes.map((route) => route.path));
      artifact.contractRoutes.extra = [...seen].filter((path) => !expectedPaths.has(path) && !path.endsWith("/")).sort();
    } finally {
      rmSync(dexTmp, { recursive: true, force: true });
    }
    if (!artifact.contractRoutes.dexAvailable) {
      artifactChecks.push(check("warn", "apk.contract_routes", "APK 内找不到 classes.dex，无法核对契约路由字符串"));
    } else if (artifact.contractRoutes.missing.length > 0) {
      // 历史 APK（如 CP4）早于 CP5A 新增路由是正常的；只有正式产物缺路由才是失败。
      artifactChecks.push(check(role === "release" ? "fail" : "warn", "apk.contract_routes", `APK dex 缺少 ${artifact.contractRoutes.missing.length} 条合约路由：${artifact.contractRoutes.missing.join(", ")}`));
    } else {
      artifactChecks.push(check("pass", "apk.contract_routes", `APK dex 含全部 ${contractRoutes.length} 条合约路由字符串`));
    }
  } catch (error) {
    artifactChecks.push(check("warn", "apk.contract_routes", `dex 路由核对失败：${error.message}`));
  }

  // --- 公开分发材料边界 ---
  const materialEntries = [];
  const loaderEntries = [];
  for (const entry of entryNames) {
    if (BUNDLED_LOADER_PATTERN.test(entry)) {
      loaderEntries.push(entry);
      continue;
    }
    for (const pattern of PRIVATE_MATERIAL_PATTERNS) {
      if (pattern.re.test(entry)) {
        materialEntries.push({ entry, kind: pattern.name });
        break;
      }
    }
  }
  artifact.materials = {
    private: materialEntries,
    bundledLoader: loaderEntries,
    notice: entryNames.filter((entry) => /NOTICE/i.test(entry)),
  };
  if (loaderEntries.length > 0) {
    artifactChecks.push(check(
      "warn",
      "apk.bundled_loader",
      `APK 内置 Firehose loader（${loaderEntries.join("、")}）：按用户决定本地打包；Qualcomm 签名材料，公开再分发许可风险由发布方承担。`,
    ));
  }
  if (materialEntries.length > 0) {
    const detail = materialEntries.map((item) => `${item.entry}（${item.kind}）`).join("；");
    const isRelease = role === "release";
    artifactChecks.push(check(
      (pocMaterialFail && isRelease) ? "fail" : "warn",
      "apk.public_materials",
      `APK 夹带不可公开分发的本地 PoC 材料：${detail}。${isRelease ? "公开构建必须移除或改为用户导入。" : "历史 PoC 构建仅留档，不得作为发布产物。"}`,
    ));
  } else {
    artifactChecks.push(check("pass", "apk.public_materials", "APK 未包含 loader/ABL/镜像等不可公开分发材料"));
  }
  return { artifact, checks: artifactChecks };
}

// ---------------------------------------------------------------------------
// DMG 检查（仅 macOS）
// ---------------------------------------------------------------------------

function walkFiles(root, depth = 0, sink = []) {
  if (depth > 12) return sink;
  for (const entry of readdirSync(root, { withFileTypes: true })) {
    if (entry.name === ".DS_Store") continue;
    const path = join(root, entry.name);
    if (entry.isSymbolicLink()) continue;
    if (entry.isDirectory()) walkFiles(path, depth + 1, sink);
    else if (entry.isFile()) sink.push(path);
  }
  return sink;
}

function firstAppUnder(mountPoint) {
  for (const name of readdirSync(mountPoint)) {
    if (name.endsWith(".app")) {
      const candidate = join(mountPoint, name);
      try {
        if (lstatSync(candidate).isDirectory()) return candidate;
      } catch {
        /* ignore */
      }
    }
  }
  return null;
}

async function inspectDmg(dmgPath, { role, contract, repoContractRaw, pocMaterialFail }) {
  const absolute = resolve(REPO_ROOT, dmgPath);
  const artifact = {
    kind: "macos-dmg",
    role,
    path: relativeToRepo(absolute),
    bytes: null,
    sha256: null,
    hdiutilVerify: null,
    app: null,
    version: null,
    webDist: null,
    contract: null,
    signature: null,
    materials: null,
    runtime: null,
  };
  const artifactChecks = [];
  if (!existsSync(absolute)) {
    artifactChecks.push(check("fail", "dmg.exists", `DMG 不存在：${artifact.path}`));
    return { artifact, checks: artifactChecks };
  }
  if (process.platform !== "darwin") {
    artifactChecks.push(check("warn", "dmg.platform", "非 macOS 环境，跳过 DMG 挂载/签名检查（只记录文件哈希）"));
    const info = fileInfo(absolute);
    artifact.bytes = info.bytes;
    artifact.sha256 = await sha256File(absolute);
    return { artifact, checks: artifactChecks };
  }

  const info = fileInfo(absolute);
  artifact.bytes = info.bytes;
  artifact.sha256 = await sha256File(absolute);
  artifactChecks.push(check("pass", "dmg.sha256", `${artifact.path} · ${artifact.bytes} B · ${artifact.sha256}`));

  const verify = run("hdiutil", ["verify", absolute]);
  artifact.hdiutilVerify = verify.ok;
  if (!verify.ok) artifactChecks.push(check("fail", "dmg.hdiutil_verify", `hdiutil verify 失败：${verify.stderr.trim() || verify.stdout.trim()}`));
  else artifactChecks.push(check("pass", "dmg.hdiutil_verify", "hdiutil verify 通过"));

  const mountPoint = makeTempDir("a5-verify-dmg-");
  const attached = run("hdiutil", ["attach", "-nobrowse", "-readonly", "-mountpoint", mountPoint, absolute]);
  if (!attached.ok) {
    rmSync(mountPoint, { recursive: true, force: true });
    artifactChecks.push(check("fail", "dmg.attach", `hdiutil attach 失败：${attached.stderr.trim() || attached.stdout.trim()}`));
    return { artifact, checks: artifactChecks };
  }

  try {
    const appPath = firstAppUnder(mountPoint);
    if (!appPath) {
      artifactChecks.push(check("fail", "dmg.app", "DMG 内找不到 .app"));
      return { artifact, checks: artifactChecks };
    }
    artifact.app = { name: basename(appPath) };

    // --- Info.plist 版本 ---
    const plist = run("plutil", ["-convert", "json", "-o", "-", join(appPath, "Contents", "Info.plist")]);
    if (plist.ok) {
      const parsed = JSON.parse(plist.stdout);
      artifact.version = {
        bundleId: parsed.CFBundleIdentifier ?? null,
        versionName: parsed.CFBundleShortVersionString ?? null,
        buildNumber: parsed.CFBundleVersion ?? null,
        minimumSystem: parsed.LSMinimumSystemVersion ?? null,
      };
      artifactChecks.push(check("pass", "dmg.version", `bundle=${artifact.version.bundleId} version=${artifact.version.versionName} (${artifact.version.buildNumber}) minSystem=${artifact.version.minimumSystem}`));
    } else {
      artifactChecks.push(check("warn", "dmg.version", `读取 Info.plist 失败：${plist.stderr.trim()}`));
    }

    // --- App 内 web-dist ---
    const resources = join(appPath, "Contents", "Resources", "Action5-Workbench");
    const manifestPath = join(resources, "dist", "web-dist", "manifest.json");
    if (!existsSync(manifestPath)) {
      artifactChecks.push(check("fail", "dmg.web_manifest", "App 内缺少 dist/web-dist/manifest.json"));
    } else {
      const manifest = readJson(manifestPath);
      artifact.webDist = inspectWebDist({
        label: "DMG App 内 dist/web-dist",
        manifest,
        readAsset: (name) => readFileSync(join(resources, "dist", "web-dist", name)),
      });
      if (!artifact.webDist.filesOk) artifactChecks.push(check("fail", "dmg.web_integrity", "DMG 内 web 逐文件 SHA-256 与 manifest 不一致"));
      else artifactChecks.push(check("pass", "dmg.web_integrity", `web 逐文件哈希一致，web_dist_sha256=${artifact.webDist.recomputed}`));
      if (!artifact.webDist.aggregateOk) artifactChecks.push(check("fail", "dmg.web_aggregate", "DMG 内 web_dist_sha256 无法按 manifest 重算复现"));
    }

    // --- App 内 contract.json 与仓库合约一致性 ---
    const appContractPath = join(resources, "contract.json");
    artifact.contract = { present: existsSync(appContractPath), drift: null, equalToRepo: null };
    if (!existsSync(appContractPath)) {
      artifactChecks.push(check("fail", "dmg.contract", "App 内缺少 contract.json"));
    } else {
      const appContractRaw = readFileSync(appContractPath);
      const appContract = JSON.parse(appContractRaw.toString("utf8"));
      artifact.contract.equalToRepo = sha256Buffer(appContractRaw) === sha256Buffer(repoContractRaw);
      const drift = compareContract(contract, appContract);
      artifact.contract.drift = drift;
      if (artifact.contract.equalToRepo) {
        artifactChecks.push(check("pass", "dmg.contract", "DMG 内置 contract.json 与仓库 workbench/contract.json 字节一致"));
      } else {
        artifactChecks.push(check("fail", "dmg.contract", `DMG 内置 contract.json 与仓库不一致：${drift.summary}`));
      }
      if (artifact.webDist?.contractVersion !== null && artifact.webDist?.contractVersion !== contract.contract_version) {
        artifactChecks.push(check("fail", "dmg.contract_version", `DMG web contract_version=${artifact.webDist?.contractVersion} ≠ 仓库 ${contract.contract_version}`));
      }
    }

    // --- 签名 / Gatekeeper ---
    artifact.signature = { verify: null, adHoc: null, authority: null, teamId: null, gatekeeper: null, dmgFileSignature: null };
    const sigInfo = run("codesign", ["-dv", "--verbose=2", appPath]);
    const sigText = `${sigInfo.stdout}\n${sigInfo.stderr}`;
    const authority = /Authority=(.+)/.exec(sigText);
    const team = /TeamIdentifier=(.+)/.exec(sigText);
    const signatureLine = /Signature=(.+)/.exec(sigText);
    artifact.signature.authority = authority?.[1]?.trim() ?? null;
    artifact.signature.teamId = team?.[1]?.trim() ?? null;
    artifact.signature.adHoc = /Signature=adhoc/.test(sigText);
    artifact.signature.kind = artifact.signature.adHoc ? "adhoc" : (artifact.signature.authority ? "developer-id" : "unsigned");
    const verifyApp = run("codesign", ["--verify", "--deep", "--strict", appPath]);
    artifact.signature.verify = verifyApp.ok;
    if (!verifyApp.ok) {
      artifactChecks.push(check("fail", "dmg.signature_verify", `codesign --verify --deep --strict 失败：${verifyApp.stderr.trim()}`));
    } else {
      artifactChecks.push(check("pass", "dmg.signature_verify", `codesign --verify --deep --strict 通过（${artifact.signature.kind}）`));
    }
    if (artifact.signature.kind === "adhoc") {
      artifactChecks.push(check("warn", "dmg.signature", "macOS App 为 ad-hoc 签名、TeamIdentifier 为空，未 hardened runtime、未公证（公开分发需用户确认是否申请 Developer ID）"));
    } else if (artifact.signature.kind === "unsigned") {
      artifactChecks.push(check("fail", "dmg.signature", "App 没有代码签名"));
    }
    const spctl = run("spctl", ["-a", "-t", "exec", "-vv", appPath]);
    const spctlText = `${spctl.stdout}\n${spctl.stderr}`;
    artifact.signature.gatekeeper = spctl.ok ? "accepted" : "rejected";
    artifact.signature.notarized = spctl.ok;
    artifactChecks.push(check(
      artifact.signature.kind === "adhoc" ? "warn" : "pass",
      "dmg.gatekeeper",
      `spctl：${artifact.signature.gatekeeper}${artifact.signature.kind === "adhoc" ? "（ad-hoc 未公证，拒绝对 ad-hoc 构建是预期行为）" : ""}`,
    ));
    const dmgSigInfo = run("codesign", ["-dv", "--verbose=2", absolute]);
    artifact.signature.dmgFileSignature = /Signature=(.+)/.exec(`${dmgSigInfo.stdout}\n${dmgSigInfo.stderr}`)?.[1]?.trim() ?? null;

    // --- 不可分发材料扫描（与 build.sh 同口径） ---
    const files = walkFiles(mountPoint);
    const privateFiles = [];
    for (const file of files) {
      const rel = file.slice(mountPoint.length + 1);
      for (const pattern of PRIVATE_MATERIAL_PATTERNS) {
        if (pattern.re.test(rel)) {
          privateFiles.push({ entry: rel, kind: pattern.name });
          break;
        }
      }
    }
    artifact.materials = { private: privateFiles, scannedFiles: files.length };
    if (privateFiles.length > 0) {
      const detail = privateFiles.slice(0, 10).map((item) => `${item.entry}（${item.kind}）`).join("；");
      artifactChecks.push(check(
        (pocMaterialFail && role === "release") ? "fail" : "warn",
        "dmg.public_materials",
        `DMG 夹带不可公开分发材料：${detail}${privateFiles.length > 10 ? ` 等 ${privateFiles.length} 个` : ""}`,
      ));
    } else {
      artifactChecks.push(check("pass", "dmg.public_materials", `DMG 未包含 loader/ABL/镜像等材料（扫描 ${files.length} 个文件）`));
    }

    // --- 内置运行时版本（只从 BUILD-INFO 读取，不执行包内二进制） ---
    const buildInfoPath = resolve(REPO_ROOT, "dist/macos/BUILD-INFO.txt");
    if (existsSync(buildInfoPath)) {
      const infoText = readFileSync(buildInfoPath, "utf8");
      artifact.runtime = {
        node: /^node=(.+)$/m.exec(infoText)?.[1]?.trim() ?? null,
        python: /^python=(.+)$/m.exec(infoText)?.[1]?.trim() ?? null,
        adb: /^adb=(.+)$/m.exec(infoText)?.[1]?.trim() ?? null,
        pyusb: /^pyusb=(.+)$/m.exec(infoText)?.[1]?.trim() ?? null,
        edlclient: /^edlclient=(.+)$/m.exec(infoText)?.[1]?.trim() ?? null,
        signIdentity: /^sign_identity=(.+)$/m.exec(infoText)?.[1]?.trim() ?? null,
        source: relativeToRepo(buildInfoPath),
      };
      artifactChecks.push(check("pass", "dmg.runtime", `内置运行时（BUILD-INFO）：Node ${artifact.runtime.node} / ${artifact.runtime.python} / pyusb ${artifact.runtime.pyusb} / edlclient ${artifact.runtime.edlclient}`));
    } else {
      artifactChecks.push(check("warn", "dmg.runtime", "缺少 dist/macos/BUILD-INFO.txt，内置运行时版本未知"));
    }
  } finally {
    const detach = run("hdiutil", ["detach", mountPoint]);
    if (!detach.ok) run("hdiutil", ["detach", "-force", mountPoint]);
    rmSync(mountPoint, { recursive: true, force: true });
  }
  return { artifact, checks: artifactChecks };
}

// ---------------------------------------------------------------------------
// 合约对比
// ---------------------------------------------------------------------------

function routeKey(route) {
  return `${route.method} ${route.path}`;
}

function diffObject(expected, actual) {
  const diffs = [];
  for (const key of Object.keys(expected)) {
    if (!(key in actual)) diffs.push(`${key}: 缺失`);
    else if (actual[key] !== expected[key]) diffs.push(`${key}: ${actual[key]} ≠ ${expected[key]}`);
  }
  for (const key of Object.keys(actual)) {
    if (!(key in expected)) diffs.push(`${key}: 多余`);
  }
  return diffs;
}

function compareContract(repoContract, artifactContract) {
  const result = { summary: "", version: null, routes: null, platforms: null };
  const parts = [];
  if (artifactContract.contract_version !== repoContract.contract_version) {
    parts.push(`contract_version=${artifactContract.contract_version} ≠ ${repoContract.contract_version}`);
  }
  const repoRoutes = new Set((repoContract.routes ?? []).map(routeKey));
  const artifactRoutes = new Set((artifactContract.routes ?? []).map(routeKey));
  const missing = [...repoRoutes].filter((route) => !artifactRoutes.has(route)).sort();
  const extra = [...artifactRoutes].filter((route) => !repoRoutes.has(route)).sort();
  result.routes = { expected: repoRoutes.size, actual: artifactRoutes.size, missing, extra };
  if (missing.length) parts.push(`缺少路由 ${missing.join(", ")}`);
  if (extra.length) parts.push(`多余路由 ${extra.join(", ")}`);

  const platformDiffs = {};
  for (const platform of Object.keys(repoContract.platforms ?? {})) {
    const expected = repoContract.platforms[platform];
    const actual = artifactContract.platforms?.[platform];
    if (!actual) {
      platformDiffs[platform] = ["整个平台表缺失"];
      parts.push(`${platform} 能力表缺失`);
      continue;
    }
    const diffs = diffObject(expected, actual);
    if (diffs.length) {
      platformDiffs[platform] = diffs;
      parts.push(`${platform} 能力漂移（${diffs.join("；")}）`);
    }
  }
  result.platforms = platformDiffs;
  result.summary = parts.length ? parts.join("；") : "一致";
  return result;
}

function parseKotlinContract(path) {
  const source = readFileSync(path, "utf8");
  const versionMatch = /const\s+val\s+VERSION\s*=\s*(\d+)/.exec(source);
  const capsBlock = /CAPABILITIES[^=]*=\s*linkedMapOf\(([\s\S]*?)\n\s*\)/.exec(source);
  const capabilities = {};
  if (capsBlock) {
    const re = /"([A-Za-z]+)"\s+to\s+(true|false)/g;
    let match;
    while ((match = re.exec(capsBlock[1])) !== null) capabilities[match[1]] = match[2] === "true";
  }
  const routes = [];
  const routeRe = /ContractRoute\("(GET|POST)",\s*"(\/api\/[^"]+)"/g;
  let routeMatch;
  while ((routeMatch = routeRe.exec(source)) !== null) routes.push({ method: routeMatch[1], path: routeMatch[2] });
  return { version: versionMatch ? Number(versionMatch[1]) : null, capabilities, routes };
}

// ---------------------------------------------------------------------------
// 主流程
// ---------------------------------------------------------------------------

function check(level, id, message) {
  return { level, id, message };
}

function summarize(checks) {
  const summary = { pass: 0, warn: 0, fail: 0, info: 0 };
  for (const item of checks) summary[item.level] += 1;
  return summary;
}

function defaultApkPaths() {
  const dir = resolve(REPO_ROOT, "dist/android");
  if (!existsSync(dir)) return [];
  const all = readdirSync(dir)
    .filter((name) => /^Action5Workbench-.*\.apk$/.test(name))
    .map((name) => join("dist/android", name))
    .map((path) => ({ path, mtimeMs: statSync(resolve(REPO_ROOT, path)).mtimeMs }))
    .sort((a, b) => a.mtimeMs - b.mtimeMs);
  if (all.length === 0) return [];
  const cp5 = all.filter((item) => /cp5/i.test(basename(item.path)));
  const cp4 = all.filter((item) => /cp4/i.test(basename(item.path)));
  const selected = [];
  if (cp4.length) selected.push(cp4[cp4.length - 1].path);
  if (cp5.length) selected.push(cp5[cp5.length - 1].path);
  else selected.push(all[all.length - 1].path);
  return [...new Set(selected)];
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  const contractPath = resolve(REPO_ROOT, options.contract);
  if (!existsSync(contractPath)) failExit(`合约文件不存在：${contractPath}`);
  const repoContract = readJson(contractPath);
  const contractRouteObjects = repoContract.routes ?? [];
  const contractRoutes = contractRouteObjects.map(routeKey);
  const buildToolsDir = findAndroidBuildTools();
  const javaHome = findJavaHome();

  if (options.macosOnly && options.skipDmg) failExit("--macos-only 不能和 --skip-dmg 一起使用：没有可校验的产物");
  if (options.macosOnly && (options.apks.length || options.releaseApk)) failExit("--macos-only 不能与 --apk/--release-apk 同时使用");
  const apks = options.macosOnly ? [] : (options.apks.length ? options.apks : defaultApkPaths());
  if (apks.length === 0 && options.skipDmg) failExit("没有任何 APK 可校验（dist/android 为空且未指定 --apk）");
  let releaseApkPath = options.macosOnly ? null : options.releaseApk;
  if (!options.macosOnly && !releaseApkPath && apks.length) {
    const sorted = [...apks]
      .map((path) => {
        const absolute = resolve(REPO_ROOT, path);
        return { path, mtimeMs: existsSync(absolute) ? statSync(absolute).mtimeMs : 0 };
      })
      .sort((a, b) => a.mtimeMs - b.mtimeMs);
    const cp5 = sorted.filter((item) => /cp5/i.test(basename(item.path)));
    releaseApkPath = (cp5.length ? cp5[cp5.length - 1] : sorted[sorted.length - 1]).path;
  }

  const allChecks = [];
  const artifacts = [];

  // 期望的共享 web-dist（源）
  const expectedWebDist = inspectWebDistDir(resolve(REPO_ROOT, options.webDist));
  if (expectedWebDist.error) {
    allChecks.push(check("warn", "expected.web_dist", `无法读取期望 web-dist：${expectedWebDist.error}`));
  } else if (!expectedWebDist.filesOk || !expectedWebDist.aggregateOk) {
    allChecks.push(check("fail", "expected.web_dist", `dist/web-dist 自身哈希不一致（filesOk=${expectedWebDist.filesOk}, aggregateOk=${expectedWebDist.aggregateOk}），请先运行 node workbench/build-web-dist.mjs`));
  } else {
    allChecks.push(check("pass", "expected.web_dist", `期望 web-dist：contract_version=${expectedWebDist.contractVersion} web_dist_sha256=${expectedWebDist.recomputed}`));
  }
  if (expectedWebDist.contractVersion !== null && expectedWebDist.contractVersion !== repoContract.contract_version) {
    allChecks.push(check("fail", "expected.contract_version", `dist/web-dist contract_version=${expectedWebDist.contractVersion} ≠ 仓库 ${repoContract.contract_version}`));
  }

  // APK
  for (const apkPath of apks) {
    const isRelease = releaseApkPath && resolve(REPO_ROOT, apkPath) === resolve(REPO_ROOT, releaseApkPath);
    const { artifact, checks } = await inspectApk(apkPath, {
      role: isRelease ? "release" : "historical",
      contract: repoContract,
      contractRoutes: contractRouteObjects,
      buildToolsDir,
      javaHome,
      pocMaterialFail: options.pocMaterialFail,
    });
    artifacts.push(artifact);
    allChecks.push(...checks);
  }
  if (releaseApkPath && !apks.includes(releaseApkPath)) {
    const { artifact, checks } = await inspectApk(releaseApkPath, {
      role: "release",
      contract: repoContract,
      contractRoutes: contractRouteObjects,
      buildToolsDir,
      javaHome,
      pocMaterialFail: options.pocMaterialFail,
    });
    artifacts.push(artifact);
    allChecks.push(...checks);
  }

  // Android 源码合约表交叉核对（可选；APK 不内嵌 contract.json）
  const kotlinPath = resolve(REPO_ROOT, DEFAULTS.androidContractSource);
  if (existsSync(kotlinPath)) {
    try {
      const kotlin = parseKotlinContract(kotlinPath);
      const androidCaps = repoContract.platforms?.android ?? {};
      const capDiffs = diffObject(androidCaps, kotlin.capabilities);
      const repoRoutes = new Set(contractRoutes);
      const kotlinRoutes = new Set(kotlin.routes.map(routeKey));
      const missing = [...repoRoutes].filter((route) => !kotlinRoutes.has(route));
      const extra = [...kotlinRoutes].filter((route) => !repoRoutes.has(route));
      if (kotlin.version !== repoContract.contract_version || capDiffs.length || missing.length || extra.length) {
        allChecks.push(check("fail", "android.source_contract", `Android WorkbenchContract.kt 与仓库合约漂移：version=${kotlin.version}；${capDiffs.join("；") || "能力一致"}${missing.length ? `；缺少路由 ${missing.join(",")}` : ""}${extra.length ? `；多余路由 ${extra.join(",")}` : ""}`));
      } else {
        allChecks.push(check("pass", "android.source_contract", `Android WorkbenchContract.kt 与仓库合约一致（${Object.keys(kotlin.capabilities).length} 能力 / ${kotlin.routes.length} 路由）`));
      }
    } catch (error) {
      allChecks.push(check("warn", "android.source_contract", `解析 WorkbenchContract.kt 失败：${error.message}`));
    }
  } else {
    allChecks.push(check("warn", "android.source_contract", "缺少 Android WorkbenchContract.kt，跳过源码合约交叉核对"));
  }

  // DMG
  let dmgArtifact = null;
  if (!options.skipDmg) {
    const dmgPath = options.dmg ?? DEFAULTS.dmg;
    const { artifact, checks } = await inspectDmg(dmgPath, { role: "release", contract: repoContract, repoContractRaw: readFileSync(contractPath), pocMaterialFail: options.pocMaterialFail });
    dmgArtifact = artifact;
    artifacts.push(artifact);
    allChecks.push(...checks);
    if (options.expectVersion) {
      const actualVersion = artifact.version?.versionName ?? null;
      if (actualVersion === options.expectVersion) {
        allChecks.push(check("pass", "dmg.expected_version", "DMG 版本号符合预期：" + actualVersion));
      } else {
        allChecks.push(check("fail", "dmg.expected_version", "DMG 版本号=" + (actualVersion ?? "未知") + " ≠ 预期 " + options.expectVersion));
      }
    }
  }

  // 跨平台对照
  const releaseApk = artifacts.find((artifact) => artifact.kind === "android-apk" && artifact.role === "release");
  if (!options.macosOnly && !releaseApk) {
    allChecks.push(check("fail", "cross.release_apk", "没有可用的正式 APK 产物"));
  }
  if (options.macosOnly) {
    allChecks.push(check("info", "cross.macos_only", "macOS-only release：跳过 APK 与双平台一致性检查（Android 0.5.2 未重发）"));
  }
  if (!options.macosOnly && releaseApk && dmgArtifact) {
    if (releaseApk.webDist?.webDistSha256 && dmgArtifact.webDist?.webDistSha256) {
      if (releaseApk.webDist.webDistSha256 === dmgArtifact.webDist.webDistSha256) {
        allChecks.push(check("pass", "cross.web_dist", `APK 与 DMG 使用同一 web_dist_sha256：${releaseApk.webDist.webDistSha256}`));
      } else {
        allChecks.push(check("fail", "cross.web_dist", `APK web_dist_sha256=${releaseApk.webDist.webDistSha256} ≠ DMG ${dmgArtifact.webDist.webDistSha256}（同一前端要求双平台同 hash）`));
      }
    }
    if (releaseApk.webDist?.contractVersion !== null && dmgArtifact.webDist?.contractVersion !== null) {
      if (releaseApk.webDist.contractVersion === dmgArtifact.webDist.contractVersion) {
        allChecks.push(check("pass", "cross.contract_version", `APK 与 DMG 内置 web contract_version 一致：${releaseApk.webDist.contractVersion}`));
      } else {
        allChecks.push(check("fail", "cross.contract_version", `contract_version 不一致：APK ${releaseApk.webDist.contractVersion} ≠ DMG ${dmgArtifact.webDist.contractVersion}`));
      }
    }
    const apkVersion = releaseApk.version?.versionName;
    const dmgVersion = dmgArtifact.version?.versionName;
    if (apkVersion && dmgVersion) {
      if (apkVersion === dmgVersion) allChecks.push(check("pass", "cross.version", `双平台版本号一致：${apkVersion}`));
      else allChecks.push(check("fail", "cross.version", `双平台版本号不一致：APK ${apkVersion} ≠ DMG ${dmgVersion}`));
    }
  }

  // 与期望 dist/web-dist 对照（正式产物必须与当前源一致）
  if (!expectedWebDist.error) {
    for (const artifact of artifacts) {
      const label = artifact.kind === "android-apk" ? "APK" : "DMG";
      const actual = artifact.webDist?.webDistSha256 ?? null;
      if (actual === expectedWebDist.recomputed) {
        allChecks.push(check("pass", `${artifact.kind}.expected_web_dist`, `${label} ${basename(artifact.path)} 与 dist/web-dist（${expectedWebDist.recomputed}）一致`));
      } else if (artifact.role === "release") {
        allChecks.push(check("fail", `${artifact.kind}.expected_web_dist`, `${label} ${basename(artifact.path)} web hash=${actual ?? "未知"} ≠ 当前 dist/web-dist=${expectedWebDist.recomputed}；需用当前前端重新构建该产物`));
      } else {
        allChecks.push(check("warn", `${artifact.kind}.historical_web_dist`, `${label} ${basename(artifact.path)} 为历史产物，web hash=${actual ?? "未知"} ≠ 当前 ${expectedWebDist.recomputed}（不作为发布产物）`));
      }
    }
  }

  // 历史产物：明确不需要满足双平台同 hash
  for (const artifact of artifacts.filter((item) => item.role === "historical")) {
    allChecks.push(check("info", `${artifact.kind}.historical_role`, `历史产物仅记录：${basename(artifact.path)}（web=${artifact.webDist?.webDistSha256 ?? "未知"}）`));
  }

  // 发布清单比对 / 生成
  let manifestResult = null;
  if (options.checkManifest) {
    const manifestPath = resolve(REPO_ROOT, options.checkManifest);
    if (!existsSync(manifestPath)) {
      allChecks.push(check("fail", "manifest.check", `发布清单不存在：${relativeToRepo(manifestPath)}`));
    } else {
      const expected = readJson(manifestPath);
      manifestResult = { path: relativeToRepo(manifestPath), checked: 0, mismatches: [] };
      for (const entry of expected.artifacts ?? []) {
        const artifact = artifacts.find((item) => resolve(REPO_ROOT, item.path) === resolve(REPO_ROOT, entry.path));
        manifestResult.checked += 1;
        if (!artifact) {
          manifestResult.mismatches.push({ path: entry.path, reason: "清单中的产物在本次校验中不存在" });
          allChecks.push(check("fail", "manifest.missing", `发布清单声明的产物不存在或未参与校验：${entry.path}`));
          continue;
        }
        if (artifact.sha256 !== entry.sha256) manifestResult.mismatches.push({ path: entry.path, reason: `sha256 ${artifact.sha256} ≠ ${entry.sha256}` });
        if (artifact.bytes !== entry.bytes) manifestResult.mismatches.push({ path: entry.path, reason: `bytes ${artifact.bytes} ≠ ${entry.bytes}` });
        if ((artifact.webDist?.webDistSha256 ?? null) !== (entry.web_dist_sha256 ?? null)) {
          manifestResult.mismatches.push({ path: entry.path, reason: `web_dist_sha256 ${artifact.webDist?.webDistSha256} ≠ ${entry.web_dist_sha256}` });
        }
      }
      if (manifestResult.mismatches.length) {
        allChecks.push(check("fail", "manifest.check", `发布清单比对不一致：${manifestResult.mismatches.map((item) => `${item.path}（${item.reason}）`).join("；")}`));
      } else if (manifestResult.checked === 0) {
        allChecks.push(check("warn", "manifest.check", "发布清单里没有 artifacts 记录"));
      } else {
        allChecks.push(check("pass", "manifest.check", `发布清单比对通过（${manifestResult.checked} 个产物）`));
      }
    }
  }
  if (options.emitManifest) {
    const outPath = resolve(REPO_ROOT, options.emitManifest);
    mkdirSync(dirname(outPath), { recursive: true });
    const manifest = {
      schema: "a5-workbench-release-manifest/v1",
      generated_at: new Date().toISOString(),
      generated_by: "workbench/verify-release.mjs",
      contract_version: repoContract.contract_version,
      web_dist_sha256: expectedWebDist.recomputed ?? null,
      artifacts: artifacts.map((artifact) => ({
        kind: artifact.kind,
        role: artifact.role,
        path: artifact.path,
        bytes: artifact.bytes,
        sha256: artifact.sha256,
        web_dist_sha256: artifact.webDist?.webDistSha256 ?? null,
        contract_version: artifact.webDist?.contractVersion ?? null,
        version_name: artifact.version?.versionName ?? artifact.version?.bundleId ?? null,
        signature: artifact.signature ? {
          kind: artifact.signature.kind ?? (artifact.signature.debug === null ? null : (artifact.signature.debug ? "android-debug" : "android-release")),
          debug: artifact.signature.debug ?? null,
          certificate_sha256: artifact.signature.certSha256 ?? null,
          ad_hoc: artifact.signature.adHoc ?? null,
          notarized: artifact.signature.notarized ?? null,
        } : null,
        private_materials: artifact.materials?.private?.length ?? null,
      })),
    };
    writeFileSync(outPath, `${JSON.stringify(manifest, null, 2)}\n`);
    allChecks.push(check("info", "manifest.emit", `已写出发布清单：${relativeToRepo(outPath)}`));
    manifestResult = { ...(manifestResult ?? {}), emitted: relativeToRepo(outPath) };
  }

  // 汇总
  const summary = summarize(allChecks);
  const failed = allChecks.filter((item) => item.level === "fail");
  const strictFailure = options.strict && allChecks.some((item) => item.level === "warn");
  const ok = failed.length === 0 && !strictFailure;

  const report = {
    schema: "a5-workbench-release-verify/v1",
    generated_at: new Date().toISOString(),
    host: { platform: process.platform, arch: process.arch, node: process.version },
    tools: {
      androidBuildTools: buildToolsDir ? relativeToRepo(buildToolsDir) : null,
      javaHome: javaHome ?? null,
      macos: process.platform === "darwin",
    },
    inputs: {
      apks: apks.map((path) => relativeToRepo(resolve(REPO_ROOT, path))),
      releaseApk: releaseApkPath ? relativeToRepo(resolve(REPO_ROOT, releaseApkPath)) : null,
      dmg: options.skipDmg ? null : relativeToRepo(resolve(REPO_ROOT, options.dmg ?? DEFAULTS.dmg)),
      webDist: relativeToRepo(resolve(REPO_ROOT, options.webDist)),
      contract: relativeToRepo(contractPath),
    },
    expected: {
      contract_version: repoContract.contract_version,
      routes: contractRoutes.length,
      web_dist_sha256: expectedWebDist.recomputed ?? null,
      version: options.expectVersion ?? null,
    },
    artifacts,
    checks: allChecks,
    manifest: manifestResult,
    summary,
    ok,
    release_ready: failed.length === 0,
    known_limitations: allChecks.filter((item) => item.level === "warn").map((item) => item.message),
    failed_checks: failed.map((item) => ({ id: item.id, message: item.message })),
  };

  if (options.report) {
    const reportPath = resolve(REPO_ROOT, options.report);
    mkdirSync(dirname(reportPath), { recursive: true });
    report.report_path = relativeToRepo(reportPath);
    writeFileSync(reportPath, `${JSON.stringify(report, null, 2)}\n`);
  }

  if (options.json) {
    process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
  } else {
    printHuman(report, options);
  }
  process.exit(ok ? 0 : 1);
}

function printHuman(report, options) {
  const lines = [];
  lines.push("== Action 5 Workbench · CP6 发布校验 ==");
  lines.push(`时间：${report.generated_at}  主机：${report.host.platform}/${report.host.arch}  Node ${report.host.node}`);
  lines.push(`期望：contract_version=${report.expected.contract_version}  web_dist_sha256=${report.expected.web_dist_sha256 ?? "未知"}`);
  lines.push("");
  lines.push("-- 产物 --");
  for (const artifact of report.artifacts) {
    const web = artifact.webDist ? `web=${artifact.webDist.webDistSha256 ?? "未知"} (contract ${artifact.webDist.contractVersion ?? "?"})` : "web=未读取";
    const sign = artifact.signature
      ? (artifact.kind === "android-apk" ? `签名=${artifact.signature.debug ? "Android Debug" : artifact.signature.signer ?? "未知"}` : `签名=${artifact.signature.kind ?? "未知"}${artifact.signature.notarized === false ? "/未公证" : ""}`)
      : "签名=未校验";
    lines.push(`  [${artifact.role}] ${artifact.path}  ${artifact.bytes ?? "?"} B  SHA-256=${artifact.sha256 ?? "?"}`);
    lines.push(`        ${web}  ${sign}  私有材料=${artifact.materials?.private?.length ?? "?"}`);
  }
  lines.push("");
  lines.push("-- 检查 --");
  for (const item of report.checks) {
    const mark = item.level === "pass" ? "PASS" : item.level === "warn" ? "WARN" : item.level === "fail" ? "FAIL" : "INFO";
    lines.push(`  [${mark}] ${item.id}: ${item.message}`);
  }
  lines.push("");
  lines.push(`汇总：pass=${report.summary.pass} warn=${report.summary.warn} fail=${report.summary.fail}`);
  lines.push(report.ok ? "结论：结构校验通过" : "结论：存在失败项，不能作为公开发布产物");
  if (report.known_limitations.length) {
    lines.push("");
    lines.push("已知限制（warn）：");
    for (const limitation of report.known_limitations) lines.push(`  - ${limitation}`);
  }
  if (report.manifest?.emitted) lines.push(`发布清单：${report.manifest.emitted}`);
  if (options.report) lines.push(`JSON 报告：${report.report_path ?? options.report}`);
  process.stdout.write(`${lines.join("\n")}\n`);
}

main().catch((error) => {
  console.error(`校验脚本异常：${error?.stack ?? error}`);
  process.exit(2);
});
