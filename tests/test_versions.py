"""Version consistency checks for the gateway discovery suite."""
import pathlib
import unittest


class VersionConsistencyTest(unittest.TestCase):
    def test_component_versions_match_release(self):
        root = pathlib.Path(__file__).resolve().parents[1]

        with self.subTest("VERSION file"):
            version = (root / "VERSION").read_text(encoding="utf-8").strip()
            self.assertEqual(version, "0.1.0")

        for relative in ("Dockerfile", "tunnel/Dockerfile", "client/Dockerfile"):
            with self.subTest(dockerfile=relative):
                text = (root / relative).read_text(encoding="utf-8")
                self.assertRegex(text, r"(?m)^ARG VERSION=0\.1\.1$")

        with self.subTest("client package version"):
            init = root / "client" / "vindegis_client" / "__init__.py"
            text = init.read_text(encoding="utf-8")
            self.assertRegex(text, r'(?m)^__version__ = "0\.1\.1"$')


if __name__ == "__main__":
    unittest.main()
