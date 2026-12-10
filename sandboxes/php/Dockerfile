# PHP sandbox: runs generated PHP translations. PHP 8.3 CLI with bcmath only.
FROM php:8.3-cli-bookworm

RUN docker-php-ext-install bcmath \
    && { \
        echo "display_errors=stderr"; \
        echo "error_reporting=E_ALL"; \
        echo "memory_limit=128M"; \
        echo "max_execution_time=30"; \
    } > /usr/local/etc/php/conf.d/sandbox.ini

WORKDIR /tmp
USER 65534:65534
