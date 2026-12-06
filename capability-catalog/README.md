# Capability catalog mirror

`v1/catalog.json` is the signed raw fallback for the 0.5.x online catalog.
The primary source is the release asset:

```text
https://github.com/morningcraft/action5_enhance/releases/latest/download/catalog.json
```

Both files must be byte-identical to the release assets; verify with:

```sh
node tools/verify-capability.mjs capability-catalog/v1/catalog.json \
  workbench/capability-release-public.pem capability-catalog/v1/catalog.json.sig
```

The catalog intentionally lists only the online-importable optional packages
(`photo-enhance`, `devtools-ui`). Foundation and a5CLI are bundled defaults and
are not imported through this catalog.
