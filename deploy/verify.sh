#!/bin/sh
# Checks the shop data against the stage 1 metrics (W3) before acceptance.
#   sh deploy/verify.sh
# Every line prints OK or FAIL; the script exits with 1 if any check fails.
set -e
cd "$(dirname "$0")"

db_query() {
  docker compose exec -T db sh -c 'mariadb --default-character-set=utf8mb4 -u"$MARIADB_USER" -p"$MARIADB_PASSWORD" --batch --skip-column-names "$MARIADB_DATABASE"'
}

failed=0
check() {
  # check <description> <value> <0|1>
  if [ "$3" = 1 ]; then
    echo "OK    $1: $2"
  else
    echo "FAIL  $1: $2"
    failed=1
  fi
}

expected=$(grep -o '"source_url"' ../scraper-results/products.json | wc -l | tr -d ' ')

result=$(db_query <<'SQL'
SET @home = (SELECT CAST(value AS UNSIGNED) FROM ps_configuration WHERE name = 'PS_HOME_CATEGORY' LIMIT 1);
SELECT
  (SELECT COUNT(*) FROM ps_product WHERE active = 1),
  (SELECT COUNT(*) FROM ps_product WHERE reference IS NULL OR reference NOT LIKE 'DK-%'),
  (SELECT COALESCE(MAX(sa.quantity), 0) FROM ps_stock_available sa
     WHERE sa.id_product_attribute = 0
       AND NOT EXISTS (SELECT 1 FROM ps_product_attribute pa
                       JOIN ps_product_attribute_combination pac ON pac.id_product_attribute = pa.id_product_attribute
                       WHERE pa.id_product = sa.id_product)),
  (SELECT COALESCE(MAX(sa.quantity), 0) FROM ps_stock_available sa
     WHERE sa.id_product_attribute > 0
       AND EXISTS (SELECT 1 FROM ps_product_attribute_combination pac
                   WHERE pac.id_product_attribute = sa.id_product_attribute)),
  (SELECT COALESCE(MIN(quantity), 0) FROM ps_stock_available),
  (SELECT COALESCE(ROUND(100 * SUM(sa.quantity <= 0) / COUNT(*), 1), 0)
     FROM ps_product p
     JOIN ps_stock_available sa ON sa.id_product = p.id_product AND sa.id_product_attribute = 0
     WHERE p.active = 1),
  (SELECT COUNT(*) FROM ps_category WHERE id_parent = @home AND active = 1),
  (SELECT COUNT(*) FROM ps_product_attribute pa
     WHERE NOT EXISTS (SELECT 1 FROM ps_product_attribute_combination pac
                       WHERE pac.id_product_attribute = pa.id_product_attribute));
SQL
)
# The query returns one row of 8 numbers; split it into positional parameters.
# shellcheck disable=SC2086
set -- $result
active=$1 demo=$2 max_simple=$3 max_variant=$4 min_qty=$5 unavailable=$6 main_categories=$7 empty_combinations=$8

check "active products (source has $expected after exclusions)" "$active" "$([ "$active" = "$expected" ] && echo 1 || echo 0)"
check "products without DK- reference (demo data)" "$demo" "$([ "$demo" = 0 ] && echo 1 || echo 0)"
check "empty combinations without attributes (import leftovers)" "$empty_combinations" "$([ "$empty_combinations" = 0 ] && echo 1 || echo 0)"
check "max stock, products without variants (<=10)" "$max_simple" "$([ "$max_simple" -le 10 ] && echo 1 || echo 0)"
check "max stock, variants (<=10)" "$max_variant" "$([ "$max_variant" -le 10 ] && echo 1 || echo 0)"
check "min stock (>=0)" "$min_qty" "$([ "$min_qty" -ge 0 ] && echo 1 || echo 0)"
check "unavailable products (5-20%)" "$unavailable%" "$(awk -v v="$unavailable" 'BEGIN { print (v >= 5 && v <= 20) ? 1 : 0 }')"
check "main categories (>=4)" "$main_categories" "$([ "$main_categories" -ge 4 ] && echo 1 || echo 0)"

# Every main category needs at least 2 subcategories with active products.
weak=$(db_query <<'SQL'
SET @home = (SELECT CAST(value AS UNSIGNED) FROM ps_configuration WHERE name = 'PS_HOME_CATEGORY' LIMIT 1);
SELECT m.id_category
FROM ps_category m
WHERE m.id_parent = @home AND m.active = 1
  AND (SELECT COUNT(*) FROM ps_category s
       WHERE s.id_parent = m.id_category AND s.active = 1
         AND EXISTS (SELECT 1 FROM ps_category_product cp
                     JOIN ps_product p ON p.id_product = cp.id_product AND p.active = 1
                     WHERE cp.id_category = s.id_category)) < 2;
SQL
)
check "main categories with fewer than 2 non-empty subcategories" "${weak:-none}" "$([ -z "$weak" ] && echo 1 || echo 0)"

# An active category is empty when neither it nor any of its direct subcategories has an active product.
empty=$(db_query <<'SQL'
SELECT c.id_category
FROM ps_category c
WHERE c.active = 1 AND c.level_depth >= 2
  AND NOT EXISTS (SELECT 1 FROM ps_category_product cp
                  JOIN ps_product p ON p.id_product = cp.id_product AND p.active = 1
                  JOIN ps_category d ON d.id_category = cp.id_category
                  WHERE d.id_category = c.id_category OR d.id_parent = c.id_category);
SQL
)
check "empty active categories" "${empty:-none}" "$([ -z "$empty" ] && echo 1 || echo 0)"

# The top menu must point only at active main categories (set by deploy/configure-menu.sh).
menu=$(echo "SELECT value FROM ps_configuration WHERE name = 'MOD_BLOCKTOPMENU_ITEMS' LIMIT 1;" | db_query)
bad_menu=""
for item in $(echo "$menu" | tr ',' ' '); do
  case $item in
    CAT*)
      id=${item#CAT}
      ok=$(echo "SELECT COUNT(*) FROM ps_category WHERE id_category = $id AND active = 1 AND id_parent = (SELECT CAST(value AS UNSIGNED) FROM ps_configuration WHERE name = 'PS_HOME_CATEGORY' LIMIT 1);" | db_query)
      [ "$ok" = 1 ] || bad_menu="$bad_menu $item"
      ;;
  esac
done
check "top menu items pointing at missing or non-main categories" "${bad_menu:-none}" "$([ -z "$bad_menu" ] && [ -n "$menu" ] && echo 1 || echo 0)"

if [ "$failed" = 1 ]; then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
