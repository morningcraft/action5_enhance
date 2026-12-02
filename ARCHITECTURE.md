# Architecture

```text
                    shared responsive web UI
                 workbench/web + contract.json
                              |
          +-------------------+-------------------+
          |                                       |
  macOS host (Node/Python)              Android host (Kotlin)
  local loopback server                 WebView + loopback server
  USB/PyUSB, EDL, ADB                  USB Host, EDL, ADB
          |                                       |
          +-------------------+-------------------+
                              |
                    camera-side capability runtime
                  Foundation + a5CLI + photo-enhance + devtools-ui
```

- `workbench/web` is platform-neutral and talks to `/api`.
- The macOS host keeps the Node local server and Python preparation/EDL
  backend; the Android host implements the same contract in Kotlin.
- Capability packages are archived, signed for public distribution and
  installed through the package lifecycle; they execute on the camera as root.
- EDL preparation/restore is local-only and requires a user-supplied Firehose
  loader.

See `knowledge/ARCHITECTURE.md` for the camera-side pipeline notes.
