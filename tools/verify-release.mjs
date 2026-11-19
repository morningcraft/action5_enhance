import { createPublicKey, verify } from "node:crypto";
import { readFile } from "node:fs/promises";
const [manifest, publicFile, signatureFile] = process.argv.slice(2);
try {
  const [raw, pem, sig] = await Promise.all([manifest, publicFile, signatureFile].map(file => readFile(file)));
  const key=createPublicKey(pem);
  if (key.asymmetricKeyType!=="ed25519" || sig.length!==64 || !verify(null,raw,key,sig)) throw Error();
} catch {
  console.error("Release manifest signature verification failed");
  process.exitCode=1;
}
