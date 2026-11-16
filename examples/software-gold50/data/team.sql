-- Team and ownership database for the golden domain (decision 80): tabular facts that join with the prose.
-- Text so it diffs; `owler demo` and `owler smoke` load it into a throwaway SQLite file and run `ingest-db` on it.
-- Handles match the issue and commit authors; component names match the ADRs.
CREATE TABLE teams (team_id TEXT PRIMARY KEY, name TEXT NOT NULL, lead TEXT);
CREATE TABLE people (handle TEXT PRIMARY KEY, full_name TEXT NOT NULL, team_id TEXT REFERENCES teams, joined DATE);
CREATE TABLE ownership (component TEXT PRIMARY KEY, team_id TEXT NOT NULL REFERENCES teams, since DATE);

INSERT INTO teams VALUES
  ('platform', 'Platform', 'alice'),
  ('data', 'Data', 'erin'),
  ('devex', 'Developer Experience', 'frank');

INSERT INTO people VALUES
  ('alice', 'Alice Moreau', 'platform', '2024-02-01'),
  ('bob', 'Bob Okafor', 'platform', '2024-03-15'),
  ('grace', 'Grace Lindqvist', 'platform', '2024-09-02'),
  ('judy', 'Judy Tanaka', 'platform', '2025-01-20'),
  ('erin', 'Erin Castillo', 'data', '2024-02-01'),
  ('dave', 'Dave Novak', 'data', '2024-05-06'),
  ('ivan', 'Ivan Petrov', 'data', '2024-11-11'),
  ('ken', 'Ken Adeyemi', 'data', '2025-03-03'),
  ('frank', 'Frank Weber', 'devex', '2024-04-08'),
  ('carol', 'Carol Duarte', 'devex', '2024-06-17'),
  ('heidi', 'Heidi Larsen', 'devex', '2024-10-01'),
  ('mei', 'Mei Chen', 'devex', '2025-02-10'),
  ('lucia', 'Lucía Fernández', NULL, '2025-06-30');   -- contractor: no team, so no memberOf fact

INSERT INTO ownership VALUES
  ('Storage layer', 'data', '2024-03-01'),
  ('Ingestion service', 'data', '2024-03-01'),
  ('Query engine', 'data', '2024-03-01'),
  ('Parquet exporter', 'data', '2024-07-15'),
  ('Snapshot scheduler', 'data', '2024-07-15'),
  ('Mapper registry', 'platform', '2024-03-01'),
  ('Gate', 'platform', '2024-03-01'),
  ('Embedding service', 'platform', '2024-05-20'),
  ('Model gateway', 'platform', '2024-08-05'),
  ('MCP server', 'devex', '2024-04-10'),
  ('CLI', 'devex', '2024-04-10'),
  ('Review queue', 'devex', '2024-09-09');
