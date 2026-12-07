#!/usr/bin/env node
// Build-time integrity gate for Android bundled capability packages.
//
// Verifies, using only Node crypto (Ed25519; no OpenSSL dependency):
//   1. dist bundle build.json is signed by the release key (build.json.sig);
//   2. every default bundle (foundation/a5CLI) archive is signed by the release key;
//   3. every optional bundle archive is signed by release or capability key;
//   4. the generated assets/a5-packages/build.json has protocol 2;
//   5. every artifact it lists exists in assets and matches its SHA-256;
//   6. every optional asset .sig verifies with one of the two keys.
// Exits 1 on any failure, 0 only when all checks pass and >=1 optional package
// was verified.
import { createPublicKey, createHash, verify } from "node:crypto";
import { readFileSync, readdirSync, existsSync } from "node:fs";
import { join } from "node:path";

const args = process.argv.slice(2);
function option(name, fallback = null) {
  const i = args.indexOf(name);
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback;
}
const bundles = option("--bundles");
const assets = option("--assets");
const releaseKeyPath = option("--release-key");
const capabilityKeyPath = option("--capability-key");
if (!bundles || !assets || !releaseKeyPath || !capabilityKeyPath) {
  console.error("用法: verify-bundled-packages.mjs --bundles <dist/workbench-acceptance> --assets <app/src/main/assets/a5-packages> --release-key <pem> --capability-key <pem>");
  process.exit(2);
}
const failures = [];
const notes = [];
function fail(message) { failures.push(message); notes.push("FAIL " + message); }
function ok(message) { notes.push("ok   " + message); }
function readKey(path) {
  try { return createPublicKey(readFileSync(path)); }
  catch (error) { fail(`信任公钥不可用：${path}（${error.message}）`); return null; }
}
function verifyWith(key, file, signaturePath) {
  if (!key) return false;
  try {
    const data = readFileSync(file);
    const signature = readFileSync(signaturePath);
    return signature.length === 64 && verify(null, data, key, signature);
  } catch (error) {
    fail(`验签读取失败：${file}（${error.message}）`);
    return false;
  }
}
function sha256(path) { return createHash("sha256").update(readFileSync(path)).digest("hex"); }

const releaseKey = readKey(releaseKeyPath);
const capabilityKey = readKey(capabilityKeyPath);

// 1. Signed bundle manifest.
const bundleManifest = join(bundles, "build.json");
const bundleSignature = join(bundles, "build.json.sig");
if (!existsSync(bundleManifest) || !existsSync(bundleSignature)) {
  fail(`dist 包清单或签名缺失：${bundleManifest} / ${bundleSignature}`);
} else if (!verifyWith(releaseKey, bundleManifest, bundleSignature)) {
  fail("dist build.json.sig 无法用 release 公钥验签");
} else {
  ok("dist build.json 由 release 公钥验签通过");
}

// 2/3. Signed default and optional bundle archives.
const bundleNames = existsSync(bundles) ? readdirSync(bundles) : [];
const defaultNames = bundleNames.filter(n => (n.startsWith("a5-foundation-") || n.startsWith("a5CLI-")) && n.endsWith(".tar.gz"));
if (defaultNames.length === 0) fail("dist 中没有 foundation/a5CLI 默认包");
for (const name of defaultNames) {
  const archive = join(bundles, name);
  const signature = archive + ".sig";
  if (!existsSync(signature)) { fail(`默认包缺少签名：${name}`); continue; }
  if (verifyWith(releaseKey, archive, signature)) ok(`默认包 release 验签：${name}`);
  else fail(`默认包签名无效（release）：${name}`);
}
const optionalDir = join(bundles, "optional");
const optionalNames = existsSync(optionalDir) ? readdirSync(optionalDir).filter(n => n.endsWith(".tar.gz")) : [];
if (optionalNames.length === 0) fail("dist/optional 中没有可选能力包（构建会产出无可选包的 APK）");
for (const name of optionalNames) {
  const archive = join(optionalDir, name);
  const signature = archive + ".sig";
  if (!existsSync(signature)) { fail(`可选包缺少签名：${name}`); continue; }
  const hitRelease = verifyWith(releaseKey, archive, signature);
  const hitCapability = verifyWith(capabilityKey, archive, signature);
  if (hitRelease) ok(`可选包 release 验签：${name}`);
  else if (hitCapability) ok(`可选包 capability 验签：${name}`);
  else fail(`可选包签名无效（release/capability 均不匹配）：${name}`);
}

// 4/5. Generated asset manifest: protocol + artifacts + SHA-256.
const assetManifestPath = join(assets, "build.json");
let assetManifest = null;
try { assetManifest = JSON.parse(readFileSync(assetManifestPath, "utf8")); }
catch (error) { fail(`APK 素材 build.json 不可读：${assetManifestPath}（${error.message}）`); }
if (assetManifest) {
  if (assetManifest.protocol !== 2) fail(`APK 素材 build.json protocol 不是 2：${assetManifest.protocol}`);
  else ok("APK 素材 build.json protocol=2");
  const artifacts = assetManifest.artifacts;
  if (!artifacts || typeof artifacts !== "object" || Object.keys(artifacts).length === 0) {
    fail("APK 素材 build.json 没有 artifacts");
  } else {
    for (const [name, expected] of Object.entries(artifacts)) {
      const path = join(assets, name.startsWith("a5-photo-enhance-") || name.startsWith("a5-devtools-ui-") ? "optional" : "", name);
      if (!existsSync(path)) { fail(`APK 素材缺少归档：${name}`); continue; }
      const actual = sha256(path);
      if (actual !== expected) fail(`APK 素材 SHA-256 与清单不一致：${name}（${actual} != ${expected}）`);
      else ok(`APK 素材 SHA-256：${name}`);
    }
  }
}

// 6. Optional asset signatures.
const assetOptionalDir = join(assets, "optional");
const assetOptional = existsSync(assetOptionalDir) ? readdirSync(assetOptionalDir).filter(n => n.endsWith(".a5pkg")) : [];
if (assetOptional.length === 0) fail("APK 素材中没有可选能力包 .a5pkg");
for (const name of assetOptional) {
  const archive = join(assetOptionalDir, name);
  const signature = archive + ".sig";
  if (!existsSync(signature)) { fail(`APK 素材可选包缺少签名：${name}`); continue; }
  const hitRelease = verifyWith(releaseKey, archive, signature);
  const hitCapability = verifyWith(capabilityKey, archive, signature);
  if (hitRelease) ok(`APK 素材可选包 release 验签：${name}`);
  else if (hitCapability) ok(`APK 素材可选包 capability 验签：${name}`);
  else fail(`APK 素材可选包签名无效：${name}`);
}

for (const note of notes) console.log("  " + note);
if (failures.length > 0) {
  console.error(`随包能力包/签名校验失败：${failures.length} 项`);
  process.exit(1);
}
console.log("随包能力包/签名校验：PASS（默认包 release 签名、可选包 release/capability 任一、素材 SHA 与 protocol 均通过）");