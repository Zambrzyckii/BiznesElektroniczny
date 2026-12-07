#!/bin/sh
set -e

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)
COMPOSE_FILE="$SCRIPT_DIR/compose.yaml"
WAIT_TIMEOUT="${INIT_WAIT_TIMEOUT:-900}"

START_TS=$(date +%s)

compose() {
  docker compose -f "$COMPOSE_FILE" "$@"
}

has_scraper_deps() {
  "$1" -c 'import bs4, PIL, protego, pydantic, requests' >/dev/null 2>&1
}

find_venv_python() {
  venv_dir="$1"
  if [ -x "$venv_dir/bin/python" ]; then
    printf '%s\n' "$venv_dir/bin/python"
    return 0
  fi
  if [ -x "$venv_dir/Scripts/python.exe" ]; then
    printf '%s\n' "$venv_dir/Scripts/python.exe"
    return 0
  fi
  return 1
}

resolve_python() {
  if [ -n "${PYTHON:-}" ] && has_scraper_deps "$PYTHON"; then
    printf '%s\n' "$PYTHON"
    return 0
  fi

  if [ -n "${VIRTUAL_ENV:-}" ]; then
    candidate=$(find_venv_python "$VIRTUAL_ENV" || true)
    if [ -n "$candidate" ] && has_scraper_deps "$candidate"; then
      printf '%s\n' "$candidate"
      return 0
    fi
  fi

  local_venv="$REPO_ROOT/.venv"
  candidate=$(find_venv_python "$local_venv" || true)
  if [ -n "$candidate" ] && has_scraper_deps "$candidate"; then
    printf '%s\n' "$candidate"
    return 0
  fi

  for cmd in python3 python; do
    if command -v "$cmd" >/dev/null 2>&1 && has_scraper_deps "$cmd"; then
      command -v "$cmd"
      return 0
    fi
  done

  base_py=""
  for cmd in python3 python; do
    if command -v "$cmd" >/dev/null 2>&1; then
      base_py=$(command -v "$cmd")
      break
    fi
  done

  if [ -z "$base_py" ]; then
    echo "Error: Python 3 is required for data initialization." >&2
    return 1
  fi

  echo "Installing scraper Python dependencies into .venv..." >&2
  if [ -z "$candidate" ]; then
    "$base_py" -m venv "$local_venv" >&2
    candidate=$(find_venv_python "$local_venv")
  fi
  "$candidate" -m pip install -q -r "$REPO_ROOT/scraper/requirements.txt" >&2
  printf '%s\n' "$candidate"
}

check_proxy_https() {
  if command -v curl >/dev/null 2>&1; then
    code=$(curl -k -sS -o /dev/null -w '%{http_code}' --max-time 5 https://localhost/ 2>/dev/null || echo "000")
    case "$code" in
      200|301|302) return 0 ;;
      *) return 1 ;;
    esac
  fi
  compose exec -T proxy test -f /etc/nginx/certs/localhost.crt >/dev/null 2>&1
}

wait_for_shop() {
  echo "[1/7] Waiting for PrestaShop installation and HTTPS proxy..."
  wait_start=$(date +%s)
  last_log=0

  while :; do
    db_cid=$(compose ps -a -q db 2>/dev/null || true)
    shop_cid=$(compose ps -a -q shop 2>/dev/null || true)
    if [ -z "$db_cid" ] || [ -z "$shop_cid" ]; then
      echo "Error: compose stack is not running. Start it first with:" >&2
      echo "  docker compose -f deploy/compose.yaml up -d --wait" >&2
      exit 1
    fi

    db_state=$(docker inspect -f '{{.State.Status}}' "$db_cid" 2>/dev/null || echo "")
    db_health=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$db_cid" 2>/dev/null || echo "")
    shop_state=$(docker inspect -f '{{.State.Status}}' "$shop_cid" 2>/dev/null || echo "")
    shop_health=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$shop_cid" 2>/dev/null || echo "")

    if [ "$db_state" = "exited" ] || [ "$db_state" = "dead" ]; then
      echo "Error: db container stopped ($db_state). Check logs with: docker compose -f deploy/compose.yaml logs db" >&2
      exit 1
    fi
    if [ "$shop_state" = "exited" ] || [ "$shop_state" = "dead" ]; then
      exit_code=$(docker inspect -f '{{.State.ExitCode}}' "$shop_cid" 2>/dev/null || echo "?")
      echo "Error: shop container stopped ($shop_state, exit=$exit_code)." >&2
      echo "If installation was interrupted, reset volumes with: docker compose -f deploy/compose.yaml down -v" >&2
      exit 1
    fi

    if [ "$db_health" = "healthy" ] && [ "$shop_health" = "healthy" ]; then
      if compose exec -T shop sh -c 'test ! -d /var/www/html/install && test -f /var/www/html/config/config.inc.php' >/dev/null 2>&1; then
        proxy_cid=$(compose ps -a -q proxy 2>/dev/null || true)
        proxy_state=""
        if [ -n "$proxy_cid" ]; then
          proxy_state=$(docker inspect -f '{{.State.Status}}' "$proxy_cid" 2>/dev/null || echo "")
        fi
        if [ "$proxy_state" = "running" ] && check_proxy_https; then
          echo "Shop installation complete and HTTPS proxy is ready."
          return 0
        fi
      fi
    fi

    now=$(date +%s)
    elapsed=$((now - wait_start))
    if [ "$elapsed" -ge "$WAIT_TIMEOUT" ]; then
      echo "Error: timed out after ${WAIT_TIMEOUT}s waiting for shop (db=$db_health, shop=$shop_health)." >&2
      exit 1
    fi
    if [ $((now - last_log)) -ge 20 ]; then
      echo "  still waiting (${elapsed}s): db=${db_state}/${db_health}, shop=${shop_state}/${shop_health}"
      last_log=$now
    fi
    sleep 5
  done
}

if [ ! -f "$SCRIPT_DIR/.env" ]; then
  echo "Error: deploy/.env not found. Copy deploy/.env.example to deploy/.env and fill in passwords and PS_WS_KEY." >&2
  exit 1
fi

if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
  echo "Error: Docker with Docker Compose v2 is required." >&2
  exit 1
fi

if ! command -v bash >/dev/null 2>&1; then
  echo "Error: bash is required to run deploy/setup-webservice.sh." >&2
  exit 1
fi

wait_for_shop

echo "[2/7] Restoring shop settings..."
sh "$SCRIPT_DIR/restore-settings.sh"

echo "[3/7] Configuring PrestaShop Webservice API..."
bash "$SCRIPT_DIR/setup-webservice.sh"

echo "[4/7] Removing PrestaShop demo products and demo categories..."
sh "$SCRIPT_DIR/remove-demo-data.sh"

echo "[5/7] Preparing product images (GitHub Releases with source fallback)..."
PYTHON_BIN=$(resolve_python)
if ! "$PYTHON_BIN" "$REPO_ROOT/scraper/fetch_images.py"; then
  echo "Warning: some product images could not be fetched; continuing import (missing images will be reported by import_products.py)." >&2
fi

echo "[6/7] Importing categories, products, images, promotions and variants via Webservice API..."
"$PYTHON_BIN" "$REPO_ROOT/scraper/import_categories.py"
"$PYTHON_BIN" "$REPO_ROOT/scraper/import_products.py"
"$PYTHON_BIN" "$REPO_ROOT/scraper/import_promotions.py"
"$PYTHON_BIN" "$REPO_ROOT/scraper/import_variants.py"
sh "$SCRIPT_DIR/configure-menu.sh"

echo "[7/7] Rebuilding search index and clearing cache..."
compose exec -T shop runuser -g www-data -u www-data -- php <<'PHP'
<?php
require_once '/var/www/html/config/config.inc.php';
Context::getContext()->employee = new Employee(1);
if (!Search::indexation(true)) {
    file_put_contents('php://stderr', "Search indexation failed\n");
    exit(1);
}
echo "Search index rebuilt.\n";
PHP
compose exec -T shop runuser -g www-data -u www-data -- php /var/www/html/bin/console cache:clear --env=prod < /dev/null

END_TS=$(date +%s)
echo "Initialization complete in $((END_TS - START_TS))s."
