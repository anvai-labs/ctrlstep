# Rust and Python releases

All three packages are Apache-2.0. The graph library owns topology and
in-memory completion barriers. CtrlStep owns persistence, policy, retries
and the HTTP API. A workflow service is optional for graph consumers.

## Before releasing

Use a single version in the graph, service and Python binding manifests
even when only one package changes. Refresh all exact dependency pins,
both Cargo lockfiles and the install examples. CI rejects version drift.
Review the graph API and the normalized package
contents. A release version is permanent.

Run these checks on the clean candidate with stable Rust and Python 3.12+.

```sh
cargo fmt --all --check
cargo clippy --workspace --locked --all-targets -- -D warnings
cargo test --workspace --locked
python3 scripts/test_release.py
cargo package --workspace --locked
python3 scripts/release.py
cargo publish --workspace --locked --registry crates-io --dry-run
```

The CI workflow also exercises the PostgreSQL, browser and emulator
fixtures. The package check reads Cargo's actual archives. It refuses
a graph dependency or build script and requires an exact registry pin.

## Initial publication

[Trusted Publishing](https://crates.io/docs/trusted-publishing) requires
each package to exist first. Restrict the GitHub environment `crates-io`
to the `main` branch. Store a publish-new token scoped to just the two exact
crate names in its environment secret `CTRLSTEP_BOOTSTRAP_TOKEN`. Keep
the value out of workflow inputs, project files, logs and command lines.

Run **Publish crate** from main with **bootstrap** selected and version
`0.0.1`, first for `ctrlstep-graph`, then for `ctrlstep` after verifying
the graph archive in the registry. Each dispatch tests its commit and
dry-runs the selected package before the credential is available. The
bootstrap job has no OIDC permission and cannot publish later versions.
After both packages exist, configure the trusted publishers below and
delete the environment secret. A failed trusted release cannot fall back
to the bootstrap job.

After an interrupted upload check the registry version, owners and
archive checksum before resuming. Never replay an ambiguous submission.
Verify both exact versions from an empty external Cargo project without
path overrides. Remove the local bootstrap credential after use.

## Subsequent releases

Restrict the GitHub environment `crates-io` to deployments from the
`main` branch. On **each** crate configure a GitHub trusted publisher
with repository `anvai-labs/ctrlstep`, workflow filename `release.yml`
and environment `crates-io`. Leave **bootstrap** unchecked. The trusted job uses only short-lived
credentials and does not read an environment secret.

Run **Publish crate** on main with the package name and exact version.
Publish the graph first. Wait for the index before
releasing the service. The workflow reruns CI, validates the selected
version and performs a package-specific dry run. Only the final job can
obtain a short-lived token. It checks out the same revision and skips
rebuilding with publishing access. Check the resulting registry archive
and consumer build before changing downstream pins.

## Python release

The distribution version comes from `bindings/python/Cargo.toml` and
matches the two Rust crates. Build both API levels from the same
checkout. The nested Cargo workspace isolates Python build dependencies.
Ship wheels only until a source archive can build without sibling paths.

On the reviewed main commit, check the Python wheel CI on Linux x86-64,
macOS arm64 and Windows x86-64. Each target installs the CPython 3.12+
stable ABI wheel into an empty environment. Test Python 3.12 and 3.15
with the same Linux wheel, 3.13 on macOS and 3.14 on Windows. Linux
also exercises the service and a worker against PostgreSQL. The SDK
targets standard CPython builds. Free-threaded wheels are outside this
matrix.

Configure PyPI trusted publishing for `ctrlstep` with repository
`anvai-labs/ctrlstep`, workflow `pypi.yml` and environment `pypi`. Restrict
that environment to main. After both crates are verified, dispatch the exact
Python version from main. For the first release use

```sh
gh workflow run pypi.yml -R anvai-labs/ctrlstep --ref main -f version=0.0.3
```

Only the publish job gets OIDC permission. It collects all three tested
wheels after Rust and Python checks pass. Verify the public file hashes
against those artifacts and run the installed-wheel tests from PyPI.
Inspect any partial publication before retrying. Never reuse a filename.
