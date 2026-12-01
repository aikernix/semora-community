package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5/pgconn"
)

// The full configuration and publication remain available to editors and to
// pinned queries. Scope is applied when exposing the effective catalog.
func scopeOntology(ctx context.Context, q packageReader, value Ontology) (Ontology, error) {
	scopes := map[string]map[string]bool{}
	for _, object := range value.Objects {
		sid := object.DataSourceID
		if sid == "" {
			sid = value.DataSourceID
		}
		if sid == "" {
			continue
		}
		if _, ok := scopes[sid]; ok {
			continue
		}
		var raw []byte
		err := q.QueryRowContext(ctx, `SELECT to_json(table_ids) FROM semora_meta.datasource_relationship_scopes WHERE datasource_id=$1`, sid).Scan(&raw)
		if errors.Is(err, sql.ErrNoRows) {
			scopes[sid] = nil
			continue
		}
		if err != nil {
			var pgErr *pgconn.PgError
			if errors.As(err, &pgErr) && pgErr.Code == "42P01" {
				return value, nil // Standalone installations without the scope migration.
			}
			return Ontology{}, err
		}
		var ids []string
		if err = json.Unmarshal(raw, &ids); err != nil {
			return Ontology{}, err
		}
		selected := map[string]bool{}
		for _, id := range ids {
			selected[id] = true
		}
		scopes[sid] = selected
	}
	return projectTableScope(value, scopes), nil
}

func projectTableScope(value Ontology, scopes map[string]map[string]bool) Ontology {
	objects := make([]ObjectClass, 0, len(value.Objects))
	for _, object := range value.Objects {
		sid := object.DataSourceID
		if sid == "" {
			sid = value.DataSourceID
		}
		id, _ := object.Metadata["sourceTableId"].(string)
		if id == "" {
			id = object.Table
		}
		if scope := scopes[sid]; scope == nil || scope[id] {
			objects = append(objects, object)
		}
	}
	if len(objects) == len(value.Objects) {
		return value
	}
	value.Objects = objects
	if len(objects) != 0 {
		defaultVisible := false
		for _, object := range objects {
			if object.DataSourceID == "" || object.DataSourceID == value.DataSourceID {
				defaultVisible = true
				break
			}
		}
		if !defaultVisible {
			value.DataSourceID = objects[0].DataSourceID
		}
	}
	result := pruneInvalidReferences(value)
	// The archived metric definitions can refer to tables outside the scope.
	// Keep them in storage and omit them from the effective catalog.
	if result.Metadata != nil {
		result.Metadata = copyMetadata(result.Metadata)
		delete(result.Metadata, "unavailableMetrics")
	}
	return result
}

func (s *Store) scopedSnapshot(ctx context.Context, snapshot Snapshot) (Snapshot, error) {
	value, err := scopeOntology(ctx, s.db, snapshot.Ontology)
	if err != nil {
		return Snapshot{}, err
	}
	if len(value.Objects) != len(snapshot.Ontology.Objects) {
		scoped, err := configurationSnapshot(value)
		if err != nil {
			return Snapshot{}, err
		}
		snapshot.Ontology, snapshot.ContentHash = scoped.Ontology, scoped.ContentHash
		snapshot.WrenArtifact = nil
	}
	return snapshot, nil
}
