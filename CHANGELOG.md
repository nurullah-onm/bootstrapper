# Changelog

## 0.2.0
- Breaking: rollback now requires `--force` and validates snapshot hashes.
- Added module registry with deterministic apply/rollback ordering.
- Added manifest versioning, file hashes, and rollback report output.
- Added doctor command and stronger SSH client retries/timeouts.
- Added config validations and new connection options (sudo password, command timeout).

## 0.1.0
- Initial release with core modules, CLI, tests, and docs.
- Added full snapshot-backed rollback with safe ordering and manifest.
