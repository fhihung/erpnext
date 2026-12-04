#!/usr/bin/env bash
# Fix common Docker Frappe failures on macOS:
# - EMFILE / "Too many open files" from overlapping bind mounts + heavy trees
# - Blank Desk / GET /undefined from wrong host_name for local access
set -euo pipefail

export PATH="/Applications/Docker.app/Contents/Resources/bin:/opt/homebrew/bin:${PATH:-}"

DOCKER_DIR="/Users/fhihung/Documents/source/github.com/frappe/hrms/docker"
BENCH_DIR="/Users/fhihung/Documents/source/github.com/frappe/frappe-bench"
ARCHIVE_DEST="${HOME}/.frappe-bench-archived"
NM_BACKUP="${HOME}/.frappe-docker-nm-backup"
SITE="hrms.localhost"

echo "==> Bench: ${BENCH_DIR}"

wait_for_docker() {
	for i in {1..90}; do
		if docker info >/dev/null 2>&1; then
			echo "Docker is ready (${i}s)"
			return 0
		fi
		sleep 2
	done
	return 1
}

if ! wait_for_docker; then
	echo "ERROR: Docker is not responding. Quit and reopen Docker Desktop, then rerun:"
	echo "  bash ${BASH_SOURCE[0]}"
	exit 1
fi

# 1) Move archived apps out of the bind mount (large node_modules trees).
if [[ -d "${BENCH_DIR}/archived" ]]; then
	mkdir -p "${ARCHIVE_DEST}"
	if [[ ! -e "${ARCHIVE_DEST}/archived" ]]; then
		echo "==> Moving archived/ out of bind mount -> ${ARCHIVE_DEST}/archived"
		mv "${BENCH_DIR}/archived" "${ARCHIVE_DEST}/archived"
	else
		echo "==> Removing bench archived/ (backup already at ${ARCHIVE_DEST}/archived)"
		rm -rf "${BENCH_DIR}/archived"
	fi
fi

# 2) Move heavy node_modules out of bind-mounted app trees.
mkdir -p "${NM_BACKUP}"
move_node_modules() {
	local name="$1"
	local src="$2"
	local dest="${NM_BACKUP}/${name}"
	if [[ -d "${src}" && ! -e "${dest}" ]]; then
		echo "==> Moving ${src} -> ${dest}"
		mv "${src}" "${dest}"
	fi
}
move_node_modules "frontend_node_modules" "/Users/fhihung/Documents/source/github.com/frappe/hrms/frontend/node_modules"
move_node_modules "banking_node_modules" "/Users/fhihung/Documents/source/github.com/frappe/erpnext/banking/node_modules"

# 3) Guard against accidental recursive bench copies under hrms/docker.
if [[ -d "${DOCKER_DIR}/frappe-bench" ]]; then
	echo "==> Removing nested ${DOCKER_DIR}/frappe-bench (causes recursive mounts)"
	rm -rf "${DOCKER_DIR}/frappe-bench"
fi

# 4) Local site URL (prevents /undefined asset requests when using hrms.localhost).
SITE_CONFIG="${BENCH_DIR}/sites/${SITE}/site_config.json"
if [[ -f "${SITE_CONFIG}" ]]; then
	python3 - "${SITE_CONFIG}" <<'PY'
import json
import sys

path = sys.argv[1]
with open(path, encoding="utf-8") as f:
	config = json.load(f)

config["host_name"] = "http://hrms.localhost:8000"
config["use_ssl"] = 0
config["socketio_port"] = "9000"

with open(path, "w", encoding="utf-8") as f:
	json.dump(config, f, indent=1, ensure_ascii=False)
	f.write("\n")

print("Updated site_config for local dev:", {k: config[k] for k in ("host_name", "use_ssl", "socketio_port")})
PY
fi

# 5) Recreate frappe container (compose now mounts only init.sh, not all of hrms/docker).
cd "${DOCKER_DIR}"
echo "==> Recreating frappe container"
docker compose up -d --force-recreate frappe

wait_for_docker || true

echo "==> Waiting for web to respond..."
for i in {1..45}; do
	code="$(curl -sS -o /dev/null -w '%{http_code}' -H "Host: ${SITE}" "http://127.0.0.1:8000/api/method/ping" 2>/dev/null || true)"
	if [[ "${code}" == "200" ]]; then
		echo "OK: Frappe is up (ping ${code})"
		echo "Open: http://${SITE}:8000  (login: Administrator / admin)"
		exit 0
	fi
	sleep 2
done

echo "WARN: Frappe did not respond yet. Recent logs:"
docker logs docker-frappe-1 --tail 60 2>&1 || true
echo
echo "If you still see 'Too many open files':"
echo "  1. Quit and reopen Docker Desktop"
echo "  2. Rerun: bash ${BASH_SOURCE[0]}"
exit 1
