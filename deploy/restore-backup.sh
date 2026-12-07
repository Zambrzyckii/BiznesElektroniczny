#!/bin/sh
# Restores the shop from a backup made by deploy/backup.sh.
#   sh deploy/restore-backup.sh [-y] backups/<date-time>
# The restore removes the current shop data (docker compose down -v). Shop files are unpacked
# into the empty volume before the shop starts, so the image skips the installer
# (app/config/parameters.php already exists) and the restore takes a few minutes.
set -e

yes=0
if [ "$1" = "-y" ]; then
  yes=1
  shift
fi
if [ $# -ne 1 ]; then
  echo "Usage: sh deploy/restore-backup.sh [-y] backups/<date-time>" >&2
  exit 1
fi
case $1 in
  /*) src=$1 ;;
  *) src=$(pwd)/$1 ;;
esac
cd "$(dirname "$0")"

for file in db.sql.gz shop.tar.gz .env manifest.txt checksums.sha256; do
  if [ ! -f "$src/$file" ]; then
    echo "Missing $src/$file, this is not a backup made by deploy/backup.sh." >&2
    exit 1
  fi
done

if command -v sha256sum >/dev/null 2>&1; then
  (cd "$src" && sha256sum -c --quiet checksums.sha256)
else
  (cd "$src" && shasum -a 256 -c --quiet checksums.sha256)
fi

# The restored app/config/parameters.php holds the database password from the backup,
# so deploy/.env must be the same file, otherwise the shop answers with HTTP 500.
if [ ! -f .env ]; then
  cp "$src/.env" .env
  echo "deploy/.env copied from the backup."
elif ! cmp -s .env "$src/.env"; then
  echo "deploy/.env differs from the .env in the backup. Replace it with $src/.env and run again." >&2
  exit 1
fi

if [ "$yes" -ne 1 ]; then
  printf 'The restore removes all current shop data (docker compose down -v). Continue? [y/N] '
  read -r answer
  case $answer in
    y|Y|t|T) ;;
    *) echo "Cancelled."; exit 1 ;;
  esac
fi

start=$(date +%s)
expected=$(sed -n 's/^active_products: //p' "$src/manifest.txt")

echo "[1/6] Removing the current stack and its volumes..."
docker compose down -v

echo "[2/6] Building the shop image and starting the database..."
docker compose build shop
docker compose up -d --wait db

echo "[3/6] Loading the database dump..."
gunzip -c "$src/db.sql.gz" | docker compose exec -T db sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" exec mariadb -uroot --default-character-set=utf8mb4 "$MARIADB_DATABASE"'

echo "[4/6] Unpacking shop files into the empty volume..."
# A new volume gets the files of the image, including install/. They are removed first,
# otherwise the healthcheck (test ! -d install) never passes.
docker compose run --rm --no-deps -T --entrypoint sh shop -c 'find /var/www/html -mindepth 1 -delete && tar -xzpf - -C /var/www/html' < "$src/shop.tar.gz"

echo "[5/6] Starting the shop..."
docker compose up -d --wait
docker compose exec -T shop runuser -g www-data -u www-data -- php /var/www/html/bin/console cache:clear --env=prod < /dev/null

echo "[6/6] Checking the result..."
status=$(curl -k -s -o /dev/null -w '%{http_code}' https://localhost/ || echo 000)
products=$(docker compose exec -T db sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" exec mariadb -uroot --batch --skip-column-names "$MARIADB_DATABASE" -e "SELECT COUNT(*) FROM ps_product WHERE active = 1"')
end=$(date +%s)
echo "Home page: HTTP $status, active products: $products (backup: $expected)."
if [ "$status" != 200 ] || [ "$products" != "$expected" ]; then
  echo "The restored shop does not match the backup." >&2
  exit 1
fi
echo "Restore finished in $((end - start))s."
