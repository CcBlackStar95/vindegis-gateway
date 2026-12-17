"""Version consistency checks for the gateway discovery suite."""
import pathlib
import re
import unittest


class VersionConsistencyTest(unittest.TestCase):
    def test_component_versions_match_release(self):
        root = pathlib.Path(__file__).resolve().parents[1]

        with self.subTest("VERSION file"):
            version = (root / "VERSION").read_text(encoding="utf-8").strip()
            self.assertRegex(version, r"^\d+\.\d+\.\d+$")

        expected = re.escape(version)
        for relative in ("Dockerfile", "tunnel/Dockerfile", "client/Dockerfile"):
            with self.subTest(dockerfile=relative):
                text = (root / relative).read_text(encoding="utf-8")
                self.assertRegex(text, rf"(?m)^ARG VERSION={expected}$")

        with self.subTest("client package version"):
            init = root / "client" / "vindegis_client" / "__init__.py"
            text = init.read_text(encoding="utf-8")
            self.assertRegex(text, rf'(?m)^__version__ = "{expected}"$')


if __name__ == "__main__":
    unittest.main()
