# SPDX-License-Identifier: MPL-2.0
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("ci_plan", Path(__file__).parents[1] / "ci-plan.py")
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)


class PlanTests(unittest.TestCase):
    def test_prose_never_starts_product_checks(self):
        result = ci.plan(["README.md", "AGENTS.md", "docs/release-install.md",
                          "docs/server-management.md", "scripts/lab/README.md",
                          "internal/releaseartifact/testdata/README.md"])
        self.assertFalse(result["go"])
        self.assertFalse(result["browsers"])
        self.assertFalse(result["python_tests"])
        self.assertFalse(result["syntax"])

    def test_catalog_copy_does_not_fan_out(self):
        path = "internal/product/locales/rixa.fa.json"
        result = ci.plan([path, "README.md"], copy_catalogs={path})
        self.assertTrue(result["go"])
        self.assertEqual(result["catalogs"], ["./internal/product"])
        self.assertEqual(result["go_changes"], [])
        self.assertEqual(result["browsers"], [])
        self.assertFalse(result["verify"])
        self.assertFalse(result["smoke"])
        self.assertTrue(ci.plan([path])["browsers"])

    def test_catalog_signature_preserves_structure_and_placeholders(self):
        before = '{"locale":"en","messages":{"greeting":{"other":"Hello {Name}"}}}'
        copy = '{"locale":"en","messages":{"greeting":{"other":"Welcome {Name}"}}}'
        self.assertEqual(ci.catalog_signature(before), ci.catalog_signature(copy))
        for changed in (copy.replace("{Name}", "{User}"), copy.replace("greeting", "welcome"),
                        copy.replace("other", "one"), copy.replace('"en"', '"fa"')):
            self.assertNotEqual(ci.catalog_signature(before), ci.catalog_signature(changed))
        with self.assertRaises(ValueError):
            ci.catalog_signature('{"messages":{"greeting":{"other":"a","other":"b"}}}')

    def test_independent_script_checks(self):
        result = ci.plan(["scripts/lab/content-smoke.py"])
        self.assertEqual(result["python_tests"], ["scripts/lab/test_content_smoke.py"])
        self.assertFalse(result["go"])
        self.assertFalse(result["browsers"])
        result = ci.plan(["install.sh"])
        self.assertEqual(result["python_tests"], ["scripts/tests/test_bootstrap_entry.py"])
        self.assertFalse(result["go"])
        self.assertFalse(result["browsers"])

    def test_product_domains(self):
        theme = ci.plan(["internal/product/theme_surface.go"])
        self.assertEqual(theme["browsers"], ["theme"])
        self.assertFalse(theme["transfer"])
        self.assertFalse(theme["upgrade"])
        media = ci.plan(["internal/product/control_media_picker.go"])
        self.assertEqual(media["browsers"], ["media-picker"])
        self.assertFalse(media["resource"])
        remote = ci.plan(["internal/product/external_remote.go"])
        self.assertFalse(remote["browsers"])
        self.assertFalse(remote["transfer"])
        self.assertFalse(remote["upgrade"])
        self.assertFalse(remote["resource"])
        transfer = ci.plan(["internal/product/site_transfer.go"])
        self.assertTrue(transfer["transfer"])
        self.assertFalse(transfer["upgrade"])
        self.assertFalse(transfer["resource"])
        self.assertFalse(transfer["browsers"])

    def test_fixtures_and_dependency_changes(self):
        theme = ci.plan(["scripts/lab/theme-browser.cjs"])
        self.assertEqual(theme["browsers"], ["theme"])
        self.assertFalse(theme["go"])
        self.assertEqual(ci.plan(["internal/product/selected_site_browser_fixture_test.go"])["browsers"],
                         ["control-account", "media-picker"])
        shared = ci.plan(["internal/product/publication_config_test.go"])
        self.assertEqual(set(shared["browsers"]), ci.BROWSERS)
        self.assertTrue(shared["resource"] and shared["upgrade"] and shared["transfer"])
        dep = ci.plan(["go.mod"])
        self.assertTrue(dep["full"])
        self.assertTrue(dep["go"])
        self.assertEqual(set(dep["browsers"]), ci.BROWSERS)
        self.assertFalse(dep["python_tests"])

    def test_release_and_manual_full(self):
        result = ci.plan(["scripts/publish-release.py"])
        self.assertEqual(result["python_tests"], ["scripts/tests/test_publish_release.py"])
        self.assertFalse(result["go"])
        result = ci.plan(["scripts/fetch-verification-helper.sh"])
        self.assertTrue(result["attest"])
        self.assertTrue(result["go"])
        self.assertFalse(result["browsers"])
        result = ci.plan([], full=True)
        self.assertTrue(result["full"] and result["full_scripts"])
        self.assertTrue(result["resource"] and result["transfer"] and result["upgrade"] and result["attest"])
        self.assertEqual(set(result["browsers"]), ci.BROWSERS)

    def test_unknown_inputs_fail_safe(self):
        for path in ("new-runtime/config.json", "internal/newshared/helper.go", ".github/workflows/runtime.yml"):
            with self.subTest(path=path):
                self.assertTrue(ci.plan([path])["full"])


class PackageTests(unittest.TestCase):
    repo = Path("/fixture")
    prefix = "github.com/AChWorks/rixa/"
    graph = [
        ("internal/product", [], []),
        ("internal/releaseartifact", [], []),
        ("internal/serverinstall", ["internal/product", "internal/releaseartifact"], []),
        ("internal/terminal", ["internal/serverinstall"], []),
        ("internal/manageweb", ["internal/serverinstall"], ["internal/releaseartifact"]),
        ("cmd/rixa", ["internal/product", "internal/terminal", "internal/manageweb"], []),
    ]

    def select(self, paths):
        listed = [{"Dir": str(self.repo / name), "ImportPath": self.prefix + name,
                   "Imports": [self.prefix + p for p in imports],
                   "TestImports": [self.prefix + p for p in test_imports]}
                  for name, imports, test_imports in self.graph]
        return [name.removeprefix(self.prefix) for name in
                ci.packages(ci.plan(paths), self.repo, listed)]

    def test_test_only_does_not_fan_out(self):
        self.assertEqual(self.select(["internal/terminal/key_test.go"]), ["internal/terminal"])
        self.assertEqual(self.select(["internal/product/external_remote_unit_test.go"]), ["internal/product"])

    def test_source_changes_propagate_to_importers(self):
        self.assertEqual(self.select(["internal/terminal/key.go"]), ["cmd/rixa", "internal/terminal"])
        self.assertEqual(self.select(["internal/product/external_remote.go"]),
                         ["cmd/rixa", "internal/manageweb", "internal/product", "internal/serverinstall", "internal/terminal"])
        self.assertEqual(self.select(["internal/releaseartifact/verify.go"]),
                         ["cmd/rixa", "internal/manageweb", "internal/releaseartifact",
                          "internal/serverinstall", "internal/terminal"])

    def test_missing_package_and_manifest_fail_safe(self):
        self.assertEqual(len(self.select(["go.sum"])), len(self.graph))
        self.assertEqual(len(self.select(["internal/deleted/pkg.go"])), len(self.graph))


if __name__ == "__main__":
    unittest.main()
