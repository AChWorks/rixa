# SPDX-License-Identifier: MPL-2.0
import importlib.util
import json
import os
import subprocess
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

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
        self.assertEqual(result["python_tests"], [
            "scripts/lab/test_bootstrap_proof.py", "scripts/lab/test_content_smoke.py",
            "scripts/lab/test_update_interrupt.py", "scripts/lab/test_update_smoke.py"])
        self.assertFalse(result["go"])
        self.assertFalse(result["browsers"])
        result = ci.plan(["install.sh"])
        self.assertEqual(result["python_tests"], ["scripts/tests/test_bootstrap_entry.py"])
        self.assertFalse(result["go"])
        self.assertFalse(result["browsers"])

    def test_transitive_lab_dependencies(self):
        result = ci.plan(["scripts/lab/debian-guest.py"])
        self.assertEqual(result["python_tests"], [
            "scripts/lab/test_bootstrap_cloud_guest.py",
            "scripts/lab/test_bootstrap_cloud_inspection.py", "scripts/lab/test_debian_guest.py"])
        self.assertFalse(result["go"])
        self.assertEqual(ci.plan(["scripts/lab/update-smoke.py"])["python_tests"],
                         ["scripts/lab/test_update_interrupt.py", "scripts/lab/test_update_smoke.py"])
        self.assertEqual(ci.plan(["scripts/lab/localization-third.json"])["browsers"], ["media-picker"])
        self.assertFalse(ci.plan(["scripts/lab/selected-site-browser.js"])["browsers"])
        self.assertEqual(set(ci.plan(["scripts/lab/run-browser.sh"])["browsers"]), ci.BROWSERS)
        self.assertTrue(ci.plan(["scripts/lab/new-helper.py"])["full"])

    def test_packaging_does_not_trigger_unrelated_checks(self):
        for path in ("scripts/package-release.sh", "scripts/verify-release.sh",
                     "scripts/package-guides.py", ".env.example", "config/rixa.example.json", "LICENSE"):
            with self.subTest(path=path):
                result = ci.plan([path])
                self.assertTrue(result["package"] and result["go"])
                self.assertFalse(result["go_changes"] or result["browsers"] or result["verify"] or result["smoke"])
        guide = ci.plan(["docs/release-install.md"])
        self.assertTrue(guide["guides"])
        self.assertFalse(guide["go"] or guide["package"])
        self.assertTrue(ci.plan(["go.mod"])["package"])
        self.assertTrue(ci.plan([".github/workflows/release.yml"])["package"])

    def test_mixed_copy_comment_and_functional_change(self):
        locale = "internal/product/locales/rixa.fa.json"
        comment = "internal/product/control_module.go"
        function = "internal/terminal/key.go"
        result = ci.plan([locale, comment, function, "README.md"],
                         copy_catalogs={locale}, comments={comment})
        self.assertEqual(result["catalogs"], ["./internal/product"])
        self.assertEqual(result["go_changes"], [function])
        self.assertFalse(result["browsers"] or result["transfer"] or result["upgrade"])
        self.assertFalse(ci.plan([comment], comments={comment})["go"])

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
        for shared in ("preflight.go", "resource_profile.go"):
            affected = ci.plan(["internal/product/" + shared])
            self.assertEqual(set(affected["browsers"]), ci.BROWSERS)
            self.assertTrue(affected["resource"] and affected["transfer"] and affected["upgrade"])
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


class SemanticClassificationTests(unittest.TestCase):
    def test_native_go_lexer_does_not_confuse_comments_and_code(self):
        root = Path(__file__).resolve().parents[2]
        base = 'package p\n// Old documentation\nfunc F() string { return "hello" }\n'
        pairs = [
            {"Path": "comment", "Before": base, "After": base.replace("Old documentation", "New documentation")},
            {"Path": "inline", "Before": base, "After": base.replace('return "hello" }', 'return "hello" } // note')},
            {"Path": "raw", "Before": 'package p\nvar s = `// old`\n',
             "After": 'package p\nvar s = `// changed`\n'},
            {"Path": "directive", "Before": '//go:build linux\n\n' + base,
             "After": '//go:build windows\n\n' + base},
            {"Path": "generate", "Before": '//go:generate echo A\n' + base,
             "After": '//go:generate echo B\n' + base},
            {"Path": "embed", "Before": base + '//go:embed one\nvar x string\n',
             "After": base + '//go:embed two\nvar x string\n'},
            {"Path": "example", "Before": 'package p\nfunc Example() { // Output: old\n}\n',
             "After": 'package p\nfunc Example() { // Output: new\n}\n'},
            {"Path": "cgo", "Before": 'package p\n/* int x; */\nimport "C"\n',
             "After": 'package p\n/* int y; */\nimport "C"\n'},
            {"Path": "semicolon", "Before": 'package p\nfunc F() { f() /* note */; g() }\n',
             "After": 'package p\nfunc F() { f() /* note\n */; g() }\n'},
            {"Path": "malformed", "Before": base, "After": base + '/* unclosed'},
        ]
        env = dict(os.environ, GOTOOLCHAIN="local", GO111MODULE="off", GOWORK="off")
        result = subprocess.check_output(["go", "run", str(root / "scripts/ci/go-comments.go")],
                                         input=json.dumps(pairs), text=True, env=env)
        self.assertEqual(set(json.loads(result)), {"comment", "inline"})

    def test_actual_git_diff_preserves_unrelated_copy_and_real_code(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def git(*args):
                return subprocess.check_output(["git", "-C", temp, *args], text=True).strip()
            git("init", "-q")
            git("config", "user.name", "CI fixture")
            git("config", "user.email", "ci@example.invalid")
            paths = ["internal/product/locales/rixa.en.json", "internal/product/comment.go",
                     "internal/terminal/changed.go", "internal/product/raw.go"]
            before = ['{"messages":{"title":{"other":"Old"}}}',
                      'package product\n// Old documentation\nvar Value = 1\n',
                      'package terminal\nvar Value = 1\n',
                      'package product\nvar Text = `// old`\n']
            after = [before[0].replace("Old", "New"), before[1].replace("Old", "New"),
                     before[2].replace("1", "2"), before[3].replace("old", "new")]
            for path, value in zip(paths, before):
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(value)
            git("add", ".")
            git("commit", "-qm", "base")
            base = git("rev-parse", "HEAD")
            for path, value in zip(paths, after):
                (root / path).write_text(value)
            # Actual revision reads, but use the real standalone classifier in
            # the repository rather than copy tooling into the fixture repo.
            native = Path(__file__).resolve().parents[2] / "scripts/ci/go-comments.go"
            (root / "scripts/ci").mkdir(parents=True)
            (root / "scripts/ci/go-comments.go").write_bytes(native.read_bytes())
            old = Path.cwd()
            try:
                os.chdir(root)
                catalogs = ci.text_only_catalogs(paths, base)
                comments = ci.comment_only_go(paths, base)
                self.assertEqual(catalogs, {paths[0]})
                self.assertEqual(comments, {paths[1]})
                result = ci.plan(paths, copy_catalogs=catalogs, comments=comments)
                self.assertEqual(result["go_changes"], sorted(paths[2:]))
            finally:
                os.chdir(old)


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
