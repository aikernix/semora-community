\set ON_ERROR_STOP on
-- The cluster administrator is only used for initialization and maintenance.
CREATE ROLE semora LOGIN PASSWORD 'semora';
CREATE DATABASE semora_business OWNER semora;
\connect semora_business
\ir /opt/semora/01-business.sql
REVOKE CONNECT ON DATABASE semora_business FROM PUBLIC;
GRANT CONNECT ON DATABASE semora_business TO semora;

\getenv knowledge_password KNOWLEDGE_DB_PASSWORD
CREATE ROLE semora_knowledge LOGIN PASSWORD :'knowledge_password' CONNECTION LIMIT 32;
CREATE DATABASE semora_knowledge OWNER semora_knowledge;
REVOKE ALL ON DATABASE semora_knowledge FROM PUBLIC;
ALTER DATABASE semora_knowledge SET search_path = public, paradedb;
\connect semora_knowledge
CREATE EXTENSION "uuid-ossp";
CREATE EXTENSION vector;
CREATE EXTENSION pg_trgm;
CREATE EXTENSION pg_search;
