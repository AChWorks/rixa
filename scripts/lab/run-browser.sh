#!/usr/bin/env bash
# SPDX-License-Identifier: MPL-2.0
set -euo pipefail

if [[ -z "${RUNNER_TEMP:-}" || -z "${RIXA_TEST_POSTGRES_DSN:-}" || -z "${NODE_PATH:-}" || $# -eq 0 ]]; then
  echo "Usage with isolated runner root, PostgreSQL and Playwright: $0 control-account|media-picker|theme [...]" >&2
  exit 2
fi
umask 077
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
repo="$PWD"
build="$(mktemp -d "$RUNNER_TEMP/rixa-browser-build.XXXXXX")"
trap 'rm -rf "$build"' EXIT
needs_product=false
for journey in "$@"; do
  case "$journey" in
    control-account|media-picker) needs_product=true ;;
    theme) ;;
    *) echo "Unknown browser journey: $journey" >&2; exit 2 ;;
  esac
done
# Every selected journey uses exactly the same candidate executable and test
# binary. Each starts its own fresh test process, database(s) and private root.
go test -c -o "$build/product.test" ./internal/product
if [[ "$needs_product" == true ]]; then
  go build -trimpath -o "$build/rixa" ./cmd/rixa
fi

run_journey() (
  set -euo pipefail
  local journey="$1" root log test timeout readiness marker pid
  local -a fixture_env
  case "$journey" in
    control-account)
      root="$RUNNER_TEMP/rixa-control-account-${GITHUB_RUN_ID:-local}-${GITHUB_RUN_ATTEMPT:-1}"
      test=TestControlAccountBrowserFixture; timeout=13m; readiness=180
      marker=RIXA_CONTROL_ACCOUNT_BROWSER_COMPLETE
      fixture_env=("RIXA_CONTROL_ACCOUNT_BINARY=$build/rixa" "RIXA_CONTROL_ACCOUNT_ROOT=$root" RIXA_CONTROL_ACCOUNT_OBSERVATION=1) ;;
    media-picker)
      root="$RUNNER_TEMP/rixa-media-picker-${GITHUB_RUN_ID:-local}-${GITHUB_RUN_ATTEMPT:-1}"
      test=TestMediaPickerBrowserFixture; timeout=25m; readiness=240
      marker=RIXA_MEDIA_PICKER_BROWSER_COMPLETE
      fixture_env=("RIXA_SELECTED_SITE_BINARY=$build/rixa" "RIXA_SELECTED_SITE_ROOT=$root" RIXA_MEDIA_PICKER_OBSERVATION=1) ;;
    theme)
      root="$RUNNER_TEMP/rixa-theme-browser-${GITHUB_RUN_ID:-local}-${GITHUB_RUN_ATTEMPT:-1}"
      test=TestCodeFirstThemeChromiumFixture; timeout=10m; readiness=180
      marker=RIXA_THEME_BROWSER_COMPLETE
      fixture_env=("RIXA_THEME_BROWSER_ROOT=$root" RIXA_THEME_BROWSER_OBSERVATION=1) ;;
  esac
  log="$root.fixture.log"
  [[ ! -e "$root" && ! -e "$log" ]] || { echo "Refusing existing fixture state: $root" >&2; exit 2; }
  # go test normally sets the package directory as CWD. Preserve it when
  # invoking its already compiled test binary, including relative fixtures.
  (
    cd "$repo/internal/product"
    exec env "${fixture_env[@]}" "$build/product.test" "-test.run=^${test}$" -test.count=1 "-test.timeout=$timeout" -test.paniconexit0 -test.v
  ) >"$log" 2>&1 &
  pid=$!
  # Called by the EXIT trap.
  # shellcheck disable=SC2329
  cleanup() {
    if kill -0 "$pid" 2>/dev/null; then kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; fi
  }
  trap cleanup EXIT
  for ((i=0; i<readiness; i++)); do
    [[ ! -f "$root/ready.json" ]] || break
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "$journey fixture exited before readiness" >&2
      tail -n 100 "$log" >&2
      wait "$pid" || true
      exit 1
    fi
    sleep 1
  done
  [[ -f "$root/ready.json" ]] || { echo "$journey fixture readiness timeout" >&2; tail -n 100 "$log" >&2; exit 1; }
  if ! node "scripts/lab/$journey-browser.cjs" "$root"; then
    echo "$journey Chromium acceptance failed" >&2
    tail -n 100 "$log" >&2
    exit 1
  fi
  touch "$root/finish.request"
  if ! wait "$pid"; then
    trap - EXIT
    echo "$journey post-browser PostgreSQL/file acceptance failed" >&2
    tail -n 100 "$log" >&2
    exit 1
  fi
  trap - EXIT
  # A zero exit alone is not evidence that the selected fixture actually ran.
  grep -Eq "^--- PASS: ${test}( |$)" "$log" || {
    echo "$journey did not report a successful selected fixture" >&2
    tail -n 100 "$log" >&2
    exit 1
  }
  echo "$marker"
  grep -E 'RIXA_.*BROWSER|PASS|FAIL' "$log" | tail -n 12
)
for journey in "$@"; do
  run_journey "$journey"
done
