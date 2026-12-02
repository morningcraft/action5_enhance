#!/usr/bin/env node
import { createPrivateKey, sign } from "node:crypto";
import { readFile, writeFile } from "node:fs/promises";

const [archive, keyFile, output] = process.argv.slice(2);
if (!archive || !keyFile || !output) throw new Error("Usage: sign-capability.mjs archive.tar.gz private.pem output.sig");
const key = createPrivateKey(await readFile(keyFile));
if (key.asymmetricKeyType !== "ed25519") throw new Error("Expected an Ed25519 signing key");
await writeFile(output, sign(null, await readFile(archive), key), { flag: "wx" });
