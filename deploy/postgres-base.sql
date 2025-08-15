-- Database bootstrap only. backend.db owns every clinical table.
SELECT 'CREATE DATABASE hapi_fhir' WHERE NOT EXISTS (
    SELECT 1 FROM pg_database WHERE datname = 'hapi_fhir'
) \gexec
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;

