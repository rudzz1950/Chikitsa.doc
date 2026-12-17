-- Unified PostgreSQL bootstrap (A16): database & extensions only.
-- Single authoritative migration history lives in backend/migrations/ (run `python -m backend.db`).

SELECT 'CREATE DATABASE hapi_fhir'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'hapi_fhir')\gexec

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp" WITH SCHEMA public;
