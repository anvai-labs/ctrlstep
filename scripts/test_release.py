import subprocess
import unittest
from pathlib import Path

from release import validate


class ConsumerContract(unittest.TestCase):
    def test_server_dependencies_stay_out_of_clients(self):
        for args in (["-p", "ctrlstep", "--no-default-features"],
                     ["--manifest-path", "bindings/python/Cargo.toml"]):
            with self.subTest(consumer=args):
                tree = subprocess.check_output(
                    ["cargo", "tree", "--locked", "--edges", "normal,build",
                     "--prefix", "none", "--target", "all", *args],
                    cwd=Path(__file__).resolve().parents[1], text=True,
                )
                packages = {line.split()[0] for line in tree.splitlines() if line}
                self.assertIn("ctrlstep-graph", packages)
                self.assertFalse({p for p in packages if p == "axum" or p.startswith("sqlx")})


class ReleaseContract(unittest.TestCase):
    def setUp(self):
        self.graph = {"package": {"name": "ctrlstep-graph", "version": "0.0.1"}}
        self.service = {
            "package": {"name": "ctrlstep", "version": "0.0.1"},
            "dependencies": {"ctrlstep-graph": {"version": "=0.0.1"}},
        }

    def test_shared_version(self):
        validate(self.graph, self.service, "ctrlstep", "0.0.1")
        validate(self.graph, self.service, "ctrlstep-graph", "0.0.1")

    def test_release_train_drift(self):
        binding = {
            "package": {"version": "0.0.1"},
            "dependencies": {name: {"version": "=0.0.1"} for name in ("ctrlstep", "ctrlstep-graph")},
        }
        validate(self.graph, self.service, binding=binding)
        for item in (self.service["package"], binding["package"], *binding["dependencies"].values()):
            previous = item["version"]
            item["version"] = previous.replace("0.0.1", "0.0.2")
            with self.assertRaises(ValueError):
                validate(self.graph, self.service, binding=binding)
            item["version"] = previous

    def test_refuse_unknown_package_or_version(self):
        for name, version in [("new", "0.0.1"), ("ctrlstep", "0.0.2"), ("ctrlstep-graph", "")]:
            with self.subTest(name=name, version=version), self.assertRaises(ValueError):
                validate(self.graph, self.service, name, version)

    def test_bootstrap_only_for_initial_release(self):
        validate(self.graph, self.service, "ctrlstep-graph", "0.0.1", bootstrap=True)
        with self.assertRaises(ValueError):
            validate(self.graph, self.service, "ctrlstep", "0.0.2", bootstrap=True)
        with self.assertRaises(ValueError):
            validate(self.graph, self.service, bootstrap=True)

    def test_reject_dependency_or_build_script(self):
        for section in ("dependencies", "build-dependencies", "dev-dependencies", "target"):
            graph = dict(self.graph, **{section: {"unwanted": "1"}})
            with self.subTest(section=section), self.assertRaises(ValueError):
                validate(graph, self.service)
        self.graph["package"]["build"] = "build.rs"
        with self.assertRaises(ValueError):
            validate(self.graph, self.service)

    def test_refuse_nonexact_or_unresolved_pin(self):
        pin = self.service["dependencies"]["ctrlstep-graph"]
        for version in ("0.0.1", "=0.0.2"):
            pin["version"] = version
            with self.assertRaises(ValueError):
                validate(self.graph, self.service)
        pin.update(version="=0.0.1", path="../graph")
        with self.assertRaises(ValueError):
            validate(self.graph, self.service)


if __name__ == "__main__":
    unittest.main()
