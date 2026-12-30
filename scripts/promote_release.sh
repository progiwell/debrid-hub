#!/usr/bin/env bash
# ==============================================================================
# Debrid Hub - Repeatable Local Release Promotion & Pre-Deploy Gate
# ==============================================================================
# Runs offline unit/build suites, Docker container + Chromium/Firefox E2E,
# optional live Real-Debrid verification, promotes source -> target branch, and
# verifies post-deploy health. Safe for Bash 3.2+ and supports --dry-run.
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

SOURCE_BRANCH="dev"
TARGET_BRANCH="main"
POST_DEPLOY_URL=""
DRY_RUN=0
SKIP_LIVE=0
SKIP_DOCKER=0
DIRECT_PUSH=0
IMAGE_TAG="debrid-hub:promote"

usage() {
    cat <<'EOF'
Usage: ./scripts/promote_release.sh [OPTIONS]

Options:
  --source <branch>           Source branch to test and promote (default: dev)
  --target <branch>           Target branch to merge into (default: main)
  --post-deploy-url <url>     Optional deployed hub URL for post-promote /health check
  --direct-push               Fast-forward merge and push directly (for unprotected targets; default opens a PR)
  --skip-docker               Skip Docker image build and Container/Browser E2E checks
  --skip-live                 Skip Tier 2B live Real-Debrid verification
  --dry-run                   Print planned promotion stages without executing commands
  -h, --help                  Show this help message
EOF
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --source)
            shift
            [ "$#" -gt 0 ] || { echo "[ERROR] --source requires a branch name" >&2; exit 1; }
            SOURCE_BRANCH="$1"
            ;;
        --target)
            shift
            [ "$#" -gt 0 ] || { echo "[ERROR] --target requires a branch name" >&2; exit 1; }
            TARGET_BRANCH="$1"
            ;;
        --post-deploy-url)
            shift
            [ "$#" -gt 0 ] || { echo "[ERROR] --post-deploy-url requires a URL" >&2; exit 1; }
            POST_DEPLOY_URL="$1"
            ;;
        --skip-docker)
            SKIP_DOCKER=1
            ;;
        --skip-live)
            SKIP_LIVE=1
            ;;
        --direct-push)
            DIRECT_PUSH=1
            ;;
        --dry-run)
            DRY_RUN=1
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "[ERROR] Unknown option: $1" >&2
            usage >&2
            exit 1
            ;;
    esac
    shift
done

run_cmd() {
    if [ "${DRY_RUN}" -eq 1 ]; then
        printf '[DRY-RUN]'
        printf ' %q' "$@"
        printf '\n'
        return 0
    fi
    "$@"
}

resolve_pytest() {
    if [ -x "${REPO_ROOT}/venv/bin/pytest" ]; then
        echo "${REPO_ROOT}/venv/bin/pytest"
    else
        echo "pytest"
    fi
}

if [ "${SKIP_LIVE}" -eq 0 ] && { [ "${CI:-}" = "true" ] || [ "${GITHUB_ACTIONS:-}" = "true" ]; }; then
    echo "[ERROR] Refusing to run live Real-Debrid checks in CI. Pass --skip-live." >&2
    exit 1
fi

if [ "${DRY_RUN}" -eq 0 ] && [ -n "$(git status --porcelain)" ]; then
    echo "[ERROR] Working tree must be clean before promoting a release." >&2
    exit 1
fi

PYTEST_BIN="$(resolve_pytest)"

echo "==> [Pre-flight] Checking out ${SOURCE_BRANCH} before running verification gates"
run_cmd git checkout "${SOURCE_BRANCH}"

echo "==> [Stage 1/5] Build frontend & run offline unit tests"
run_cmd npm run build
run_cmd npm run typecheck
run_cmd npm run test:ext
run_cmd python3 extension/build.py --sync --validate --no-build
run_cmd env PYTHONPATH=server "${PYTEST_BIN}" server/tests/ --ignore=server/tests/integration -v

echo "==> [Stage 2/5] Docker Container & Browser Extension E2E"
if [ "${SKIP_DOCKER}" -eq 1 ]; then
    echo "[SKIP] --skip-docker set; skipping Docker build and E2E suites."
else
    run_cmd docker build -f server/Dockerfile -t "${IMAGE_TAG}" .
    run_cmd env PYTHONPATH=server RUN_CONTAINER_E2E=1 DEBRID_HUB_TEST_IMAGE="${IMAGE_TAG}" \
        "${PYTEST_BIN}" server/tests/integration/test_container_e2e.py -v
    run_cmd npm run test:e2e:chromium -- --docker-image "${IMAGE_TAG}"
    run_cmd npm run test:e2e:firefox -- --docker-image "${IMAGE_TAG}"
fi

echo "==> [Stage 3/5] Live Real-Debrid integration check"
if [ "${SKIP_LIVE}" -eq 1 ]; then
    echo "[SKIP] --skip-live set; skipping Tier 2B live Real-Debrid test."
else
    run_cmd env PYTHONPATH=server RUN_LIVE_TESTS=1 \
        "${PYTEST_BIN}" server/tests/integration/test_live_rd.py -v
fi

echo "==> [Stage 4/5] Promote ${SOURCE_BRANCH} -> ${TARGET_BRANCH}"
if [ "${DIRECT_PUSH}" -eq 1 ]; then
    run_cmd git checkout "${TARGET_BRANCH}"
    run_cmd git pull --ff-only origin "${TARGET_BRANCH}"
    run_cmd git merge --ff-only "${SOURCE_BRANCH}"
    run_cmd git push origin "${TARGET_BRANCH}"
else
    run_cmd git push -u origin "${SOURCE_BRANCH}"
    run_cmd gh pr create --base "${TARGET_BRANCH}" --head "${SOURCE_BRANCH}" --fill
fi

echo "==> [Stage 5/5] Post-deploy verification"
if [ -n "${POST_DEPLOY_URL}" ]; then
    run_cmd curl -fsS "${POST_DEPLOY_URL%/}/health"
else
    run_cmd "${REPO_ROOT}/server/deploy.sh" --test
fi

echo "✅ Release promotion pipeline complete (${SOURCE_BRANCH} -> ${TARGET_BRANCH})."
