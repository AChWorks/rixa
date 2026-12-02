#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Select affected checks from the effective PR diff; unknown inputs run full checks."""
import argparse
import difflib
import json
import os
import re
from pathlib import Path, PurePosixPath
import subprocess

BROWSERS = {"control-account", "media-picker", "theme"}
# These lab scripts use explicit file-based imports, not package imports.
# Include the actual reverse-import closure for their seven unit suites.
LAB_TESTS = {
    "bootstrap-cloud-guest.py": ("test_bootstrap_cloud_guest.py", "test_bootstrap_cloud_inspection.py"),
    "bootstrap-cloud-inspect.py": ("test_bootstrap_cloud_inspection.py",),
    "bootstrap-cloud-verify.py": ("test_bootstrap_cloud_inspection.py",),
    "bootstrap-proof.py": ("test_bootstrap_proof.py",),
    "content-smoke.py": ("test_content_smoke.py", "test_bootstrap_proof.py",
                         "test_update_smoke.py", "test_update_interrupt.py"),
    "debian-guest.py": ("test_debian_guest.py", "test_bootstrap_cloud_guest.py",
                        "test_bootstrap_cloud_inspection.py"),
    "update-interrupt.py": ("test_update_interrupt.py",),
    "update-smoke.py": ("test_update_smoke.py", "test_update_interrupt.py"),
}
MANUAL_LAB = {
    "localization-browser.js", "manage-web-browser.js",
    "selected-publication-browser.js", "selected-site-browser.js",
    "update-browser.js", "provision-postgres.sh",
}
# Shared test helpers actually used by the external browser and observation fixtures.
SHARED_FIXTURES = {
    "runtime_integration_test.go", "test_certificate_test.go",
    "retained_upgrade_integration_test.go", "localization_browser_fixture_test.go",
    "publication_config_test.go", "config_test.go",
}
# Private subsystems that do not serve the three automated browser journeys.
NON_BROWSER_PRODUCT = {
    "bootstrap_operation.go", "editorial_inspection.go", "external_remote.go",
    "site_transfer.go",
    "site_transfer_archive.go", "version.go",
}


# Only existing, text-only edits to the embedded catalogs take the fast path.
# Changes to schema, locale, domain, keys, plural forms or interpolation
# contracts still use ordinary affected-package and browser qualification.
CATALOG_PACKAGES = {
    "internal/product/locales/rixa.en.json": "./internal/product",
    "internal/product/locales/rixa.fa.json": "./internal/product",
    "internal/manageweb/locales/en.json": "./internal/manageweb",
    "internal/manageweb/locales/fa.json": "./internal/manageweb",
}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def catalog_signature(raw):
    data = json.loads(raw, object_pairs_hook=unique_object)
    messages = data.pop("messages")
    if not isinstance(messages, dict):
        raise ValueError("invalid messages")
    forms = {}
    for key, variants in messages.items():
        if not isinstance(variants, dict) or not all(isinstance(v, str) for v in variants.values()):
            raise ValueError("invalid message forms")
        # Conservative comparison: changed brace tokens are not plain copy.
        # The actual Go catalog loader still validates the chosen catalog.
        forms[key] = {form: sorted(re.findall(r"\{[^{}]*\}|[{}]", value))
                      for form, value in variants.items()}
    return data, forms


def prose(path):
    # Explicit documentation surfaces, not arbitrary assets in Go packages.
    return (path in {"README.md", "AGENTS.md", "CONTRIBUTING.md", ".gitignore",
                     "internal/releaseartifact/testdata/README.md"}
            or (path.startswith(("docs/", "scripts/lab/")) and path.endswith(".md")))


def revisions(path, base):
    if Path(path).is_symlink():
        raise ValueError("not a regular source file")
    before = subprocess.check_output(["git", "show", f"{base}:{path}"], stderr=subprocess.DEVNULL)
    return before, Path(path).read_bytes()


def text_only_catalogs(paths, base):
    result = set()
    for path in set(paths).intersection(CATALOG_PACKAGES):
        try:
            before, after = revisions(path, base)
            if catalog_signature(before) == catalog_signature(after):
                result.add(path)
        except (OSError, subprocess.CalledProcessError, ValueError, TypeError, KeyError, AttributeError):
            pass
    return result


def comment_only_go(paths, base):
    # Avoid starting even the standard-library lexer for ordinary code changes.
    # It is the lexer, not this inexpensive prefilter, that decides equivalence.
    pairs = []
    for path in paths:
        if not path.startswith(("internal/", "cmd/")) or not path.endswith(".go"):
            continue
        try:
            before, after = (raw.decode("utf-8") for raw in revisions(path, base))
            old, new = before.splitlines(), after.splitlines()
            changed = []
            for tag, a, b, c, d in difflib.SequenceMatcher(None, old, new).get_opcodes():
                if tag != "equal":
                    changed.extend(old[a:b])
                    changed.extend(new[c:d])
            if all(not line.strip() or "//" in line or "/*" in line or "*/" in line
                   or line.lstrip().startswith("*") for line in changed):
                pairs.append({"Path": path, "Before": before, "After": after})
        except (OSError, subprocess.CalledProcessError, ValueError):
            continue
    if not pairs:
        return set()
    # Existing runner Go only: no project toolchain download, module resolution,
    # external dependencies or product compilation. Unavailable lexer => normal CI.
    try:
        env = dict(os.environ, GOTOOLCHAIN="local", GO111MODULE="off", GOWORK="off")
        result = subprocess.check_output(["go", "run", "scripts/ci/go-comments.go"],
                                         input=json.dumps(pairs), text=True, env=env)
        return set(json.loads(result))
    except (OSError, ValueError, subprocess.CalledProcessError):
        print("Comment equivalence unavailable; selecting ordinary affected checks", flush=True)
        return set()


def plan(paths, full=False, copy_catalogs=(), comments=()):
    go_paths, browsers, python_tests, syntax = set(), set(), set(), set()
    catalog_packages = set()
    full_go = False
    full_scripts = False
    resource = transfer = upgrade = attest = benchmark = verify = tidy = smoke = package = False
    guides = any(p in {"docs/release-install.md", "docs/release-verification.md",
                       "docs/server-management.md", "scripts/package-guides.py"} for p in paths)
    for path in paths:
        p = PurePosixPath(path)
        name = p.name
        # Markdown is not embedded or executed by the current Go application.
        # Packaged operator guides use the same lightweight renderer below.
        if prose(path) or path in comments:
            continue
        if path in copy_catalogs:
            catalog_packages.add(CATALOG_PACKAGES[path])
            continue
        if path in {"scripts/ci-plan.py", "scripts/ci/go-comments.go", ".github/workflows/runtime.yml"}:
            full = True
            continue
        if path in {"go.mod", "go.sum"}:
            full_go = True
            package = True
            browsers.update(BROWSERS)
            resource = transfer = upgrade = attest = benchmark = verify = tidy = smoke = True
            continue
        if path == "achworks.yaml" or path == "scripts/verify-dependencies.sh":
            verify = package = True
            if p.suffix == ".sh":
                syntax.add(path)
            continue
        if path == ".github/workflows/release.yml":
            attest = package = True
            python_tests.add("scripts/tests/test_publish_release.py")
            continue
        if path in {"scripts/fetch-upgrade-baseline.sh", "scripts/fetch-verification-helper.sh"}:
            syntax.add(path)
            upgrade |= name == "fetch-upgrade-baseline.sh"
            attest |= name == "fetch-verification-helper.sh"
            continue
        if path == "install.sh":
            syntax.add(path)
            python_tests.add("scripts/tests/test_bootstrap_entry.py")
            continue
        if path == "scripts/publish-release.py":
            python_tests.add("scripts/tests/test_publish_release.py")
            continue
        if path.startswith("scripts/tests/") and name.startswith("test_") and p.suffix == ".py":
            python_tests.add(path)
            continue
        if path.startswith("scripts/lab/"):
            if name in LAB_TESTS:
                python_tests.update("scripts/lab/" + test for test in LAB_TESTS[name])
            elif name.startswith("test_") and p.suffix == ".py":
                python_tests.add(path)
            elif name == "run-browser.sh":
                browsers.update(BROWSERS)
            elif name == "control-account-browser.cjs":
                browsers.add("control-account")
            elif name in {"media-picker-browser.cjs", "localization-third.json"}:
                browsers.add("media-picker")
            elif name == "theme-browser.cjs":
                browsers.add("theme")
            elif name not in MANUAL_LAB:
                full = True
            if p.suffix in {".sh", ".js", ".cjs", ".py", ".json"}:
                syntax.add(path)
                continue
            full = True
            continue
        if path in {"scripts/package-release.sh", "scripts/verify-release.sh", "scripts/package-guides.py"}:
            syntax.add(path)
            package = True
            continue
        if path in {"LICENSE", ".env.example", "config/rixa.example.json"}:
            if p.suffix == ".json":
                syntax.add(path)
            package = True
            continue
        if path.startswith(("cmd/", "internal/")):
            if not path.startswith(("cmd/rixa/", "internal/product/", "internal/manageweb/",
                                    "internal/serverinstall/", "internal/terminal/",
                                    "internal/releaseartifact/", "internal/releasepackage/")):
                full = True
            go_paths.add(path)
            smoke |= not (name.endswith("_test.go") or path.startswith("internal/releaseartifact/testdata/"))
            tidy |= p.suffix == ".go"
            package |= (path.startswith("internal/releasepackage/") and not name.endswith("_test.go")
                        or path in {"internal/product/version.go", "internal/product/components.go"})
            if path.startswith("internal/releaseartifact/"):
                attest |= not name.endswith("_test.go") or name == "genuine_integration_test.go"
            if (path.startswith("cmd/rixa/") and not name.endswith("_test.go")
                    and name not in {"artifact.go", "bootstrap.go", "manage.go", "manage_add_site.go",
                                     "manage_postgres.go", "manage_update.go", "manage_web.go"}):
                smoke = True
                # The browser drivers execute the real command; all share CLI setup.
                browsers.update(BROWSERS)
                upgrade = True
            if path.startswith("internal/product/"):
                if name.endswith("_test.go"):
                    if name in SHARED_FIXTURES:
                        browsers.update(BROWSERS)
                        resource = transfer = upgrade = True
                    if name == "control_account_browser_fixture_test.go":
                        browsers.add("control-account")
                    if name == "selected_site_browser_fixture_test.go":
                        browsers.update(("media-picker", "control-account"))
                    if name == "selected_publication_journal_test.go":
                        browsers.add("media-picker")
                    if name in {"retained_restore_integration_test.go", "publication_integration_test.go",
                                "editorial_migration_integration_test.go"}:
                        upgrade = True
                    if name == "theme_browser_fixture_test.go":
                        browsers.add("theme")
                    resource |= name in {"resource_profile_integration_test.go", "editorial_surface_test.go"}
                    transfer |= name == "site_transfer_integration_test.go"
                    benchmark |= name == "publication_benchmark_test.go"
                else:
                    # Package-wide Go regression is still required for this shared
                    # package; the expensive external proofs follow their domain.
                    if name.startswith("theme_"):
                        browsers.add("theme")
                    elif name in {"control_media_picker.go", "control_editorial.go", "draft_client.go", "draft_surface.go"}:
                        browsers.add("media-picker")
                    elif name not in NON_BROWSER_PRODUCT:
                        browsers.update(BROWSERS)
                    # Real retained-state proof covers persistent schema, service
                    # composition, config, authorization and publication changes.
                    state_neutral = (
                        name.startswith(("draft_", "control_"))
                        and name not in {"control_module.go", "control_editorial.go", "control_publication.go"}
                    ) or name in {"appearance_surface.go", "content_surface.go", "theme_surface.go",
                                  "theme_editor_assets.go", "version.go", "external_remote.go",
                                  "editorial_inspection.go"} or path.startswith("internal/product/locales/")
                    if not state_neutral:
                        transfer = True
                        upgrade |= not name.startswith("site_transfer")
                    if name == "resource_profile.go" or (not state_neutral and not name.startswith(("theme_", "site_transfer"))):
                        resource = True
                    benchmark |= name in {"publication.go", "publication_files.go", "publication_render.go",
                                          "server.go", "ingress.go"}
            continue
        # New executable/configuration surfaces are not silently excluded.
        full = True

    if full:
        full_scripts = True
        browsers.update(BROWSERS)
        resource = transfer = upgrade = attest = benchmark = verify = tidy = smoke = package = True
    return {
        "full": full or full_go, "full_scripts": full_scripts, "go_changes": sorted(go_paths),
        "go": full or full_go or bool(go_paths) or bool(catalog_packages) or verify or upgrade or attest or package,
        "package": package, "guides": guides,
        "catalogs": sorted(catalog_packages),
        "browsers": sorted(browsers), "python_tests": sorted(python_tests),
        "syntax": sorted(syntax), "resource": resource, "transfer": transfer,
        "upgrade": upgrade, "attest": attest, "benchmark": benchmark,
        "verify": (verify or bool(go_paths)) and not package, "tidy": tidy, "smoke": smoke and not package,
    }


def packages(data, repo, listed):
    """Use the real Go package graph, including importers' test imports."""
    owners = {Path(x["Dir"]).relative_to(repo).as_posix(): x for x in listed}
    all_names = {x["ImportPath"] for x in listed}
    if data["full"]:
        return sorted(all_names)
    source, selected = set(), set()
    for path in data["go_changes"]:
        parent = max((d for d in owners if path.startswith(d + "/")), key=len, default=None)
        if parent is None:
            return sorted(all_names)
        package = owners[parent]["ImportPath"]
        selected.add(package)
        if not (path.endswith("_test.go") or path.startswith("internal/releaseartifact/testdata/")):
            source.add(package)
    # Only production changes propagate. A test-only change never forces
    # unrelated consuming packages to run their independent suites.
    changed = True
    while changed:
        changed = False
        for x in listed:
            name = x["ImportPath"]
            if name not in source and source.intersection(x.get("Imports", [])):
                source.add(name)
                changed = True
    for x in listed:
        if source.intersection(x.get("TestImports", []) + x.get("XTestImports", [])):
            selected.add(x["ImportPath"])
    selected.update(source)
    if data["resource"] or data["transfer"] or data["upgrade"] or data["benchmark"]:
        selected.add("github.com/AChWorks/rixa/internal/product")
    if data["attest"]:
        selected.add("github.com/AChWorks/rixa/internal/releaseartifact")
    return sorted(selected)


def go_list():
    decoder = json.JSONDecoder()
    text = subprocess.check_output(["go", "list", "-json", "./..."], text=True)
    while text.strip():
        obj, end = decoder.raw_decode(text.lstrip())
        yield obj
        text = text.lstrip()[end:]


def output(values):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
        for key, value in values.items():
            print(f"{key}={json.dumps(value, separators=(',', ':'))}", file=file)


def run_scripts(data, removed=()):
    syntax = set(data["syntax"])
    if data["full_scripts"]:
        files = subprocess.check_output(["git", "ls-files", "-z", "scripts/", "install.sh",
                                         "config/rixa.example.json"]).decode().split("\0")
        syntax.update(p for p in files if Path(p).suffix in {".py", ".sh", ".js", ".cjs", ".json"})
    for path in sorted(syntax):
        if not Path(path).exists():  # deletions still route any associated tests
            continue
        suffix = Path(path).suffix
        if suffix == ".sh":
            subprocess.run(["bash", "-n", path], check=True)
        elif suffix in {".js", ".cjs"}:
            subprocess.run(["node", "--check", path], check=True)
        elif suffix == ".py":
            compile(Path(path).read_bytes(), path, "exec")
        elif suffix == ".json":
            json.loads(Path(path).read_text(encoding="utf-8"))
    if data["full_scripts"]:
        for directory in ("scripts/lab", "scripts/tests"):
            subprocess.run(["python3", "-B", "-m", "unittest", "discover", "-s", directory,
                            "-p", "test_*.py", "-v"], check=True)
        return
    for path in data["python_tests"]:
        if path in removed:
            print("Selected test was removed by this PR; review its deletion:", path, flush=True)
            continue
        if not Path(path).is_file():
            raise ValueError("selected test is missing: " + path)
        subprocess.run(["python3", "-B", "-m", "unittest", "discover", "-s",
                        str(Path(path).parent), "-p", Path(path).name, "-v"], check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("plan", "packages"))
    parser.add_argument("--base")
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    if args.mode == "plan":
        if not args.full and not args.base:
            parser.error("a PR base or explicit full run is required")
        paths = [] if args.full else subprocess.check_output(
            ["git", "diff", "--name-only", "--no-renames", "-z", args.base, "HEAD"]
        ).decode().split("\0")[:-1]
        data = plan(paths, args.full,
                    text_only_catalogs(paths, args.base) if not args.full else (),
                    comment_only_go(paths, args.base) if not args.full else ())
        # Deletion of a relative guide target also needs a cheap validation.
        if data["guides"] or any(not Path(path).exists() for path in paths):
            if not data["package"]:
                subprocess.run(["python3", "-B", "scripts/package-guides.py",
                                subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()], check=True)
        print(json.dumps(data, indent=2), flush=True)
        run_scripts(data, {p for p in paths if not Path(p).exists()})
        output({"plan": data, "go": data["go"], "browser": bool(data["browsers"])})
    else:
        data = json.loads(os.environ["CI_PLAN"])
        has_packages = data["full"] or data["go_changes"] or any(
            data[key] for key in ("resource", "transfer", "upgrade", "attest", "benchmark"))
        selected = packages(data, Path.cwd(), list(go_list())) if has_packages else []
        # Do not run the same catalog loader again if the affected package suite
        # already contains it (including the reverse-import closure).
        catalogs = [p for p in data["catalogs"]
                    if not any(name.endswith(p[1:]) for name in selected)]
        print("Selected Go packages:", *selected, sep="\n")
        output({"packages": selected, "catalogs": catalogs, "postgres": any(
            p.rsplit("/", 1)[-1] in {"product", "serverinstall"} for p in selected)})


if __name__ == "__main__":
    main()
