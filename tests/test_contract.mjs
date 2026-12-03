import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import {
  CAPABILITY_NAMES, CONTRACT, CONTRACT_VERSION, capabilitiesFor, capabilitiesPayload,
  defaultCapabilities, missingCapabilities, platformName, routeEntry,
} from "../workbench/contract.mjs";

const repo = fileURLToPath(new URL("../", import.meta.url));

assert.equal(CONTRACT_VERSION, 1);
assert.deepEqual(new Set(Object.keys(CONTRACT.platforms.macos)), new Set(CAPABILITY_NAMES));
assert.deepEqual(new Set(Object.keys(CONTRACT.platforms.android)), new Set(CAPABILITY_NAMES));

const mac = defaultCapabilities("macos");
const android = defaultCapabilities("android");
assert.equal(mac.flash, true);
assert.equal(mac.packageInstall, true);
assert.equal(android.flash, false);
assert.equal(android.usbPermissionPrompt, true);
assert.equal(android.screenAlwaysOn, true);
for (const name of CAPABILITY_NAMES) {
  assert.equal(typeof mac[name], "boolean", name);
  assert.equal(typeof android[name], "boolean", name);
}

assert.equal(platformName("android"), "android");
assert.equal(platformName("macOS"), "macos");
assert.equal(platformName("darwin"), "macos");

const overridden = capabilitiesFor("android", { usbPermissionPrompt: false, fileImport: true });
assert.equal(overridden.usbPermissionPrompt, false);
assert.equal(overridden.fileImport, true);
assert.throws(() => capabilitiesFor("android", { edl: "yes" }), /must be a boolean/);

const seen = new Set();
for (const route of CONTRACT.routes) {
  const key = `${route.method} ${route.path}`;
  assert.ok(!seen.has(key), `duplicate route ${key}`);
  seen.add(key);
  assert.ok(["GET", "POST"].includes(route.method), key);
  for (const name of route.requires) {
    assert.ok(CAPABILITY_NAMES.includes(name), `${key} requires unknown capability ${name}`);
  }
}

assert.equal(routeEntry("GET", "/api/capabilities")?.path, "/api/capabilities");
assert.equal(routeEntry("GET", "/api/state")?.mutating, false);
assert.equal(routeEntry("POST", "/api/shutdown")?.requires[0], "shutdown");
assert.equal(routeEntry("POST", "/api/nope"), null);
assert.deepEqual(missingCapabilities(routeEntry("POST", "/api/plan"), android), []);
assert.deepEqual(missingCapabilities(routeEntry("POST", "/api/edl/write"), mac), ["edlWrite"]);
assert.equal(routeEntry("POST", "/api/display/wake")?.requires[0], "packageInstall");

const payload = capabilitiesPayload({ platform: "android", appVersion: "test", capabilities: android, webDist: "a".repeat(64) });
assert.equal(payload.contract_version, 1);
assert.equal(payload.platform, "android");
assert.equal(payload.web_dist_sha256, "a".repeat(64));

// The shared frontend must not branch on the user agent or platform name for
// feature visibility; capabilities are the only feature switch.
const app = await readFile(new URL("../workbench/web/app.js", import.meta.url), "utf8");
assert.ok(!/navigator\.userAgent/.test(app), "app.js must not sniff the user agent");
assert.ok(!/platform\s*===\s*["']macos["']\s*\)\s*\{?\s*if/.test(app), "no platform-based feature branch");
assert.ok(/apiResponse\("capabilities"\)/.test(app), "app.js loads the capability contract");

// No contract capability may be dropped by the macOS or Android table.
for (const platform of ["macos", "android"]) {
  const table = CONTRACT.platforms[platform];
  for (const name of CAPABILITY_NAMES) assert.equal(typeof table[name], "boolean", `${platform}.${name}`);
}

console.log(JSON.stringify({ ok: true, contract_version: CONTRACT_VERSION, routes: CONTRACT.routes.length, capabilities: CAPABILITY_NAMES.length }));
