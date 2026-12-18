CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    number INTEGER NOT NULL UNIQUE,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    preference TEXT CHECK (preference IN ('ask', 'answer', 'none')),
    chatbot_use TEXT CHECK (chatbot_use IN ('daily', 'weekly', 'monthly', 'rarely'))
);

CREATE TABLE conversations (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    position INTEGER NOT NULL CHECK (position BETWEEN 1 AND 4),
    scenario INTEGER NOT NULL CHECK (scenario BETWEEN 1 AND 4),
    card TEXT NOT NULL CHECK (card IN ('vague', 'detailed')),
    condition TEXT NOT NULL CHECK (condition IN ('baseline', 'gricean-prompted', 'brief-prompted', 'reranked')),
    done_at TEXT,
    UNIQUE (session_id, position)
);

-- quantity: 1 far too little, 3 just right, 5 far too much.
-- missing, unneeded, extra_questions, guessed: 1 none, 2 some, 3 a lot.
-- helpful: 1 not at all, 5 extremely.
CREATE TABLE ratings (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL UNIQUE REFERENCES conversations(id),
    quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 5),
    missing INTEGER NOT NULL CHECK (missing BETWEEN 1 AND 3),
    unneeded INTEGER NOT NULL CHECK (unneeded BETWEEN 1 AND 3),
    extra_questions INTEGER NOT NULL CHECK (extra_questions BETWEEN 1 AND 3),
    guessed INTEGER NOT NULL CHECK (guessed BETWEEN 1 AND 3),
    read_all TEXT NOT NULL CHECK (read_all IN ('yes', 'no')),
    helpful INTEGER NOT NULL CHECK (helpful BETWEEN 1 AND 5),
    comment TEXT,
    created_at TEXT NOT NULL
);

-- prompt_tokens and completion_tokens are summed over every model call behind an assistant reply,
-- including the reranker's candidates and judge calls. They are empty for user messages.
CREATE TABLE messages (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id),
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    model TEXT,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE candidates (
    id INTEGER PRIMARY KEY,
    message_id INTEGER NOT NULL REFERENCES messages(id),
    kind TEXT NOT NULL CHECK (kind IN ('question', 'short', 'medium', 'long')),
    content TEXT NOT NULL,
    chosen INTEGER NOT NULL CHECK (chosen IN (0, 1))
);

CREATE TABLE judge_calls (
    id INTEGER PRIMARY KEY,
    message_id INTEGER NOT NULL REFERENCES messages(id),
    shown_order TEXT NOT NULL,
    answer TEXT NOT NULL CHECK (answer IN ('A', 'B', 'C', 'D')),
    created_at TEXT NOT NULL
);
