import { createHash, createPublicKey, verify } from "node:crypto";

export const CLOUD_CATALOG_SCHEMA = 1;
export const CLOUD_CATALOG_URL = "https://packages.morningcraft.cc/action5/v1/catalog.json";
const ID = /^[a-z][a-z0-9-]{0,63}$/;
const VERSION = /^[0-9]+\.[0-9]+\.[0-9]+$/;
const SHA256 = /^[a-f0-9]{64}$/;

function object(value, label) {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error(`${label} must be an object`);
  return value;
}
function text(value, label) {
  if (typeof value !== "string" || !value.trim()) throw new Error(`${label} must be a non-empty string`);
  return value;
}
function integer(value, label) {
  if (!Number.isSafeInteger(value) || value <= 0) throw new Error(`${label} must be a positive integer`);
  return value;
}

/** Parse and validate one signed-catalog payload against a camera profile. */
export function parseCloudCatalog(bytes, expectedProfile) {
  let value;
  try { value = JSON.parse(Buffer.isBuffer(bytes) ? bytes.toString("utf8") : String(bytes)); }
  catch { throw new Error("capability catalog is not valid JSON"); }
  const root = object(value, "catalog");
  if (root.schema !== CLOUD_CATALOG_SCHEMA) throw new Error(`catalog schema must be ${CLOUD_CATALOG_SCHEMA}`);
  if (root.profile !== expectedProfile) throw new Error(`catalog profile ${root.profile} does not match ${expectedProfile}`);
  if (!Array.isArray(root.packages)) throw new Error("catalog packages must be an array");
  const seen = new Set();
  const packages = root.packages.map((raw) => {
    const item = object(raw, "package");
    const id = text(item.id, "package id");
    if (!ID.test(id)) throw new Error(`invalid capability id: ${id}`);
    if (seen.has(id)) throw new Error(`duplicate capability: ${id}`);
    seen.add(id);
    const version = text(item.version, `${id}.version`);
    if (!VERSION.test(version)) throw new Error(`${id} has invalid version`);
    const url = text(item.url, `${id}.url`);
    if (url.startsWith("http://") || url.startsWith("https://") || url.startsWith("/") ||
        url.includes("..") || url.includes("\\")) {
      throw new Error(`${id}.url must be a relative path`);
    }
    const sha256 = text(item.sha256, `${id}.sha256`);
    if (!SHA256.test(sha256)) throw new Error(`${id}.sha256 is invalid`);
    const requires = {};
    if (item.requires !== undefined) {
      for (const [key, constraint] of Object.entries(object(item.requires, `${id}.requires`))) {
        if (key !== "foundation" || typeof constraint !== "string") throw new Error(`${id}.requires is invalid`);
        requires[key] = constraint;
      }
    }
    const signature = item.signature === undefined ? null : text(item.signature, `${id}.signature`);
    const size = item.size === undefined ? null : integer(item.size, `${id}.size`);
    return { id, version, requires, profile: root.profile, url, sha256, signature, size, notes: item.notes ?? null };
  });
  return { schema: root.schema, profile: root.profile, generatedAt: root.generated_at ?? null, packages };
}

/** Verify the detached Ed25519 signature over the exact catalog bytes. */
export function verifyCloudCatalog(bytes, signature, publicKeyPem) {
  const key = createPublicKey(publicKeyPem);
  if (key.asymmetricKeyType !== "ed25519") throw new Error("catalog public key is not Ed25519");
  if (!Buffer.isBuffer(signature) || signature.length !== 64) throw new Error("catalog signature must be 64 bytes");
  return verify(null, Buffer.isBuffer(bytes) ? bytes : Buffer.from(bytes), key, signature);
}

export function compareVersions(left, right) {
  const a = String(left).split(".").map((part) => Number.parseInt(part, 10) || 0);
  const b = String(right).split(".").map((part) => Number.parseInt(part, 10) || 0);
  for (let index = 0; index < Math.max(a.length, b.length); index += 1) {
    const difference = (a[index] || 0) - (b[index] || 0);
    if (difference) return difference;
  }
  return 0;
}

function maxVersion(left, right) {
  if (!left) return right || null;
  if (!right) return left;
  return compareVersions(left, right) >= 0 ? left : right;
}

/**
 * 0.5 source policy:
 * cloud newer -> cloud; equal -> local; absent/invalid -> local;
 * cloud older -> local; never downgrade an installed version.
 */
export function resolveCloudCatalog(local, installed, catalog) {
  const online = new Map((catalog?.packages || []).map((item) => [item.id, item]));
  const ids = [...new Set([...Object.keys(local), ...Object.keys(installed), ...online.keys()])].sort();
  const result = {};
  for (const id of ids) {
    const localVersion = local[id] || null;
    const installedVersion = installed[id] || null;
    const candidate = online.get(id) || null;
    const floor = maxVersion(localVersion, installedVersion);
    if (!candidate) {
      if (localVersion) result[id] = { id, version: localVersion, source: "local", reason: "online-missing", package: null };
      continue;
    }
    if (!floor || compareVersions(candidate.version, floor) > 0) {
      result[id] = { id, version: candidate.version, source: "cloud", reason: "online-newer", package: candidate };
    } else if (compareVersions(candidate.version, floor) === 0) {
      result[id] = { id, version: floor, source: "local", reason: "same-version-local", package: candidate };
    } else {
      result[id] = { id, version: floor, source: "local", reason: "local-newer", package: candidate };
    }
  }
  return result;
}

export function catalogSha256(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}
