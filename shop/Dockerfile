FROM prestashop/prestashop:8.2.8-8.1-apache

COPY themes/ /tmp/shop-files/themes/
COPY modules/ /tmp/shop-files/modules/
COPY img/logo.png /tmp/shop-files/img/logo.png
COPY init-scripts/ /tmp/init-scripts/
RUN chmod 755 /tmp/init-scripts/*
