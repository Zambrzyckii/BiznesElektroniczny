#!/bin/sh
# Points the top menu (ps_mainmenu) at the imported main categories.
#   sh deploy/configure-menu.sh
# Category IDs are assigned by the import, so the menu key is not part of the settings export
# (ADR 0006, "Lista ustawień" and restore order). The script looks the categories up by the names
# from scraper-results/categories.json and keeps their order. deploy/init.sh runs it after
# the import; run it by hand after a manual import.
set -e
cd "$(dirname "$0")"

db_query() {
  docker compose exec -T db sh -c 'mariadb --default-character-set=utf8mb4 -u"$MARIADB_USER" -p"$MARIADB_PASSWORD" --batch --skip-column-names "$MARIADB_DATABASE"'
}

names=$(sed -n 's/^    "name": "\(.*\)",$/\1/p' ../scraper-results/categories.json)
if [ -z "$names" ]; then
  names=$(python3 -c 'import json; [print(c["name"]) for c in json.load(open("../scraper-results/categories.json", encoding="utf-8"))]')
fi
in_list=$(printf '%s\n' "$names" | sed "s/'/''/g; s/.*/'&'/" | paste -sd, -)
count=$(printf '%s\n' "$names" | wc -l | tr -d ' ')

items=$(db_query <<SQL
SET @home = (SELECT CAST(value AS UNSIGNED) FROM ps_configuration WHERE name = 'PS_HOME_CATEGORY' LIMIT 1);
SET @lang = (SELECT CAST(value AS UNSIGNED) FROM ps_configuration WHERE name = 'PS_LANG_DEFAULT' LIMIT 1);
SELECT GROUP_CONCAT(CONCAT('CAT', c.id_category) ORDER BY FIELD(cl.name, $in_list) SEPARATOR ',')
FROM ps_category c
JOIN ps_category_lang cl ON cl.id_category = c.id_category AND cl.id_lang = @lang AND cl.id_shop = 1
WHERE c.id_parent = @home AND c.active = 1 AND cl.name IN ($in_list);
SQL
)
found=$(printf '%s' "$items" | tr ',' '\n' | grep -c CAT || true)
if [ "$found" != "$count" ]; then
  echo "Found $found of $count main categories in the shop ($items). Import the categories first." >&2
  exit 1
fi

docker compose exec -T shop runuser -g www-data -u www-data -- php /var/www/html/bin/console prestashop:config set MOD_BLOCKTOPMENU_ITEMS --value "$items" --env=prod < /dev/null
docker compose exec -T shop runuser -g www-data -u www-data -- php /var/www/html/bin/console cache:clear --env=prod < /dev/null
echo "Top menu set to: $items"
