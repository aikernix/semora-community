package main

import (
	"context"
	"os"
	"testing"
)

func TestTableScopeFiltersObjectsRelationsAndMetricsAcrossSources(t *testing.T) {
	full := sourceOntology()
	full.Objects[0].Metadata = map[string]any{"sourceTableId": "public.customers"}
	full.Objects = append(full.Objects, ObjectClass{Name: "active", Table: "other", DataSourceID: "a"})
	full.Metrics = []Metric{{Name: "sum", Grain: "balance", Expression: "SUM(client.amount)"}}
	full.DefaultFilters = []DefaultFilter{{Field: "client.amount", Operator: "eq"}}
	scoped := projectTableScope(full, map[string]map[string]bool{"a": {"other": true}, "b": {"balances": true}})
	if len(scoped.Objects) != 2 || scoped.Objects[0].Name != "balance" || len(scoped.Relations) != 0 ||
		len(scoped.Metrics) != 0 || len(scoped.DefaultFilters) != 0 {
		t.Fatalf("out-of-scope definitions are visible: %+v", scoped)
	}
	reopened := projectTableScope(full, map[string]map[string]bool{"a": {"other": true, "public.customers": true}})
	if len(reopened.Objects) != 3 || len(reopened.Relations) != 1 || len(reopened.Metrics) != 1 {
		t.Fatalf("scope changes discarded historical definitions: %+v", reopened)
	}
}

func TestPublishedScopeChangesWithoutRewritingHistoricalSnapshot(t *testing.T) {
	dsn := os.Getenv("ONTOLOGY_TEST_DATABASE_URL")
	if dsn == "" {
		t.Skip("requires disposable ONTOLOGY_TEST_DATABASE_URL")
	}
	ctx := context.Background()
	if err := migrateStore(ctx, dsn, false); err != nil {
		t.Fatal(err)
	}
	store, err := newStore(dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer store.db.Close()
	full := sourceOntology()
	full.Domain = "table_scope_test"
	if _, err = store.createDomain(ctx, full.Domain, "Scope test"); err != nil {
		t.Fatal(err)
	}
	if _, err = store.saveEffective(ctx, full); err != nil {
		t.Fatal(err)
	}
	archived, err := store.latestSnapshot(ctx, full.Domain)
	if err != nil {
		t.Fatal(err)
	}
	for _, statement := range []string{
		"CREATE SCHEMA IF NOT EXISTS semora_meta",
		"CREATE TABLE IF NOT EXISTS semora_meta.datasource_relationship_scopes (datasource_id text PRIMARY KEY, table_ids text[])",
		"INSERT INTO semora_meta.datasource_relationship_scopes VALUES ('a', ARRAY['some_other_table'])",
	} {
		if _, err = store.db.ExecContext(ctx, statement); err != nil {
			t.Fatal(err)
		}
	}
	defer store.db.ExecContext(ctx, "DELETE FROM semora_meta.datasource_relationship_scopes WHERE datasource_id='a'")
	scoped, err := store.scopedSnapshot(ctx, archived)
	if err != nil || len(scoped.Ontology.Objects) != 1 || len(scoped.Ontology.Relations) != 0 ||
		scoped.ContentHash == archived.ContentHash {
		t.Fatalf("unexpected effective snapshot: %+v, %v", scoped, err)
	}
	if _, err = store.db.ExecContext(ctx, "UPDATE semora_meta.datasource_relationship_scopes SET table_ids=ARRAY['customers'] WHERE datasource_id='a'"); err != nil {
		t.Fatal(err)
	}
	reopened, err := store.scopedSnapshot(ctx, archived)
	if err != nil || len(reopened.Ontology.Relations) != 1 || reopened.ContentHash != archived.ContentHash {
		t.Fatalf("reselecting table did not restore original relation: %+v, %v", reopened, err)
	}
}
