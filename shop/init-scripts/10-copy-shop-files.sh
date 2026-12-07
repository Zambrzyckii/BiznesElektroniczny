#!/bin/sh
set -e
cp -R /tmp/shop-files/themes/. /var/www/html/themes/
cp -R /tmp/shop-files/modules/. /var/www/html/modules/
cp /tmp/shop-files/img/logo.png /var/www/html/img/logo.png
chown -R www-data:www-data /var/www/html/themes /var/www/html/modules /var/www/html/img/logo.png
