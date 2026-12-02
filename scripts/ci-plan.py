#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Select affected checks from the effective PR diff; unknown inputs run full checks."""
import argparse
import json
import os
import re
from pathlib import Path, PurePosixPath
import subprocess

BROWSERS = {"control-account", "media-picker", "theme"}
LAB_TESTS = {
    "bootstrap-cloud-guest.py": "test_bootstrap_cloud_guest.py",
    "bootstrap-cloud-inspect.py": "test_bootstrap_cloud_inspection.py",
    "bootstrap-cloud-verify.py": "test_bootstrap_cloud_inspection.py",
    "bootstrap-proof.py": "test_bootstrap_proof.py",
    "content-smoke.py": "test_content_smoke.py",
    "debian-guest.py": "test_debian_guest.py",
    "update-interrupt.py": "test_update_interrupt.py",
    "update-smoke.py": "test_update_smoke.py",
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
    "preflight.go", "resource_profile.go", "site_transfer.go",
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


def text_only_catalogs(paths, base):
    active = [p for p in paths if PurePosixPath(p).suffix.lower() != ".md" and p != ".gitignore"]
    if not active or any(p not in CATALOG_PACKAGES for p in active):
        return set()
    try:
        for path in active:
            before = subprocess.check_output(["git", "show", f"{base}:{path}"], stderr=subprocess.DEVNULL)
            after = Path(path).read_bytes()
            if catalog_signature(before) != catalog_signature(after):
                return set()
    except (OSError, subprocess.CalledProcessError, ValueError, TypeError, KeyError, AttributeError):
        return set()
    return set(active)


def plan(paths, full=False, copy_catalogs=()):
    go_paths, browsers, python_tests, syntax = set(), set(), set(), set()
    catalog_packages = set()
    full_go = False
    full_scripts = False
    resource = transfer = upgrade = attest = benchmark = verify = tidy = smoke = False
    for path in paths:
        p = PurePosixPath(path)
        name = p.name
        # Markdown is not embedded or executed by the current Go application.
        # Packaged operator guides are checked when packaging, not on prose edits.
        if p.suffix.lower() == ".md" or path == ".gitignore":
            continue
        if path in copy_catalogs:
            catalog_packages.add(CATALOG_PACKAGES[path])
            continue
        if path in {"scripts/ci-plan.py", ".github/workflows/runtime.yml"}:
            full = True
            continue
        if path in {"go.mod", "go.sum"}:
            full_go = True
            browsers.update(BROWSERS)
            resource = transfer = upgrade = attest = benchmark = verify = tidy = smoke = True
            continue
        if path == "achworks.yaml" or path == "scripts/verify-dependencies.sh":
            verify = True
            if p.suffix == ".sh":
                syntax.add(path)
            continue
        if path == ".github/workflows/release.yml":
            attest = True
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
                python_tests.add("scripts/lab/" + LAB_TESTS[name])
            elif name.startswith("test_") and p.suffix == ".py":
                python_tests.add(path)
            elif name in {"control-account-browser.cjs", "run-control-account-browser.sh"}:
                browsers.add("control-account")
            elif name in {"media-picker-browser.cjs", "run-media-picker-browser.sh", "selected-site-browser.js"}:
                browsers.add("media-picker")
            elif name in {"theme-browser.cjs", "run-theme-browser.sh"}:
                browsers.add("theme")
            if p.suffix in {".sh", ".js", ".cjs", ".py", ".json"}:
                syntax.add(path)
                continue
            full = True
            continue
        if path in {"scripts/package-release.sh", "scripts/verify-release.sh"}:
            syntax.add(path)
            continue
        if path in {"LICENSE", ".env.example", "config/rixa.example.json"}:
            # The release workflow checks these package inputs on PRs.
            continue
        if path.startswith(("cmd/", "internal/")):
            if not path.startswith(("cmd/rixa/", "internal/product/", "internal/manageweb/",
                                    "internal/serverinstall/", "internal/terminal/",
                                    "internal/releaseartifact/", "internal/releasepackage/")):
                full = True
            go_paths.add(path)
            smoke |= not (name.endswith("_test.go") or path.startswith("internal/releaseartifact/testdata/"))
            tidy |= p.suffix == ".go"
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
                                  "theme_editor_assets.go", "version.go", "external_remote.go", "resource_profile.go",
                                  "preflight.go", "editorial_inspection.go"} or path.startswith("internal/product/locales/")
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
        python_tests.update(("scripts/tests/test_ci_plan.py", "scripts/tests/test_bootstrap_entry.py",
                             "scripts/tests/test_publish_release.py"))
        python_tests.update("scripts/lab/" + t for t in LAB_TESTS.values())
        syntax.update(("install.sh", "scripts/lab/provision-postgres.sh",
                       "scripts/package-release.sh", "scripts/verify-release.sh",
                       "scripts/verify-dependencies.sh", "scripts/fetch-upgrade-baseline.sh",
                       "scripts/fetch-verification-helper.sh"))
        resource = transfer = upgrade = attest = benchmark = verify = tidy = smoke = True
    return {
        "full": full or full_go, "full_scripts": full_scripts, "go_changes": sorted(go_paths),
        "go": full or full_go or bool(go_paths) or bool(catalog_packages) or verify or upgrade or attest,
        "catalogs": sorted(catalog_packages),
        "browsers": sorted(browsers), "python_tests": sorted(python_tests),
        "syntax": sorted(syntax), "resource": resource, "transfer": transfer,
        "upgrade": upgrade, "attest": attest, "benchmark": benchmark,
        "verify": verify or bool(go_paths), "tidy": tidy, "smoke": smoke,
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


def run_scripts(data):
    for path in data["syntax"]:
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
        if Path(path).is_file():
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
        data = plan(paths, args.full, text_only_catalogs(paths, args.base) if not args.full else ())
        print(json.dumps(data, indent=2), flush=True)
        run_scripts(data)
        output({"plan": data, "go": data["go"], "browser": bool(data["browsers"])})
    else:
        data = json.loads(os.environ["CI_PLAN"])
        selected = [] if data["catalogs"] else packages(data, Path.cwd(), list(go_list()))
        print("Selected Go packages:", *selected, sep="\n")
        output({"packages": selected, "postgres": any(
            p.rsplit("/", 1)[-1] in {"product", "serverinstall"} for p in selected)})


if __name__ == "__main__":
    main()
