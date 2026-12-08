#!/usr/bin/env node
// Build the platform-neutral web-dist consumed by both the macOS and Android
// shells.  The output is deterministic: no timestamps, sorted file hashes, and
// one aggregate web_dist_sha256 that release manifests can bind.
import { createHash } from "node:crypto";
import { cp, mkdir, readdir, readFile, rm, stat, writeFile } from "node:fs/promises";
import { dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { CONTRACT_VERSION } from "./contract.mjs";

const root = fileURLToPath(new URL("../", import.meta.url));
const source = resolve(process.env.A5_WEB_SOURCE ?? join(root, "workbench/web"));
const output = resolve(process.argv[2] ?? process.env.A5_WEB_DIST ?? join(root, "dist/web-dist"));

const required = ["index.html", "app.js", "i18n.js", "style.css"];

async function walk(directory, prefix = "") {
  const entries = await readdir(directory, { withFileTypes: true });
  const files = [];
  for (const entry of entries.sort((a, b) => a.name.localeCompare(b.name))) {
    if (entry.name === ".DS_Store") continue;
    const path = join(directory, entry.name);
    const key = prefix ? `${prefix}/${entry.name}` : entry.name;
    if (entry.isDirectory()) files.push(...await walk(path, key));
    else if (entry.isFile()) files.push({ path, key });
  }
  return files;
}

for (const name of required) {
  const info = await stat(join(source, name)).catch(() => null);
  if (!info?.isFile()) throw new Error(`web source is missing ${name}: ${source}`);
}

await rm(output, { recursive: true, force: true });
await mkdir(output, { recursive: true });
const files = await walk(source);
const manifestFiles = {};
for (const file of files) {
  const target = join(output, file.key);
  await mkdir(dirname(target), { recursive: true });
  await cp(file.path, target);
  const contents = await readFile(file.path);
  manifestFiles[file.key] = {
    sha256: createHash("sha256").update(contents).digest("hex"),
    bytes: contents.length,
  };
}

const digest = createHash("sha256");
for (const key of Object.keys(manifestFiles).sort()) {
  digest.update(key).update("\0").update(manifestFiles[key].sha256).update("\n");
}
const manifest = {
  contract_version: CONTRACT_VERSION,
  web_dist_sha256: digest.digest("hex"),
  files: manifestFiles,
};
await writeFile(join(output, "manifest.json"), JSON.stringify(manifest, null, 2) + "\n");
// Sanity check: every path in the manifest is relative and inside the output.
for (const key of Object.keys(manifestFiles)) {
  const rel = relative(output, join(output, key));
  if (rel.startsWith("..") || rel.includes(`..${sep}`)) throw new Error(`unsafe web-dist path ${key}`);
}
process.stdout.write(JSON.stringify({
  output,
  contract_version: CONTRACT_VERSION,
  web_dist_sha256: manifest.web_dist_sha256,
  files: Object.keys(manifestFiles).length,
}) + "\n");
