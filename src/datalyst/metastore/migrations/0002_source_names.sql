-- Data sources can be named in any script. What a name may look like is decided when
-- it is chosen (datalyst.core.names); this only keeps out what could never be right.
ALTER TABLE data_sources
    DROP CONSTRAINT data_sources_name_check,
    ADD CONSTRAINT data_sources_name_check
        CHECK (char_length(name) BETWEEN 1 AND 63 AND name !~ '[[:space:]]');
