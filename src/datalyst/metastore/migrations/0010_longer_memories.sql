-- Room for a formula written out in full.
ALTER TABLE memories DROP CONSTRAINT IF EXISTS memories_text_check;
ALTER TABLE memories ADD CONSTRAINT memories_text_check
    CHECK (char_length(text) BETWEEN 1 AND 1000);
