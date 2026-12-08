import assert from "node:assert/strict";
import { generateKeyPairSync, sign, createHash } from "node:crypto";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { createCloudSource } from "./cloud-source.mjs";

const profile = "ac204-b4deabe-5.15.123-ab602";
const primary = "https://github.com/morningcraft/action5_enhance/releases/latest/download/catalog.json";
const fallback = "https://raw.githubusercontent.com/morningcraft/action5_enhance/main/capability-catalog/v1/catalog.json";
const cloudflare = "https://download.morningcraft.cc/action_enhance/catalog/v1/catalog.json";
const keyPair = generateKeyPairSync("ed25519");
const publicKeyPem = keyPair.publicKey.export({ type: "spki", format: "pem" });

function signedCatalog(entries, { expires = "2027-01-04T00:00:00Z" } = {}) {
  const packages = entries.map(([id, version, urls, bytes]) => ({
    id, version, requires: {}, urls,
    sha256: createHash("sha256").update(bytes).digest("hex"),
    signature: Buffer.from(sign(null, bytes, keyPair.privateKey)).toString("base64"),
    size: bytes.length,
  }));
  const bytes = Buffer.from(JSON.stringify({
    schema: 1, profile, generated_at: "2026-12-05T00:00:00Z", expires_at: expires, packages,
  }));
  return { bytes, signature: sign(null, bytes, keyPair.privateKey) };
}

function response(body, init = {}) {
  return new Response(body, init);
}

function source({ fixture, cacheDir, importArchive = async () => ({ imported: true }) }) {
  const fetcher = async (url) => {
    const item = fixture.get(url);
    if (!item) throw new Error(`unexpected URL ${url}`);
    if (item instanceof Error) throw item;
    return new Response(item.body, { status: item.status ?? 200, headers: item.headers });
  };
  return createCloudSource({
    profile, publicKeyPem, cacheDir, fetchImpl: fetcher, importArchive,
    now: () => Date.parse("2026-12-05T12:00:00Z"),
  });
}

test("check verifies a signed catalog and resolves an update", async () => {
  const packageBytes = Buffer.from("package-one");
  const catalog = signedCatalog([["photo-enhance", "0.4.5", [`https://github.com/a/releases/download/v/photo.tar.gz`], packageBytes]]);
  const fixture = new Map([
    [primary, { body: catalog.bytes }],
    [`${primary}.sig`, { body: catalog.signature }],
  ]);
  const cloud = source({ fixture, cacheDir: null });
  const result = await cloud.check({ local: { "photo-enhance": "0.4.4" }, installed: {} });
  assert.equal(result.ok, true);
  assert.equal(result.source, "github.com");
  assert.equal(result.updates.length, 1);
  assert.equal(result.updates[0].version, "0.4.5");
});

test("primary failure falls back as a complete catalog/signature pair", async () => {
  const catalog = signedCatalog([]);
  const fixture = new Map([
    [primary, new Error("offline")],
    [fallback, { body: catalog.bytes }],
    [`${fallback}.sig`, { body: catalog.signature }],
  ]);
  const cloud = source({ fixture, cacheDir: null });
  const result = await cloud.check();
  assert.equal(result.ok, true);
  assert.equal(result.source, "raw.githubusercontent.com");
});

test("signature tampering is rejected before parsing", async () => {
  const catalog = signedCatalog([]);
  const bad = Buffer.from(catalog.signature);
  bad[0] ^= 1;
  const fixture = new Map([
    [primary, { body: catalog.bytes }],
    [`${primary}.sig`, { body: bad }],
    [fallback, { body: catalog.bytes }],
    [`${fallback}.sig`, { body: bad }],
  ]);
  const cloud = source({ fixture, cacheDir: null });
  const result = await cloud.check();
  assert.equal(result.ok, false);
  assert.match(result.error, /signature/);
});

test("expired catalog is not accepted, and cached stale data stays non-installable", async () => {
  const cacheDir = await mkdtemp(join(tmpdir(), "a5-cloud-cache-"));
  const packageBytes = Buffer.from("package");
  const catalog = signedCatalog(
    [["photo-enhance", "0.4.5", ["https://github.com/a/photo.tar.gz"], packageBytes]],
    { expires: "2026-01-01T00:00:00Z" },
  );
  const fixture = new Map([
    [primary, { body: catalog.bytes }],
    [`${primary}.sig`, { body: catalog.signature }],
    [fallback, { body: catalog.bytes }],
    [`${fallback}.sig`, { body: catalog.signature }],
  ]);
  const cloud = source({ fixture, cacheDir });
  const result = await cloud.check({ local: { "photo-enhance": "0.4.4" } });
  assert.equal(result.ok, false);
  assert.match(result.error, /expired/);
  let imported = false;
  const cloudWithImport = source({ fixture, cacheDir, importArchive: async () => { imported = true; } });
  await assert.rejects(() => cloudWithImport.importPackage("photo-enhance", { local: { "photo-enhance": "0.4.4" } }), /过期|目录|expired/);
  assert.equal(imported, false);
  await rm(cacheDir, { recursive: true, force: true });
});

test("manual redirect to an allowed host is followed, evil host is rejected", async () => {
  const packageBytes = Buffer.from("package");
  const catalog = signedCatalog([["photo-enhance", "0.4.5", ["https://github.com/a/pkg.tar.gz"], packageBytes]]);
  const redirect = "https://release-assets.githubusercontent.com/a/pkg.tar.gz";
  const fixture = new Map([
    [primary, { body: catalog.bytes }],
    [`${primary}.sig`, { body: catalog.signature }],
    ["https://github.com/a/pkg.tar.gz", { status: 302, body: "", headers: { location: redirect } }],
    [redirect, { body: packageBytes }],
  ]);
  const cloud = source({ fixture, cacheDir: null, importArchive: async ({ contents }) => ({ length: contents.length }) });
  const result = await cloud.importPackage("photo-enhance", { local: { "photo-enhance": "0.4.4" } });
  assert.equal(result.ok, true);
  const bad = new Map([
    [primary, { status: 302, body: "", headers: { location: "https://evil.example/pkg" } }],
    [`${primary}.sig`, { body: catalog.signature }],
    [fallback, { body: catalog.bytes }],
    [`${fallback}.sig`, { body: catalog.signature }],
  ]);
  const rejected = await source({ fixture: bad, cacheDir: null }).check();
  assert.equal(rejected.ok, true); // fallback still succeeds
  assert.equal(rejected.source, "raw.githubusercontent.com");
});

test("cache survives a network outage", async () => {
  const cacheDir = await mkdtemp(join(tmpdir(), "a5-cloud-cache-"));
  const catalog = signedCatalog([]);
  const fixture = new Map([
    [primary, { body: catalog.bytes }],
    [`${primary}.sig`, { body: catalog.signature }],
  ]);
  const cloud = source({ fixture, cacheDir });
  const first = await cloud.check();
  assert.equal(first.ok, true);
  const offline = new Map();
  const cached = source({ fixture: offline, cacheDir });
  const result = await cached.status();
  assert.equal(result.ok, true);
  assert.equal(result.source, "cache");
  await rm(cacheDir, { recursive: true, force: true });
});

test("package SHA mismatch is rejected and next mirror can succeed", async () => {
  const packageBytes = Buffer.from("good-package");
  const badBytes = Buffer.from("bad-package");
  const first = "https://github.com/a/first.tar.gz";
  const second = "https://download.morningcraft.cc/second.tar.gz";
  const catalog = signedCatalog([["photo-enhance", "0.4.5", [first, second], packageBytes]]);
  const fixture = new Map([
    [primary, { body: catalog.bytes }],
    [`${primary}.sig`, { body: catalog.signature }],
    [first, { body: badBytes }],
    [second, { body: packageBytes }],
  ]);
  const cloud = source({ fixture, cacheDir: null });
  const result = await cloud.importPackage("photo-enhance", { local: { "photo-enhance": "0.4.4" } });
  assert.equal(result.ok, true);
  assert.equal(result.source, "download.morningcraft.cc");
});

test("GitHub failure falls back to the Cloudflare catalog before raw GitHub", async () => {
  const catalog = signedCatalog([]);
  const fixture = new Map([
    [primary, new Error("github unavailable")],
    [cloudflare, { body: catalog.bytes }],
    [cloudflare + ".sig", { body: catalog.signature }],
  ]);
  const cloud = source({ fixture, cacheDir: null });
  const result = await cloud.check();
  assert.equal(result.ok, true);
  assert.equal(result.source, "download.morningcraft.cc");
});
