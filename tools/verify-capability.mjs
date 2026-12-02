import { createPublicKey, verify } from "node:crypto";
import { readFile } from "node:fs/promises";

const [archive, keyFile, signatureFile] = process.argv.slice(2);
try {
  if (!archive || !keyFile || !signatureFile) throw new Error();
  const [data, pem, signature] = await Promise.all([archive, keyFile, signatureFile].map(path => readFile(path)));
  const key = createPublicKey(pem);
  if (key.asymmetricKeyType !== "ed25519" || signature.length !== 64 || !verify(null, data, key, signature)) throw new Error();
} catch {
  console.error("SDK archive Ed25519 verification failed");
  process.exitCode = 1;
}
