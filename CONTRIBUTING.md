# Contributing

Open an issue before a large change, and before any change to the contract in
[`spec/SPEC.md`](spec/SPEC.md).

## Setup and checks

You need [uv](https://docs.astral.sh/uv/) and Python 3.11 or later.

```sh
./scripts/verify.sh
```

This installs the workspace and runs ruff, mypy and the tests, plus gitleaks if you have
it. Run it before opening a pull request. Add tests for behaviour you change, and ask in
an issue before adding a dependency.

Only contribute work you have the right to license under Apache-2.0. Don't include
proprietary code, credentials or internal names.

## Releasing (maintainers)

1. Set the version in the package's `pyproject.toml`, run `uv lock`, and update
   [`CHANGELOG.md`](CHANGELOG.md). If core's minor version changes, update the adapters'
   `sealedplan` range too.
2. Merge to `main`, then run the `release` workflow on `main` and choose the package.
   Release `sealedplan` before any adapter that needs the new version.
3. Approve the `pypi-<package>` deployment. PyPI never accepts the same file twice, so a
   mistake needs a new version.
