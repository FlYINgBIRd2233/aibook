CREATE TABLE IF NOT EXISTS writing_works (
  work_id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  channel TEXT NOT NULL CHECK(channel IN ('male','female')),
  genre TEXT NOT NULL,
  original_category TEXT NOT NULL,
  strategy TEXT NOT NULL CHECK(strategy IN ('heat','robust','innovation','explore')),
  configuration_json TEXT NOT NULL,
  model_name TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_writing_works_updated ON writing_works(updated_at DESC);
