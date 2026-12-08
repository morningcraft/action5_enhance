import { createHash, createPublicKey, verify } from "node:crypto";

export const CLOUD_CATALOG_SCHEMA = 1;
export const CLOUD_CATALOG_URL =
  "https://github.com/morningcraft/action5_enhance/releases/latest/download/catalog.json";
export const CLOUD_CATALOG_FALLBACK_URL =
  "https://raw.githubusercontent.com/morningcraft/action5_enhance/main/capability-catalog/v1/catalog.json";
export const CLOUDFLARE_CATALOG_URL =
  "https://download.morningcraft.cc/action_enhance/catalog/v1/catalog.json";
export const CLOUDFLARE_BASE_URL =
  "https://download.morningcraft.cc/action_enhance";
export const CLOUD_CATALOG_ALLOWED_HOSTS = Object.freeze([
  "github.com",
  "objects.githubusercontent.com",
  "release-assets.githubusercontent.com",
  "raw.githubusercontent.com",
  "download.morningcraft.cc",
]);

const ID = /^[A-Za-z][A-Za-z0-9-]{0,63}$/;
const VERSION = /^[0-9]+\.[0-9]+\.[0-9]+$/;
const SHA256 = /^[a-f0-9]{64}$/;
const MAX_URLS = 4;
const MAX_URL_LENGTH = 2048;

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
function timestamp(value, label) {
  if (value === undefined || value === null) return null;
  const raw = text(value, label);
  const parsed = Date.parse(raw);
  if (!Number.isFinite(parsed)) throw new Error(`${label} must be an ISO-8601 timestamp`);
  return new Date(parsed).toISOString();
}

/**
 * Validate one package URL. Production catalogs must use absolute HTTPS URLs;
 * relative paths are accepted only for legacy/local fixtures.
 */
export function validatePackageUrl(value, label = "package url", { allowRelative = false } = {}) {
  const raw = text(value, label);
  if (raw.length > MAX_URL_LENGTH) throw new Error(`${label} is too long`);
  if (raw.includes("..") || raw.includes("\\")) throw new Error(`${label} contains an unsafe path`);
  const hasScheme = /^[A-Za-z][A-Za-z0-9+.-]*:/.test(raw);
  if (!hasScheme) {
    if (!allowRelative || raw.startsWith("/") || raw.startsWith("?") || raw.startsWith("#")) {
      throw new Error(`${label} must be an absolute https URL`);
    }
    return raw;
  }
  let parsed;
  try { parsed = new URL(raw); } catch { throw new Error(`${label} is not a valid URL`); }
  if (parsed.protocol !== "https:") throw new Error(`${label} must use https`);
  if (parsed.username || parsed.password) throw new Error(`${label} must not contain userinfo`);
  if (parsed.hash) throw new Error(`${label} must not contain a fragment`);
  if (parsed.port && parsed.port !== "443") throw new Error(`${label} must use port 443`);
  if (!CLOUD_CATALOG_ALLOWED_HOSTS.includes(parsed.hostname.toLowerCase())) {
    throw new Error(`${label} host is not allowed: ${parsed.hostname}`);
  }
  if (parsed.pathname.split("/").some((part) => part === "..")) throw new Error(`${label} contains an unsafe path`);
  return raw;
}

function packageUrls(item, id, allowRelative) {
  const value = item.urls;
  let urls;
  if (value !== undefined) {
    if (!Array.isArray(value) || value.length < 1 || value.length > MAX_URLS) {
      throw new Error(`${id}.urls must contain 1..${MAX_URLS} URLs`);
    }
    urls = value.map((entry, index) => validatePackageUrl(entry, `${id}.urls[${index}]`, { allowRelative }));
  } else {
    urls = [validatePackageUrl(item.url, `${id}.url`, { allowRelative })];
  }
  // Validate a legacy 'url' too when both are present; urls[] remains authoritative.
  if (value !== undefined && item.url !== undefined) {
    validatePackageUrl(item.url, `${id}.url`, { allowRelative });
  }
  if (new Set(urls).size !== urls.length) throw new Error(`${id}.urls contains duplicate URLs`);
  return urls;
}

/** Parse and validate one signed-catalog payload against a camera profile. */
export function parseCloudCatalog(bytes, expectedProfile, options = {}) {
  const allowRelative = options.allowRelative === true;
  let value;
  try { value = JSON.parse(Buffer.isBuffer(bytes) ? bytes.toString("utf8") : String(bytes)); }
  catch { throw new Error("capability catalog is not valid JSON"); }
  const root = object(value, "catalog");
  if (root.schema !== CLOUD_CATALOG_SCHEMA) throw new Error(`catalog schema must be ${CLOUD_CATALOG_SCHEMA}`);
  if (root.profile !== expectedProfile) throw new Error(`catalog profile ${root.profile} does not match ${expectedProfile}`);
  if (!Array.isArray(root.packages)) throw new Error("catalog packages must be an array");
  const expiresAt = timestamp(root.expires_at, "catalog.expires_at");
  const generatedAt = timestamp(root.generated_at, "catalog.generated_at");
  const seen = new Set();
  const packages = root.packages.map((raw) => {
    const item = object(raw, "package");
    const id = text(item.id, "package id");
    if (!ID.test(id)) throw new Error(`invalid capability id: ${id}`);
    if (seen.has(id)) throw new Error(`duplicate capability: ${id}`);
    seen.add(id);
    const version = text(item.version, `${id}.version`);
    if (!VERSION.test(version)) throw new Error(`${id} has invalid version`);
    const urls = packageUrls(item, id, allowRelative);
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
    return {
      id, version, requires, profile: root.profile, url: urls[0], urls,
      sha256, signature, size, notes: typeof item.notes === "string" ? item.notes : null,
    };
  });
  return { schema: root.schema, profile: root.profile, generatedAt, expiresAt, packages };
}

/** Verify the detached Ed25519 signature over the exact catalog bytes. */
export function verifyCloudCatalog(bytes, signature, publicKeyPem) {
  const key = createPublicKey(publicKeyPem);
  if (key.asymmetricKeyType !== "ed25519") throw new Error("catalog public key is not Ed25519");
  if (!Buffer.isBuffer(signature) || signature.length !== 64) throw new Error("catalog signature must be 64 bytes");
  return verify(null, Buffer.isBuffer(bytes) ? bytes : Buffer.from(bytes), key, signature);
}

export function catalogIsExpired(catalog, now = Date.now()) {
  if (!catalog?.expiresAt) return false;
  return Date.parse(catalog.expiresAt) <= now;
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
