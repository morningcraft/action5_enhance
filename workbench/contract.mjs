// Shared Workbench API contract.
//
// The JSON file is the source of truth for the macOS Node backend, the Android
// Kotlin backend and the browser tests.  Keep platform differences in
// capabilities only; the frontend must never branch on the platform name.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

export const CONTRACT = JSON.parse(readFileSync(fileURLToPath(new URL("./contract.json", import.meta.url)), "utf8"));
export const CONTRACT_VERSION = CONTRACT.contract_version;
export const CAPABILITY_NAMES = Object.freeze([...CONTRACT.capabilities]);
export const PLATFORMS = Object.freeze(Object.keys(CONTRACT.platforms).filter(name => name !== "linux"));

export function platformName(value) {
  const name = String(value || "").toLowerCase();
  if (name === "android") return "android";
  if (name === "macos" || name === "darwin" || name === "mac") return "macos";
  if (process.platform === "darwin") return "macos";
  return "linux";
}

export function defaultCapabilities(platform) {
  const name = platformName(platform);
  const table = CONTRACT.platforms[name] || CONTRACT.platforms.linux;
  return Object.fromEntries(CAPABILITY_NAMES.map(key => [key, table[key] === true]));
}

export function capabilitiesFor(platform, overrides = {}) {
  const result = defaultCapabilities(platform);
  for (const name of CAPABILITY_NAMES) {
    if (Object.hasOwn(overrides, name)) {
      if (typeof overrides[name] !== "boolean") throw new Error(`Capability ${name} must be a boolean`);
      result[name] = overrides[name];
    }
  }
  return result;
}

export function routeEntry(method, pathname) {
  return CONTRACT.routes.find(route => route.method === method && route.path === pathname) || null;
}

export function missingCapabilities(route, capabilities) {
  return (route?.requires || []).filter(name => capabilities[name] !== true);
}

export function capabilitiesPayload({ platform, appVersion = null, capabilities, webDist = null }) {
  return {
    contract_version: CONTRACT_VERSION,
    platform,
    app_version: appVersion,
    capabilities,
    ...(webDist ? { web_dist_sha256: webDist } : {}),
  };
}
