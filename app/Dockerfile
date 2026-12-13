# The PHP web app: PHP 8.3 + Apache, pdo_pgsql, zip (the project export),
# Composer for the dev tools.
# The source is bind-mounted at /var/www/app (see docker-compose.yml).
FROM php:8.3-apache

RUN apt-get update \
    && apt-get install -y --no-install-recommends libpq-dev libzip-dev unzip \
    && docker-php-ext-install pdo_pgsql zip \
    && a2enmod rewrite headers \
    && rm -rf /var/lib/apt/lists/*

COPY --from=composer:2 /usr/bin/composer /usr/bin/composer

ENV APACHE_DOCUMENT_ROOT=/var/www/app/public
RUN sed -ri -e 's!/var/www/html!${APACHE_DOCUMENT_ROOT}!g' \
        /etc/apache2/sites-available/*.conf /etc/apache2/apache2.conf \
    && printf '<Directory /var/www/app/public>\n    AllowOverride All\n</Directory>\n' \
        > /etc/apache2/conf-enabled/app.conf \
    && printf 'expose_php = Off\ndisplay_errors = Off\ndisplay_startup_errors = Off\nlog_errors = On\nupload_max_filesize = 1M\npost_max_size = 2M\nmax_file_uploads = 20\n' \
        > "$PHP_INI_DIR/conf.d/app.ini"

WORKDIR /var/www/app
