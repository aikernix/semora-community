ARG KNOWLEDGE_BASE=wechatopenai/weknora-app:v0.9.1
FROM ${KNOWLEDGE_BASE}
# The administrator installs pg_search before the engine starts. Upstream
# migrations 8 and 11 issue ALTER even when there is nothing to update.
# Keep all data changes, and fail closed if the installed version is stale.
RUN set -eu; for file in /app/migrations/versioned/000008_migrate_untagged_faq.up.sql /app/migrations/versioned/000011_pg_search_update.up.sql; do \
    grep -q '^    ALTER EXTENSION pg_search UPDATE;$' "$file"; \
    sed -i "s/^    ALTER EXTENSION pg_search UPDATE;$/    IF NOT EXISTS (SELECT 1 FROM pg_available_extensions WHERE name='pg_search' AND installed_version=default_version) THEN RAISE EXCEPTION 'Administrator must update pg_search'; END IF;/" "$file"; \
    done
