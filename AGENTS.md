This Blood workspace (`workspace.blood`) keeps libraries in `pkg/` and executable entry points in `cmd/bd/` and `cmd/codemode/`. The CodeMode example host and integration tests are in `examples/host/`.
Run `blood guide` for syntax/laws, `blood guide std` for typed stdlib signatures, and `blood guide list` for all topics.
Run `blood pkg fetch` from the workspace root on a fresh checkout or after `package.lock` changes.
Run `blood check` and `blood test` after edits (both auto-sync disk).

- Before `blood test`, run `blood build cli.main -o codemode-worker` and `blood build host.main` from the workspace root because integration tests launch both binaries.

## Changenote

Use Changenote 0.18.0 or later for every user-facing change, including `bd` and CLI changes. Documentation, tests, and internal refactors that do not affect users need no note.

- Check `.changenote/*.md` first. Update an existing note for the same change; otherwise add one note per independent change from the workspace root:
  `changenote add <slug> --package codemode --bump <patch|minor|major> --message "<user-facing summary>"`
- Choose the SemVer bump based on compatibility. For breaking changes, explain what no longer works and how to migrate.
- Run `changenote status` to verify the release plan and include the note in the same commit as the change. Leave version updates and tagging to the release workflow on `main`.
