"""Offline guard for the source-build security update and Python support policy."""
from pathlib import Path
import tomllib
import unittest


class SourceBuild(unittest.TestCase):
    def test_patched_backend_and_supported_python(self):
        with Path(__file__).with_name("pyproject.toml").open("rb") as source:
            config = tomllib.load(source)
        requirement, = config["build-system"]["requires"]
        name, version = requirement.split("==")
        self.assertEqual(name, "setuptools")
        # 84.1.0 is the first stable release fixing both build advisories.
        self.assertGreaterEqual(tuple(map(int, version.split("."))), (84, 1, 0))
        self.assertEqual(config["project"]["requires-python"], ">=3.11")
