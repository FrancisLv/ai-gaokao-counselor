CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

DO $$
DECLARE
  vector_major INTEGER;
  vector_minor INTEGER;
BEGIN
  SELECT
    split_part(extversion, '.', 1)::INTEGER,
    split_part(extversion, '.', 2)::INTEGER
  INTO vector_major, vector_minor
  FROM pg_extension
  WHERE extname = 'vector';

  IF vector_major IS NULL
     OR vector_major < 0
     OR (vector_major = 0 AND vector_minor < 8) THEN
    RAISE EXCEPTION 'PostgreSQL integration requires pgvector >= 0.8';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'
  ) THEN
    RAISE EXCEPTION 'PostgreSQL integration requires pg_trgm';
  END IF;
END
$$;
