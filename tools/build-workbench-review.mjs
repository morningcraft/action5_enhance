import { generateKeyPairSync, sign } from "node:crypto";
import { execFileSync } from "node:child_process";
import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const repo = fileURLToPath(new URL("../", import.meta.url));
const built = resolve(process.argv[2] ?? join(repo, "dist/workbench-acceptance"));
const output = resolve(process.argv[3] ?? join(repo, "dist/workbench-review"));
const workbench = join(output, "Action5-Workbench");
const imports = join(output, "Optional-capabilities");
const label = process.argv[4] ?? "M3";
if (!/^[A-Za-z0-9-]+$/.test(label)) throw new Error("Invalid review label");
const bundles = join(workbench, "dist/workbench-acceptance");
await mkdir(bundles, { recursive: true });
await mkdir(imports, { recursive: true });

for (const name of [
  "workbench/local-server.mjs", "workbench/storage_gate.py", "workbench/package_bridge.py", "workbench/device_host.py",
  "workbench/web/app.js", "workbench/web/index.html", "workbench/web/style.css",
  "workbench/Start.command", "workbench/Start-Offline.command", "workbench/QUICKSTART.md",
  "foundation/host/camera_lifecycle.py", "foundation/host/device_services.py",
  "foundation/host/file_transaction.py", "foundation/host/lifecycle.py", "foundation/host/packages.py",
  "foundation/host/workbench_device.py", "foundation/runtime/profile.json",
  "foundation/sdk/a5_sdk.py", "foundation/sdk/native_device.py",
  "foundation/runtime/capability_manifest.py", "foundation/runtime/capability_crypto.py",
  "foundation/runtime/capability_slots.py", "foundation/runtime/capability_worker.py",
  "foundation/runtime/capability_broker.py", "foundation/runtime/capability_service.py",
  "tools/lifecycle.py", "tools/adb_transport.py", "LICENSES/GPL-3.0-or-later.txt",
  "LICENSES/CC-BY-SA-4.0.txt", "NOTICE.md",
]) {
  const target = join(workbench, name);
  await mkdir(dirname(target), { recursive: true });
  await copyFile(join(repo, name), target);
}
const buildInfo = JSON.parse(await readFile(join(built, "build.json"), "utf8"));
const defaults = {};
const key = generateKeyPairSync("ed25519");
const publicPem = key.publicKey.export({ type: "spki", format: "pem" });
await writeFile(join(workbench, "workbench/review-public.pem"), publicPem);
await writeFile(join(imports, "review-public.pem"), publicPem);
for (const [name, sha] of Object.entries(buildInfo.artifacts)) {
  const source = join(built, name);
  if (name.startsWith("a5-foundation-") || name.startsWith("a5CLI-")) {
    defaults[name] = sha;
    await copyFile(source, join(bundles, name));
  } else if (name.startsWith("a5-photo-enhance-") || name.startsWith("a5-devtools-ui-")) {
    await copyFile(source, join(imports, name));
    await writeFile(join(imports, name + ".sig"), sign(null, await readFile(source), key.privateKey));
  }
}
await writeFile(join(bundles, "build.json"), JSON.stringify({ ...buildInfo, artifacts: defaults }, null, 2) + "\n");
function archiveDirectory(directory, outputName) {
  const zip = join(output, outputName);
  execFileSync("python3", ["-B", "-c",
    "from pathlib import Path; import sys,zipfile; root=Path(sys.argv[1]); " +
    "z=zipfile.ZipFile(sys.argv[2],'w',zipfile.ZIP_DEFLATED); " +
    "[z.write(p,p.relative_to(root.parent)) for p in sorted(root.rglob('*')) if p.is_file()]; z.close()",
    directory, zip]);
  return zip;
}
console.log(archiveDirectory(workbench, `Action5-Workbench-${label}-local.zip`));
console.log(archiveDirectory(imports, `Optional-capabilities-${label}-local.zip`));
