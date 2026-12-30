#!/usr/bin/env bash
# ==============================================================================
# Debrid Hub - Clean Deployment, Upgrade & Verification Script
# ==============================================================================
# Gracefully stops the container before pulling and recreating to ensure an
# exit code of 0. Supports --test, --test-only, and --live post-deploy checks.
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"

SERVICE_NAME="debrid-hub"
RUN_DEPLOY=1
RUN_TESTS=0
RUN_LIVE="${RUN_LIVE_TESTS:-0}"

usage() {
    cat <<'EOF'
Usage: ./deploy.sh [OPTIONS]

Options:
  --test        Deploy/upgrade container, then run Tier 2A smoke checks
  --test-only   Skip deployment and run Tier 2A smoke checks against running stack
  --live        Also run Tier 2B live Real-Debrid tests (RUN_LIVE_TESTS=1; home/NAS only)
  -h, --help    Show this help message
EOF
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --test)
            RUN_TESTS=1
            ;;
        --test-only)
            RUN_DEPLOY=0
            RUN_TESTS=1
            ;;
        --live)
            RUN_TESTS=1
            RUN_LIVE=1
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

read_env_default() {
    local key="$1"
    local env_file=""
    for candidate in "${SCRIPT_DIR}/.env" "${SCRIPT_DIR}/../.env"; do
        if [ -f "${candidate}" ]; then
            env_file="${candidate}"
            break
        fi
    done
    [ -z "${env_file}" ] && return 0

    local line
    line="$(grep -E "^(export[[:space:]]+)?${key}=" "${env_file}" | tail -n 1 || true)"
    [ -z "${line}" ] && return 0

    line="${line#export }"
    local val="${line#*=}"
    val="${val%\"}"
    val="${val#\"}"
    val="${val%\'}"
    val="${val#\'}"
    printf '%s' "${val}"
}

if [ -z "${PORT:-}" ]; then
    PORT="$(read_env_default PORT)"
fi
PORT="${PORT:-38415}"

if [ -z "${API_AUTH_KEY:-}" ]; then
    API_AUTH_KEY="$(read_env_default API_AUTH_KEY)"
fi
API_AUTH_KEY="${API_AUTH_KEY:-}"

# Resolve Docker Compose CLI (support 'docker compose' or legacy 'docker-compose')
if docker compose version >/dev/null 2>&1; then
    DOCKER_COMPOSE=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
    DOCKER_COMPOSE=(docker-compose)
else
    echo "[ERROR] Neither 'docker compose' nor 'docker-compose' was found on PATH." >&2
    exit 1
fi

run_smoke_tests() {
    if ! command -v curl >/dev/null 2>&1; then
        echo "[ERROR] 'curl' is required for deployment smoke tests." >&2
        exit 1
    fi

    local base_url="http://127.0.0.1:${PORT}"
    local timeout_sec="${DEPLOY_TEST_TIMEOUT:-20}"
    local auth_args=()
    if [ -n "${API_AUTH_KEY}" ]; then
        auth_args=(-H "X-API-Key: ${API_AUTH_KEY}")
    fi

    echo "========================================================"
    echo " Running Tier 2 Pre-Deployment Smoke Checks (${base_url})"
    echo "========================================================"

    local healthy=0
    local health_resp=""
    local attempt=0
    local max_attempts=$((timeout_sec * 2))
    while [ "${attempt}" -lt "${max_attempts}" ]; do
        if health_resp="$(curl -fsS "${base_url}/health" 2>/dev/null)" && \
            printf '%s' "${health_resp}" | grep -Eq '"status"[[:space:]]*:[[:space:]]*"ok"'; then
            healthy=1
            break
        fi
        attempt=$((attempt + 1))
        sleep 0.5
    done
    if [ "${healthy}" -ne 1 ]; then
        echo "[ERROR] /health check failed after ${timeout_sec}s at ${base_url}/health" >&2
        exit 1
    fi
    echo "[OK] /health: ${health_resp}"

    curl -fsS ${auth_args[@]+"${auth_args[@]}"} "${base_url}/api/settings" >/dev/null
    echo "[OK] /api/settings reachable"

    local debrid_resp
    debrid_resp="$(curl -fsS -X POST ${auth_args[@]+"${auth_args[@]}"} "${base_url}/api/settings/test-debrid")"
    if [ "${SKIP_DEBRID_CHECK:-0}" != "1" ] && \
        ! printf '%s' "${debrid_resp}" | grep -Eq '"ok"[[:space:]]*:[[:space:]]*true'; then
        echo "[ERROR] Debrid account validation failed: ${debrid_resp}" >&2
        exit 1
    fi
    echo "[OK] /api/settings/test-debrid: ${debrid_resp}"

    "${DOCKER_COMPOSE[@]}" exec -T "${SERVICE_NAME}" sh -c \
        "command -v aria2c >/dev/null && command -v unrar >/dev/null && command -v 7z >/dev/null && aria2c --version >/dev/null && test -w /downloads && test -w /config"
    echo "[OK] Container runtime binaries (aria2c, unrar, 7z) and writable mounts verified"

    if [ "${RUN_LIVE}" = "1" ]; then
        local pytest_bin=""
        if [ -x "${SCRIPT_DIR}/../venv/bin/pytest" ]; then
            pytest_bin="${SCRIPT_DIR}/../venv/bin/pytest"
        elif command -v pytest >/dev/null 2>&1; then
            pytest_bin="$(command -v pytest)"
        else
            echo "[ERROR] pytest is required to run Tier 2B live Real-Debrid tests." >&2
            exit 1
        fi
        echo "[LIVE] Running Tier 2B IP-safe live Real-Debrid suite..."
        PYTHONPATH="${SCRIPT_DIR}" \
            RUN_LIVE_TESTS=1 \
            DEBRID_HUB_URL="${base_url}" \
            API_AUTH_KEY="${API_AUTH_KEY}" \
            "${pytest_bin}" "${SCRIPT_DIR}/tests/integration/test_live_rd.py" -v
    fi
}

if [ "${RUN_DEPLOY}" -eq 1 ]; then
    echo "========================================================"
    echo " Starting Debrid Hub Graceful Deployment"
    echo "========================================================"

    # Step 1: Graceful stop
    echo "[1/3] Gracefully stopping ${SERVICE_NAME} container..."
    "${DOCKER_COMPOSE[@]}" stop "${SERVICE_NAME}" || true

    # Step 2: Pull latest image
    echo "[2/3] Pulling latest image..."
    "${DOCKER_COMPOSE[@]}" pull "${SERVICE_NAME}"

    # Step 3: Recreate container
    echo "[3/3] Launching updated container in detached mode..."
    "${DOCKER_COMPOSE[@]}" up -d "${SERVICE_NAME}"

    echo "========================================================"
    echo " Deployment completed successfully!"
    echo " Container status:"
    echo "========================================================"
    "${DOCKER_COMPOSE[@]}" ps
fi

if [ "${RUN_TESTS}" -eq 1 ]; then
    run_smoke_tests
fi