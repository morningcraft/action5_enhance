# Contributing

Thanks for helping. This project touches boot partitions and root-level camera
code, so changes need tests and an explicit failure path.

## Ground rules

- Keep proprietary vendor materials out of commits: firmware, loaders, ABL
  images, user data, private keys.
- Do not weaken fail-closed checks for EDL writes, package verification or
  rollback.
- Keep the shared `/api` contract and `workbench/web` platform-neutral unless a
  platform capability is explicitly disabled.
- Add tests for new host-side logic. Device-only changes should include a
  reproducible manual verification note.

## Checks before a pull request

```sh
PYTHONPATH=tests python3 -m unittest discover -s tests -p 'test_prep*.py'
node --test tests/workbench_prep_http.test.mjs tests/workbench_prep_process.test.mjs
node tests/test_contract.mjs
node workbench/build-web-dist.mjs
node tests/test_web_dist.mjs
```

For Android changes, also run `./workbench/android/build.sh` with a local SDK.

## License

By contributing, you agree that code contributions are licensed under
GPL-3.0-or-later and documentation under CC BY-SA 4.0.
