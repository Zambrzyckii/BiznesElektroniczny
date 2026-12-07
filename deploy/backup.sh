#!/bin/sh
# Backup of the running shop: database dump, the whole shop directory (without cache and logs)
# and deploy/.env. Restore with deploy/restore-backup.sh. Backups contain passwords and customer
# data, so they stay in backups/ (ignored by git) and never go to the repository.
set -e
cd "$(dirname "$0")"
umask 077

if [ ! -f .env ]; then
  echo "deploy/.env not found." >&2
  exit 1
fi
if [ -z "$(docker compose ps -q --status running db)" ] || [ -z "$(docker compose ps -q --status running shop)" ]; then
  echo "The shop is not running. Start it first: docker compose -f deploy/compose.yaml up -d --wait" >&2
  exit 1
fi

if command -v sha256sum >/dev/null 2>&1; then
  sha() { sha256sum "$@"; }
else
  sha() { shasum -a 256 "$@"; }
fi

start=$(date +%s)
stamp=$(date +%Y%m%d-%H%M%S)
mkdir -p ../backups
chmod 700 ../backups
dir="../backups/$stamp"
mkdir "$dir"

echo "[1/4] Dumping the database..."
docker compose exec -T db sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" exec mariadb-dump -uroot --single-transaction --routines --triggers --default-character-set=utf8mb4 "$MARIADB_DATABASE"' > "$dir/db.sql"
if ! tail -n 1 "$dir/db.sql" | grep -q 'Dump completed'; then
  echo "The database dump is incomplete." >&2
  exit 1
fi
products=$(docker compose exec -T db sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" exec mariadb -uroot --batch --skip-column-names "$MARIADB_DATABASE" -e "SELECT COUNT(*) FROM ps_product WHERE active = 1"')
gzip "$dir/db.sql"

echo "[2/4] Archiving shop files (images, modules, themes, configuration)..."
docker compose exec -T shop tar -czf - -C /var/www/html --exclude=./var/cache --exclude=./var/logs . > "$dir/shop.tar.gz"

echo "[3/4] Copying deploy/.env..."
cp .env "$dir/.env"

echo "[4/4] Writing the manifest..."
commit=$(git rev-parse --short HEAD 2>/dev/null || echo unknown)
(
  cd "$dir"
  {
    echo "created: $(date '+%Y-%m-%d %H:%M:%S')"
    echo "commit: $commit"
    echo "active_products: $products"
  } > manifest.txt
  sha db.sql.gz shop.tar.gz .env > checksums.sha256
)

end=$(date +%s)
echo "Backup saved in backups/$stamp ($(du -sh "$dir" | cut -f1)) in $((end - start))s."
echo "Restore: sh deploy/restore-backup.sh backups/$stamp"
