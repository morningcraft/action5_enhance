import assert from "node:assert/strict";
import test from "node:test";
import { parseCloudCatalog, resolveCloudCatalog, compareVersions } from "./cloud-catalog.mjs";

const profile = "ac204-b4deabe-5.15.123-ab602";
function catalog(entries) {
  return Buffer.from(JSON.stringify({
    schema: 1, profile, generated_at: "2026-12-02T00:00:00Z",
    packages: entries.map(([id, version]) => ({
      id, version, requires: { foundation: ">=0.4.1,<0.5.0" },
      url: `packages/a5-${id}-${version}-${profile}.tar.gz`,
      sha256: "a".repeat(64), signature: "A".repeat(86) + "==", size: 1000, notes: "test",
    })),
  }));
}

test("newer cloud wins", () => {
  const parsed = parseCloudCatalog(catalog([["photo-enhance", "0.4.5"]]), profile);
  const result = resolveCloudCatalog({ "photo-enhance": "0.4.4" }, {}, parsed);
  assert.equal(result["photo-enhance"].source, "cloud");
  assert.equal(result["photo-enhance"].version, "0.4.5");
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

test("rejects profile and relative URL violations", () => {
  assert.throws(() => parseCloudCatalog(catalog([["photo-enhance", "0.4.4"]]).toString().replace(profile, "other"), profile));
  assert.throws(() => parseCloudCatalog(catalog([["photo-enhance", "0.4.4"]]).toString().replace("packages/a5", "https://evil/a5"), profile));
});

test("version comparison is numeric", () => {
  assert.ok(compareVersions("0.10.0", "0.9.9") > 0);
  assert.equal(compareVersions("1.2.3", "1.2.3"), 0);
});
