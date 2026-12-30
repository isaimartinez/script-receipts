CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS sources (
  id          text PRIMARY KEY CHECK (id ~ '^[a-z0-9]+(-[a-z0-9]+)*$'),
  title       text NOT NULL,
  authors     text NOT NULL,
  url         text NOT NULL CHECK (url ~ '^https?://'),
  read_on     date NOT NULL,
  language    text NOT NULL CHECK (language IN ('en', 'es')),
  license     text NOT NULL CHECK (license <> ''),
  license_url text,
  text_public boolean NOT NULL DEFAULT false,  -- can its text be shown in public
  sha256      text NOT NULL UNIQUE,
  file        text NOT NULL,
  fixes       jsonb NOT NULL DEFAULT '{}',
  approved_by text,
  approved_at timestamptz,
  CHECK ((approved_by IS NULL) = (approved_at IS NULL))
);

CREATE TABLE IF NOT EXISTS pages (
  source_id text NOT NULL REFERENCES sources ON DELETE CASCADE,
  page      int  NOT NULL,                     -- of the file, from 1
  label     text,                              -- the number printed on it
  original  text NOT NULL,
  corrected text NOT NULL,
  suspects  jsonb NOT NULL DEFAULT '[]',
  PRIMARY KEY (source_id, page)
);

CREATE TABLE IF NOT EXISTS fragments (
  id        text PRIMARY KEY,
  source_id text NOT NULL,
  page      int  NOT NULL,
  start_at  int  NOT NULL,
  end_at    int  NOT NULL,
  text      text NOT NULL,
  words     tsvector NOT NULL,
  meaning   vector(384) NOT NULL,
  FOREIGN KEY (source_id, page) REFERENCES pages ON DELETE CASCADE
);
-- Its figures and months, so "nueve" finds "9". See figures.py.
ALTER TABLE fragments ADD COLUMN IF NOT EXISTS marks text[];
CREATE INDEX IF NOT EXISTS fragments_words ON fragments USING gin (words);

-- What a person saw in the image of the page, for a figure that looks badly read.
CREATE TABLE IF NOT EXISTS figures_seen (
  source_id text NOT NULL,
  page      int  NOT NULL,
  read_as   text NOT NULL,
  really    text NOT NULL,
  seen_by   text NOT NULL,
  seen_at   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (source_id, page, read_as),
  FOREIGN KEY (source_id, page) REFERENCES pages ON DELETE CASCADE
);

-- Only money. A row starts with its worst case, and ends with what it really cost.
CREATE TABLE IF NOT EXISTS ledger (
  id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  at        timestamptz NOT NULL DEFAULT now(),
  purpose   text NOT NULL,
  model     text NOT NULL,
  reserved  numeric(12, 6) NOT NULL CHECK (reserved >= 0),
  spent     numeric(12, 6) CHECK (spent >= 0),
  tokens    jsonb NOT NULL DEFAULT '{}'
);
