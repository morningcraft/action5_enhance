# Security

## Reporting

Please report security issues privately through GitHub Security Advisories for
this repository. Do not open a public issue for an exploitable problem.

## Threat model

- Capability packages are executed **as root** on the camera. A malicious
  package can modify the camera, read local data, or make it unbootable.
- The EDL/unlock path writes boot partitions and requires a deep-flash cable.
  Interruptions, wrong coordinates or an incompatible firmware can brick the
  device.
- This project is not a sandbox. Only install packages whose source and build
  you trust.

## Do not commit

- Vendor firmware images, ABL images or Firehose loaders.
- User data, device backups or serial numbers.
- Signing private keys or credentials.
- Local absolute paths that identify a person or machine.

## Release integrity

Release artifacts are built from tagged source and should be verified against
the published SHA-256 and package signatures. A capability package signature
proves provenance and integrity; it does not make an untrusted package safe.
