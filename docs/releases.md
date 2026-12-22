# Crates.io releases

Both packages are Apache-2.0. The graph library owns topology and
in-memory completion barriers. CtrlStep owns persistence, policy, retries
and the HTTP API. A workflow service is optional for graph consumers.

## Before releasing

Choose the next version independently in each changed package. When
changing the graph version, update CtrlStep's exact registry pin and
refresh Cargo.lock. Review the graph API and the normalized package
contents. A release version is permanent.

Run these checks on the clean candidate with stable Rust and Python 3.11+.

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
each package to exist first. From the verified main commit use a verified
owner account with a publish-new token restricted to the two exact
package names. Use Cargo's credential provider. Keep secrets out of
commands, logs, project files and workflow inputs.

```sh
cargo publish --registry crates-io --locked -p ctrlstep-graph
# Wait for registry visibility and verify the graph archive before continuing.
cargo publish --registry crates-io --locked -p ctrlstep --dry-run
cargo publish --registry crates-io --locked -p ctrlstep
```

After an interrupted upload check the registry version, owners and
archive checksum before resuming. Never replay an ambiguous submission.
Verify both exact versions from an empty external Cargo project without
path overrides. Remove the local bootstrap credential after use.

## Subsequent releases

Restrict the GitHub environment `crates-io` to deployments from the
`main` branch. On **each** crate configure a GitHub trusted publisher
with repository `anvai-labs/ctrlstep`, workflow filename `release.yml`
and environment `crates-io`. No registry token belongs in Actions secrets.

Run **Publish crate** on main with the package name and exact version.
Publish the graph first when its pin changes. Wait for the index before
releasing the service. The workflow reruns CI, validates the selected
version and performs a package-specific dry run. Only the final job can
obtain a short-lived token. It checks out the same revision and skips
rebuilding with publishing access. Check the resulting registry archive
and consumer build before changing downstream pins.
