#!/bin/sh
# Performance settings for Lighthouse (W3: Performance >= 60 on desktop), set on every start
# of the shop container ("startup script" mechanism from ADR 0006, so the keys are not exported).
#   PS_SMARTY_CACHE=1          Smarty template cache on
#   PS_SMARTY_FORCE_COMPILE=1  recompile a template only when its file changes (theme files are copied on every start)
#   PS_CSS_THEME_CACHE=1       combine and minify theme CSS (CCC)
#   PS_JS_THEME_CACHE=1        combine and minify theme JS (CCC)
set -e

for setting in PS_SMARTY_CACHE=1 PS_SMARTY_FORCE_COMPILE=1 PS_CSS_THEME_CACHE=1 PS_JS_THEME_CACHE=1; do
  runuser -g www-data -u www-data -- php /var/www/html/bin/console prestashop:config set "${setting%%=*}" --value "${setting#*=}" --env=prod
done
