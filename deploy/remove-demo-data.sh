#!/bin/sh
set -e

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

docker compose -f "$SCRIPT_DIR/compose.yaml" exec -T shop runuser -g www-data -u www-data -- php <<'PHP'
<?php
require_once '/var/www/html/config/config.inc.php';

Context::getContext()->employee = new Employee(1);
$db = Db::getInstance();

$demoProducts = $db->executeS(
    'SELECT id_product FROM `' . _DB_PREFIX_ . "product` WHERE reference REGEXP '^demo_[0-9]+$' ORDER BY id_product ASC"
);
if ($demoProducts === false) {
    file_put_contents('php://stderr', "Failed to query demo products\n");
    exit(1);
}

$deletedProducts = 0;
foreach ($demoProducts as $row) {
    $id = (int) $row['id_product'];
    $product = new Product($id);
    if (!Validate::isLoadedObject($product)) {
        continue;
    }
    if (!$product->delete()) {
        file_put_contents('php://stderr', "Failed to delete demo product id=$id\n");
        exit(1);
    }
    $deletedProducts++;
}

// PrestaShop Product::delete() can leave orphan ps_stock_available rows for deleted demo combinations.
$db->execute(
    'DELETE sa FROM `' . _DB_PREFIX_ . 'stock_available` sa ' .
    'LEFT JOIN `' . _DB_PREFIX_ . 'product` p ON p.id_product = sa.id_product ' .
    'WHERE p.id_product IS NULL'
);

$demoCategories = $db->executeS(
    'SELECT c.id_category FROM `' . _DB_PREFIX_ . 'category` c ' .
    'WHERE c.id_category BETWEEN 3 AND 9 AND c.is_root_category = 0 ' .
    'AND NOT EXISTS (' .
        'SELECT 1 FROM `' . _DB_PREFIX_ . 'category_product` cp ' .
        'INNER JOIN `' . _DB_PREFIX_ . 'product` p ON p.id_product = cp.id_product ' .
        "WHERE cp.id_category = c.id_category AND p.reference LIKE 'DK-%'" .
    ') ' .
    'ORDER BY c.level_depth DESC, c.id_category DESC'
);
if ($demoCategories === false) {
    file_put_contents('php://stderr', "Failed to query demo categories\n");
    exit(1);
}

$deletedCategories = 0;
foreach ($demoCategories as $row) {
    $id = (int) $row['id_category'];
    $category = new Category($id);
    if (!Validate::isLoadedObject($category)) {
        continue;
    }
    if (!$category->delete()) {
        file_put_contents('php://stderr', "Failed to delete demo category id=$id\n");
        exit(1);
    }
    $deletedCategories++;
}

if ($deletedCategories > 0) {
    Category::regenerateEntireNtree();
}

echo "Removed $deletedProducts demo product(s) and $deletedCategories demo category/categories.\n";
PHP
