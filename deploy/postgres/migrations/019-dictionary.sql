BEGIN;
CREATE TABLE IF NOT EXISTS semora_meta.datasource_dictionary (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    datasource_id varchar(64) NOT NULL REFERENCES semora_meta.datasources(id) ON DELETE CASCADE,
    title text NOT NULL, table_name text, column_name text, original_name text,
    content text NOT NULL, pending boolean NOT NULL DEFAULT false,
    source_file text, source_location text, import_key text,
    created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (datasource_id, import_key)
);
GRANT SELECT,INSERT,UPDATE,DELETE ON semora_meta.datasource_dictionary TO :"api_role";
COMMIT;
