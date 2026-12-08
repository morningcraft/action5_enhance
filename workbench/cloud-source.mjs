import { createHash } from "node:crypto";
import { chmod, mkdir, readFile, rename, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import {
  CLOUD_CATALOG_FALLBACK_URL,
  CLOUD_CATALOG_URL,
  CLOUDFLARE_CATALOG_URL,
  catalogIsExpired,
  parseCloudCatalog,
  resolveCloudCatalog,
  validatePackageUrl,
  verifyCloudCatalog,
} from "./cloud-catalog.mjs";

const CATALOG_LIMIT = 256 * 1024;
const PACKAGE_LIMIT = 16 * 1024 * 1024;
const MAX_REDIRECTS = 3;
const CACHE_TTL_MS = 24 * 60 * 60 * 1000;

function signatureUrl(url) {
  return `${url}.sig`;
}

function safeError(error) {
  return String(error?.message || error || "在线能力包目录不可用").slice(0, 240);
}

async function fetchManual(fetchImpl, url, limit, timeoutMs) {
  let current = new URL(url);
  for (let hop = 0; hop <= MAX_REDIRECTS; hop += 1) {
    validatePackageUrl(current.href, "catalog URL");
    const response = await fetchImpl(current.href, {
      redirect: "manual",
      signal: AbortSignal.timeout(timeoutMs),
      headers: { accept: "application/json, application/octet-stream;q=0.9" },
    });
    if (response.status >= 300 && response.status < 400) {
      const location = response.headers.get("location");
      if (!location) throw new Error("catalog redirect has no Location");
      current = new URL(location, current);
      continue;
    }
    if (!response.ok) throw new Error(`catalog HTTP ${response.status}`);
    const body = Buffer.from(await response.arrayBuffer());
    if (body.length > limit) throw new Error("catalog response is too large");
    return body;
  }
  throw new Error("catalog redirected too many times");
}

/**
 * Online capability source for the macOS Node backend.
 * Catalog and signature are fetched as a pair from the same source; a bad
 * signature is never parsed as a catalog.
 */
export function createCloudSource({
  profile,
  publicKeyPem,
  cacheDir,
  catalogUrls = [CLOUD_CATALOG_URL, CLOUDFLARE_CATALOG_URL, CLOUD_CATALOG_FALLBACK_URL],
  fetchImpl = globalThis.fetch,
  importArchive,
  now = () => Date.now(),
  timeoutMs = 15_000,
  cacheTtlMs = CACHE_TTL_MS,
} = {}) {
  if (typeof profile !== "string" || !profile) throw new Error("cloud source requires a profile");
  if (!publicKeyPem) throw new Error("cloud source requires a public key");
  if (typeof fetchImpl !== "function") throw new Error("cloud source requires fetch");
  if (typeof importArchive !== "function") throw new Error("cloud source requires importArchive");
  let memory = null;

  function payload(cache, local = {}, installed = {}, extra = {}) {
    const selection = resolveCloudCatalog(local, installed, cache.catalog);
    const updates = Object.values(selection).filter(item => item.source === "cloud");
    return {
      ok: true,
      source: cache.source,
      fetched_at: new Date(cache.fetchedAt).toISOString(),
      expires_at: cache.catalog.expiresAt,
      expired: catalogIsExpired(cache.catalog, now()),
      stale: false,
      packages: cache.catalog.packages.map(({ id, version, requires, profile: p, urls, sha256, signature, size, notes }) => ({
        id, version, requires, profile: p, urls, sha256, signature, size, notes,
      })),
      selection,
      updates,
      ...extra,
    };
  }

  async function loadCache() {
    if (memory) return memory;
    if (!cacheDir) return null;
    try {
      const [catalogBytes, signature] = await Promise.all([
        readFile(join(cacheDir, "catalog.json")),
        readFile(join(cacheDir, "catalog.json.sig")),
      ]);
      if (!verifyCloudCatalog(catalogBytes, signature, publicKeyPem)) return null;
      const catalog = parseCloudCatalog(catalogBytes, profile);
      memory = { catalog, source: "cache", fetchedAt: Date.now(), bytes: catalogBytes, signature };
      return memory;
    } catch {
      return null;
    }
  }

  async function saveCache(catalog, bytes, signature, source) {
    if (cacheDir) {
      await mkdir(cacheDir, { recursive: true, mode: 0o700 });
      const suffix = `${process.pid}-${Math.random().toString(16).slice(2)}`;
      const jsonTemp = join(cacheDir, `catalog-${suffix}.json`);
      const sigTemp = join(cacheDir, `catalog-${suffix}.sig`);
      await writeFile(jsonTemp, bytes, { mode: 0o600 });
      await writeFile(sigTemp, signature, { mode: 0o600 });
      await rename(jsonTemp, join(cacheDir, "catalog.json"));
      await rename(sigTemp, join(cacheDir, "catalog.json.sig"));
      await chmod(join(cacheDir, "catalog.json"), 0o600).catch(() => {});
      await chmod(join(cacheDir, "catalog.json.sig"), 0o600).catch(() => {});
    }
    memory = { catalog, source, fetchedAt: Date.now(), bytes, signature };
  }

  async function fetchCatalog() {
    const errors = [];
    for (const base of catalogUrls) {
      try {
        const [bytes, signature] = await Promise.all([
          fetchManual(fetchImpl, base, CATALOG_LIMIT, timeoutMs),
          fetchManual(fetchImpl, signatureUrl(base), 64, timeoutMs),
        ]);
        if (!verifyCloudCatalog(bytes, signature, publicKeyPem)) throw new Error("catalog signature verification failed");
        const catalog = parseCloudCatalog(bytes, profile);
        if (catalogIsExpired(catalog, now())) throw new Error("catalog has expired");
        await saveCache(catalog, bytes, signature, new URL(base).hostname);
        return memory;
      } catch (error) {
        errors.push(`${new URL(base).hostname}: ${safeError(error)}`);
      }
    }
    throw new Error(errors.join("; ") || "no catalog source");
  }

  async function status(local = {}, installed = {}) {
    const cache = await loadCache();
    if (!cache) return { ok: false, error: "还没有可用的在线能力包目录" };
    return payload(cache, local, installed);
  }

  async function check({ force = false, local = {}, installed = {} } = {}) {
    const cache = await loadCache();
    if (!force && cache && now() - cache.fetchedAt < cacheTtlMs && !catalogIsExpired(cache.catalog, now())) {
      return payload(cache, local, installed);
    }
    try {
      const fresh = await fetchCatalog();
      return payload(fresh, local, installed);
    } catch (error) {
      if (cache) return payload(cache, local, installed, { stale: true, error: safeError(error) });
      return { ok: false, error: safeError(error) };
    }
  }

  async function importPackage(id, { local = {}, installed = {} } = {}) {
    let cache = await loadCache();
    if (!cache) {
      const checked = await check({ local, installed });
      if (!checked.ok) throw new Error(checked.error || "还没有可用的在线能力包目录");
      cache = await loadCache();
    }
    if (!cache) throw new Error("还没有可用的在线能力包目录");
    if (catalogIsExpired(cache.catalog, now())) throw new Error("在线能力包目录已过期，请先刷新");
    const entry = cache.catalog.packages.find(item => item.id === id);
    if (!entry) throw new Error(`能力包目录中没有 ${id}`);
    if (!entry.signature) throw new Error(`${id} 缺少包签名，不能在线安装`);
    const selected = resolveCloudCatalog(local, installed, cache.catalog)[id];
    if (!selected || selected.source !== "cloud") throw new Error(`${id} 没有可用的在线版本`);
    const errors = [];
    for (const url of entry.urls) {
      try {
        const contents = await fetchManual(fetchImpl, url, PACKAGE_LIMIT, timeoutMs);
        if (contents.length !== entry.size) throw new Error("package size differs");
        const digest = createHash("sha256").update(contents).digest("hex");
        if (digest !== entry.sha256) throw new Error("package SHA-256 differs");
        const result = await importArchive({ contents, id, version: entry.version, signature: entry.signature });
        return { ok: true, id, version: entry.version, source: new URL(url).hostname, result };
      } catch (error) {
        errors.push(`${new URL(url).hostname}: ${safeError(error)}`);
      }
    }
    throw new Error(errors.join("; ") || `无法下载 ${id}`);
  }

  function clear() {
    memory = null;
    if (cacheDir) {
      return rm(join(cacheDir, "catalog.json"), { force: true })
        .then(() => rm(join(cacheDir, "catalog.json.sig"), { force: true }));
    }
    return Promise.resolve();
  }

  return { check, status, importPackage, clear };
}
