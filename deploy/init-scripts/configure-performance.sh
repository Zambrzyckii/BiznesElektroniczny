#!/bin/sh
# Performance settings for Lighthouse (W3: Performance >= 60 on desktop), set on every start
# of the shop container ("Skrypt startowy" in ADR 0006, so the keys are not exported).
set -e

# Smarty template cache; a template is recompiled only when its file changes (theme files are copied on every start).
runuser -g www-data -u www-data -- php /var/www/html/bin/console prestashop:config set PS_SMARTY_CACHE --value 1 --env=prod
runuser -g www-data -u www-data -- php /var/www/html/bin/console prestashop:config set PS_SMARTY_FORCE_COMPILE --value 1 --env=prod
# Combine and minify theme CSS and JS (CCC).
runuser -g www-data -u www-data -- php /var/www/html/bin/console prestashop:config set PS_CSS_THEME_CACHE --value 1 --env=prod
runuser -g www-data -u www-data -- php /var/www/html/bin/console prestashop:config set PS_JS_THEME_CACHE --value 1 --env=prod

# CCC builds a combined file only when it is missing, and its name depends only on the file paths
# and PS_CCCCSS_VERSION / PS_CCCJS_VERSION (classes/assets/CccReducer.php). Theme files copied on
# this start would not show, and browsers keep the old file for 7 days (deploy/proxy.conf).
# Remove the old combined files and change the version, so the shop builds new files under new names.
find /var/www/html/themes -path '*/assets/cache/*' -type f \( -name '*.css' -o -name '*.js' \) -delete
version=$(date +%s)
runuser -g www-data -u www-data -- php /var/www/html/bin/console prestashop:config set PS_CCCCSS_VERSION --value "$version" --env=prod
runuser -g www-data -u www-data -- php /var/www/html/bin/console prestashop:config set PS_CCCJS_VERSION --value "$version" --env=prod
