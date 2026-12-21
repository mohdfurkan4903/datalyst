-- TLS certificates, an SSH tunnel and cloud sign-in for a data source, kept as
-- JSON next to its address. Like the address, it is encrypted (as text) when
-- DATALYST_SECRET_KEY is set, so the column is text rather than jsonb.
ALTER TABLE data_sources ADD COLUMN connection_options text;
