#!/bin/sh
set -e

# The installer stores reassurance icon paths as //modules/..., which browsers read as host "modules".
mysql -h "$DB_SERVER" -P "$DB_PORT" -u "$DB_USER" -p"$DB_PASSWD" -e "UPDATE ${DB_PREFIX}psreassurance SET icon = SUBSTRING(icon, 2) WHERE icon LIKE '//%'" "$DB_NAME"
