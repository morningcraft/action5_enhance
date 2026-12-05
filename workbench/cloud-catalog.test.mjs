import assert from "node:assert/strict";
import test from "node:test";
import {
  catalogIsExpired,
  parseCloudCatalog,
  resolveCloudCatalog,
  compareVersions,
} from "./cloud-catalog.mjs";

const profile = "ac204-b4deabe-5.15.123-ab602";
const release = "https://github.com/morningcraft/action5_enhance/releases/download/v0.5.0";
const mirror = "https://download.morningcraft.cc/action_enhance/0.5.0";

function catalog(entries, extra = {}) {
  return Buffer.from(JSON.stringify({
    schema: 1,
    profile,
    generated_at: "2026-12-05T00:00:00Z",
    expires_at: "2027-01-04T00:00:00Z",
    ...extra,
    packages: entries.map(([id, version]) => {
      const name = `a5-${id}-${version}-${profile}.tar.gz`;
      return {
        id, version, requires: { foundation: ">=0.4.1,<0.6.0" },
        urls: [`${release}/${name}`, `${mirror}/${name}`],
        url: `${release}/${name}`,
        sha256: "a".repeat(64), signature: "A".repeat(86) + "==", size: 1000, notes: "test",
      };
    }),
  }));
}

test("newer cloud wins", () => {
  const parsed = parseCloudCatalog(catalog([["photo-enhance", "0.4.5"]]), profile);
  const result = resolveCloudCatalog({ "photo-enhance": "0.4.4" }, {}, parsed);
  assert.equal(result["photo-enhance"].source, "cloud");
  assert.equal(result["photo-enhance"].version, "0.4.5");
  assert.equal(result["photo-enhance"].package.urls.length, 2);
});

test("same version uses local", () => {
  const parsed = parseCloudCatalog(catalog([["photo-enhance", "0.4.4"]]), profile);
  const result = resolveCloudCatalog({ "photo-enhance": "0.4.4" }, {}, parsed);
  assert.equal(result["photo-enhance"].source, "local");
  assert.equal(result["photo-enhance"].reason, "same-version-local");
});

test("missing catalog uses local", () => {
  const result = resolveCloudCatalog({ "photo-enhance": "0.4.4" }, {}, null);
  assert.equal(result["photo-enhance"].source, "local");
  assert.equal(result["photo-enhance"].reason, "online-missing");
});

test("older cloud does not downgrade", () => {
  const parsed = parseCloudCatalog(catalog([["photo-enhance", "0.4.2"]]), profile);
  const result = resolveCloudCatalog({ "photo-enhance": "0.4.4" }, { "photo-enhance": "0.4.4" }, parsed);
  assert.equal(result["photo-enhance"].source, "local");
  assert.equal(result["photo-enhance"].version, "0.4.4");
});

test("a5CLI keeps its exact mixed-case id", () => {
  const parsed = parseCloudCatalog(catalog([["a5CLI", "0.4.1"]]), profile);
  assert.equal(parsed.packages[0].id, "a5CLI");
  const result = resolveCloudCatalog({ a5CLI: "0.4.0" }, {}, parsed);
  assert.equal(result.a5CLI.source, "cloud");
  assert.equal(result.a5CLI.version, "0.4.1");
});

test("rejects wrong profile and relative URL by default", () => {
  const wrong = catalog([["photo-enhance", "0.4.4"]]).toString().replace(profile, "other");
  assert.throws(() => parseCloudCatalog(wrong, profile));
  const relative = Buffer.from(JSON.stringify({
    schema: 1, profile, packages: [{
      id: "photo-enhance", version: "0.4.4", requires: {},
      url: "packages/a5-photo-enhance.tar.gz", sha256: "a".repeat(64),
    }],
  }));
  assert.throws(() => parseCloudCatalog(relative, profile), /absolute https/);
  assert.doesNotThrow(() => parseCloudCatalog(relative, profile, { allowRelative: true }));
});

test("rejects unsafe or disallowed absolute URLs", () => {
  for (const url of [
    "http://github.com/a",
    "https://evil.example/a",
    "https://user:pass@github.com/a",
    "https://github.com:8443/a",
    "https://github.com/a/../b",
  ]) {
    const bytes = Buffer.from(JSON.stringify({
      schema: 1, profile, packages: [{
        id: "photo-enhance", version: "0.4.4", requires: {},
        urls: [url], sha256: "a".repeat(64),
      }],
    }));
    assert.throws(() => parseCloudCatalog(bytes, profile), Error, url);
  }
});

test("expiry is parsed and checked", () => {
  const parsed = parseCloudCatalog(catalog([["photo-enhance", "0.4.4"]]), profile);
  assert.equal(parsed.expiresAt, "2027-01-04T00:00:00.000Z");
  assert.equal(catalogIsExpired(parsed, Date.parse("2026-12-05T00:00:00Z")), false);
  assert.equal(catalogIsExpired(parsed, Date.parse("2027-01-05T00:00:00Z")), true);
  const expired = parseCloudCatalog(catalog([["photo-enhance", "0.4.4"]], { expires_at: "2026-01-01T00:00:00Z" }), profile);
  assert.equal(catalogIsExpired(expired, Date.parse("2026-12-05T00:00:00Z")), true);
  assert.throws(() => parseCloudCatalog(catalog([], { expires_at: "not-a-date" }), profile));
});

test("urls are authoritative and legacy url is validated", () => {
  const bytes = Buffer.from(JSON.stringify({
    schema: 1, profile, packages: [{
      id: "photo-enhance", version: "0.4.4", requires: {},
      url: `${release}/first.tar.gz`,
      urls: [`${release}/first.tar.gz`, `${mirror}/second.tar.gz`],
      sha256: "a".repeat(64),
    }],
  }));
  const parsed = parseCloudCatalog(bytes, profile);
  assert.deepEqual(parsed.packages[0].urls, [`${release}/first.tar.gz`, `${mirror}/second.tar.gz`]);
  assert.equal(parsed.packages[0].url, `${release}/first.tar.gz`);

  const tooMany = Buffer.from(JSON.stringify({
    schema: 1, profile, packages: [{
      id: "photo-enhance", version: "0.4.4", requires: {},
      urls: Array.from({ length: 5 }, (_, i) => `${release}/${i}.tar.gz`),
      sha256: "a".repeat(64),
    }],
  }));
  assert.throws(() => parseCloudCatalog(tooMany, profile), /1\.\.4/);
});

test("version comparison is numeric", () => {
  assert.ok(compareVersions("0.10.0", "0.9.9") > 0);
  assert.equal(compareVersions("1.2.3", "1.2.3"), 0);
});
