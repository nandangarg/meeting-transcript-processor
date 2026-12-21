PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------- people
CREATE TABLE IF NOT EXISTS people (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL UNIQUE,          -- canonical "First Last"
    first   TEXT NOT NULL,
    last    TEXT,
    is_me   INTEGER NOT NULL DEFAULT 0
);

-- Raw speaker strings seen in transcripts -> person ("Aber, Mike" -> Mike Aber)
CREATE TABLE IF NOT EXISTS person_aliases (
    alias     TEXT PRIMARY KEY,
    person_id INTEGER NOT NULL REFERENCES people(id)
);

-- -------------------------------------------------------------- meetings
CREATE TABLE IF NOT EXISTS meetings (
    id                INTEGER PRIMARY KEY,
    original_filename TEXT NOT NULL UNIQUE,
    current_filename  TEXT NOT NULL,
    file_sha256       TEXT NOT NULL,        -- raw bytes
    content_hash      TEXT NOT NULL,        -- cleaned text; catches same content in .md vs .txt
    duplicate_of      INTEGER REFERENCES meetings(id),
    captured_at       TEXT,                 -- from header / filename, as written (looks like UTC)
    meeting_date      TEXT,                 -- YYYY-MM-DD, taken from captured_at
    first_utt_time    TEXT,                 -- clock time of first utterance (looks like US Eastern)
    last_utt_time     TEXT,
    duration_min      INTEGER,
    title             TEXT,
    title_source      TEXT,                 -- filename | rule | llm | user
    title_confidence  TEXT,                 -- high | medium | low
    summary           TEXT,                 -- filled by LLM step
    quality_flags     TEXT,                 -- comma list: duplicate,tiny,noisy
    raw_words         INTEGER,
    clean_words       INTEGER,
    ingested_at       TEXT NOT NULL DEFAULT (datetime('now')),
    processed_at      TEXT                  -- set when LLM extraction has run
);
CREATE INDEX IF NOT EXISTS idx_meetings_date ON meetings(meeting_date);
CREATE INDEX IF NOT EXISTS idx_meetings_hash ON meetings(content_hash);

CREATE TABLE IF NOT EXISTS meeting_participants (
    meeting_id      INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    person_id       INTEGER NOT NULL REFERENCES people(id),
    utterance_count INTEGER NOT NULL,
    word_count      INTEGER NOT NULL,
    PRIMARY KEY (meeting_id, person_id)
);

CREATE TABLE IF NOT EXISTS utterances (
    id         INTEGER PRIMARY KEY,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    seq        INTEGER NOT NULL,
    person_id  INTEGER REFERENCES people(id),   -- NULL = unknown speaker
    clock_time TEXT,
    text       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_utt_meeting ON utterances(meeting_id, seq);

CREATE VIRTUAL TABLE IF NOT EXISTS utterances_fts USING fts5(
    text, content='utterances', content_rowid='id', tokenize='porter unicode61'
);

-- ------------------------------------------- LLM-populated (later steps)
CREATE TABLE IF NOT EXISTS decisions (
    id         INTEGER PRIMARY KEY,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    text       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS action_items (
    id                 INTEGER PRIMARY KEY,
    text               TEXT NOT NULL,              -- canonical wording
    owner_id           INTEGER REFERENCES people(id),
    counterpart_id     INTEGER REFERENCES people(id),  -- main other person / topic anchor
    status             TEXT NOT NULL DEFAULT 'open'
                       CHECK (status IN ('open','in_progress','done','dropped')),
    due_date           TEXT,
    first_meeting_id   INTEGER REFERENCES meetings(id),
    last_meeting_id    INTEGER REFERENCES meetings(id),
    mention_count      INTEGER NOT NULL DEFAULT 1,
    external_system    TEXT,                       -- e.g. the task tool you integrate with
    external_task_id   TEXT,
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at         TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_actions_status ON action_items(status);

-- Every time an action item shows up in a meeting (this is the "repeated over time" signal)
CREATE TABLE IF NOT EXISTS action_mentions (
    id         INTEGER PRIMARY KEY,
    action_id  INTEGER NOT NULL REFERENCES action_items(id) ON DELETE CASCADE,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('new','repeated','progress','completed','dropped')),
    quote      TEXT,
    confirmed  INTEGER NOT NULL DEFAULT 0,         -- 0 = LLM proposal, 1 = user approved
    UNIQUE (action_id, meeting_id, kind)
);

CREATE TABLE IF NOT EXISTS status_history (
    id         INTEGER PRIMARY KEY,
    action_id  INTEGER NOT NULL REFERENCES action_items(id) ON DELETE CASCADE,
    old_status TEXT,
    new_status TEXT NOT NULL,
    changed_at TEXT NOT NULL DEFAULT (datetime('now')),
    changed_by TEXT NOT NULL,                      -- llm | user | api
    meeting_id INTEGER REFERENCES meetings(id),
    evidence   TEXT
);

-- --------------------------------------------------------------- audit
CREATE TABLE IF NOT EXISTS rename_log (
    id          INTEGER PRIMARY KEY,
    meeting_id  INTEGER NOT NULL REFERENCES meetings(id),
    old_name    TEXT NOT NULL,
    new_name    TEXT NOT NULL,
    renamed_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
