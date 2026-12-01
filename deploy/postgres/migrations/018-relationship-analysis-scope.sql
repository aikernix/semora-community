BEGIN;
CREATE TABLE IF NOT EXISTS semora_meta.datasource_relationship_scopes (
    datasource_id VARCHAR(64) PRIMARY KEY REFERENCES semora_meta.datasources(id) ON DELETE CASCADE,
    table_ids TEXT[] NOT NULL CHECK (cardinality(table_ids) > 0)
);
GRANT SELECT,INSERT,UPDATE,DELETE ON semora_meta.datasource_relationship_scopes TO :"api_role";
COMMIT;
