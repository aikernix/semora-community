package main

import (
	"context"
	"database/sql"
	"os"
	"testing"
)

func TestScannedNamesAreOpaqueAndLogicalIdentifiersStayStrict(t *testing.T) {
	value := sourceOntology()
	obj := &value.Objects[0]
	obj.Metadata = map[string]any{"sourcePackageId": obj.DataSourceID, "sourceTableId": obj.Table}
	for _, name := range []string{"Account owner", "item-2", "成本（元）", "Change ($m.)", "1. ratio %"} {
		obj.Properties[1].Column = name
		if _, err := preparePublication(value); err != nil {
			t.Fatalf("scanned column %q: %v", name, err)
		}
	}
	for _, name := range []string{" ", "\x00", "line\nbreak"} {
		obj.Properties[1].Column = name
		if len(validateMappings(value)) == 0 {
			t.Errorf("accepted invalid physical name %q", name)
		}
	}
	obj.Properties[1].Column = "quoted column"
	obj.Properties[1].Name = "bad name"
	if len(validateMappings(value)) == 0 {
		t.Fatal("logical identifiers must remain strict")
	}
	obj.Properties[1].Name = "amount"
	obj.Metadata = nil
	if len(validateMappings(value)) == 0 {
		t.Fatal("an unverified custom mapping bypassed the identifier policy")
	}
}

func TestQuotedColumnMustMatchSameScannedTable(t *testing.T) {
	dsn := os.Getenv("ONTOLOGY_TEST_DATABASE_URL")
	if dsn == "" {
		t.Skip("requires disposable database")
	}
	db, err := sql.Open("pgx", dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	tx, err := db.Begin()
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback()
	for _, stmt := range []string{
		`CREATE SCHEMA IF NOT EXISTS semora_meta`,
		`CREATE TABLE IF NOT EXISTS semora_meta.datasource_tables(datasource_id text,table_id text)`,
		`ALTER TABLE semora_meta.datasource_tables ADD COLUMN IF NOT EXISTS columns jsonb`,
		`INSERT INTO semora_meta.datasource_tables (datasource_id,table_id,columns)
		 VALUES ('quoted','a','[{"name":"Unit price","type":"number"},{"name":"Qty."}]'),
		        ('quoted','b','[{"name":"Other field"}]')`,
	} {
		if _, err := tx.Exec(stmt); err != nil {
			t.Fatal(err)
		}
	}
	obj := ObjectClass{Metadata: map[string]any{"sourceTableId": "a"},
		Properties: []Property{{Column: "Unit price"}, {Column: "Qty."}}}
	if err := verifyQuotedColumns(context.Background(), tx, "quoted", []ObjectClass{obj}); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"unit price", "Other field", "Unit price; SELECT 1"} {
		obj.Properties[0].Column = name
		if err := verifyQuotedColumns(context.Background(), tx, "quoted", []ObjectClass{obj}); err == nil {
			t.Errorf("accepted a column missing from the scanned table: %q", name)
		}
	}
}
