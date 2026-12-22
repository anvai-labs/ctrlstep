"""Verify Cargo's normalized archives before granting publishing access."""

import argparse
import os
import tarfile
import tomllib
from pathlib import Path


def validate(graph, service, package=None, version=None, *, bootstrap=False, binding=None):
    versions = {}
    for manifest, name in [(graph, "ctrlstep-graph"), (service, "ctrlstep")]:
        if manifest["package"]["name"] != name:
            raise ValueError(f"unexpected package in {name} archive")
        versions[name] = manifest["package"]["version"]
    if versions["ctrlstep"] != versions["ctrlstep-graph"]:
        raise ValueError("both crates must use the same version")
    if binding is not None:
        if binding["package"]["version"] != versions["ctrlstep"]:
            raise ValueError("the Python wheel must match both crate versions")
        for name, expected in versions.items():
            if binding["dependencies"][name]["version"] != "=" + expected:
                raise ValueError(f"the Python binding must pin {name} exactly")
    if package is not None and (package not in versions or versions[package] != version):
        raise ValueError("requested package/version does not match the release")
    if bootstrap and (package not in versions or version != "0.0.1"):
        raise ValueError("bootstrap is limited to the initial 0.0.1 uploads")
    if graph["package"].get("build") or any(
        graph.get(key) for key in ("dependencies", "build-dependencies", "dev-dependencies", "target")
    ):
        raise ValueError("ctrlstep-graph must remain dependency-free")
    pin = service.get("dependencies", {}).get("ctrlstep-graph")
    if pin != {"version": "=" + versions["ctrlstep-graph"]}:
        raise ValueError("ctrlstep must pin the exact registry version of ctrlstep-graph")


def archive(directory, manifest):
    pkg = tomllib.loads(Path(manifest).read_text())["package"]
    name = f"{pkg['name']}-{pkg['version']}"
    with tarfile.open(directory / f"{name}.crate", "r:gz") as crate:
        for path in ("LICENSE", "README.md", "src/lib.rs"):
            crate.getmember(f"{name}/{path}")
        return tomllib.load(crate.extractfile(f"{name}/Cargo.toml"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", nargs=2, metavar=("PACKAGE", "VERSION"))
    parser.add_argument("--bootstrap", action="store_true")
    args = parser.parse_args()
    directory = Path(os.environ.get("CARGO_TARGET_DIR", "target")) / "package"
    validate(
        archive(directory, "crates/ctrlstep-graph/Cargo.toml"),
        archive(directory, "Cargo.toml"),
        *(args.release or ()),
        bootstrap=args.bootstrap,
        binding=tomllib.loads(Path("bindings/python/Cargo.toml").read_text()),
    )
