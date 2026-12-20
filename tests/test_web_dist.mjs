import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import { mkdtemp, readFile, readdir, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const repo = fileURLToPath(new URL("../", import.meta.url));

function aggregate(files) {
  const digest = createHash("sha256");
  for (const key of Object.keys(files).sort()) digest.update(key).update("\0").update(files[key].sha256).update("\n");
  return digest.digest("hex");
}

async function build(output) {
  const result = spawnSync(process.execPath, [join(repo, "workbench/build-web-dist.mjs"), output], { encoding: "utf8" });
  assert.equal(result.status, 0, result.stdout + result.stderr);
  return JSON.parse(result.stdout.trim().split("\n").pop());
}

const first = await mkdtemp(join(tmpdir(), "a5-web-dist-a-"));
const second = await mkdtemp(join(tmpdir(), "a5-web-dist-b-"));
try {
  const one = await build(first);
  const two = await build(second);
  assert.equal(one.web_dist_sha256, two.web_dist_sha256, "web-dist must be deterministic");
  assert.equal(one.contract_version, 1);

  const manifestA = await readFile(join(first, "manifest.json"), "utf8");
  const manifestB = await readFile(join(second, "manifest.json"), "utf8");
  assert.equal(manifestA, manifestB, "manifest.json must be byte-identical across builds");
  const manifest = JSON.parse(manifestA);
  assert.equal(manifest.web_dist_sha256, aggregate(manifest.files));
  assert.deepEqual(Object.keys(manifest.files).sort(), ["app.js", "i18n.js", "index.html", "style.css"]);

  for (const name of Object.keys(manifest.files)) {
    const built = await readFile(join(first, name));
    const source = await readFile(join(repo, "workbench/web", name));
    assert.deepEqual(built, source, `${name} must be a byte copy of the source`);
    assert.equal(createHash("sha256").update(built).digest("hex"), manifest.files[name].sha256);
  }

  // A checked-in dist/web-dist, when present, must describe the current source.
  const committed = join(repo, "dist/web-dist/manifest.json");
  const distManifest = await readFile(committed, "utf8").catch(() => null);
  if (distManifest !== null) {
    const parsed = JSON.parse(distManifest);
    assert.equal(parsed.web_dist_sha256, one.web_dist_sha256, "dist/web-dist is stale; rerun workbench/build-web-dist.mjs");
    for (const name of Object.keys(parsed.files)) {
      const source = await readFile(join(repo, "workbench/web", name));
      assert.equal(createHash("sha256").update(source).digest("hex"), parsed.files[name].sha256, `dist/web-dist/${name} is stale`);
    }
  }

  // No stray files in the output.
  const entries = await readdir(first);
  assert.deepEqual(entries.sort(), ["app.js", "i18n.js", "index.html", "manifest.json", "style.css"]);
} finally {
  await rm(first, { recursive: true, force: true });
  await rm(second, { recursive: true, force: true });
}

console.log(JSON.stringify({ ok: true, deterministic: true }));
