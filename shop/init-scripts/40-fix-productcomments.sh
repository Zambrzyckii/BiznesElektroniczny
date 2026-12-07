#!/bin/sh
set -e

# PrestaShop productcomments calls array_unique() without array_values(), leaving
# sparse keys that break SQL generation in ProductCommentRepository on duplicate IDs.
file=/var/www/html/modules/productcomments/controllers/front/CommentGrade.php
old="\$idProducts = array_unique(array_map('intval', \$idProducts));"
new="\$idProducts = array_values(array_unique(array_map('intval', \$idProducts)));"

if [ ! -f "$file" ]; then
  echo "40-fix-productcomments: skipped, $file not found" >&2
elif grep -Fq "$old" "$file"; then
  sed -i "s|$old|$new|" "$file"
  chown www-data:www-data "$file"
elif ! grep -Fq "$new" "$file"; then
  echo "40-fix-productcomments: expected pattern not found in $file" >&2
fi
