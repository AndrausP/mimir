CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS projects (
    id     serial PRIMARY KEY,
    scope  text NOT NULL CHECK (scope IN ('trabalho', 'pessoal')),
    name   text NOT NULL,
    path   text,
    UNIQUE (scope, name)
);

CREATE TABLE IF NOT EXISTS documents (
    id          bigserial PRIMARY KEY,
    project_id  int REFERENCES projects,
    scope       text NOT NULL CHECK (scope IN ('geral', 'trabalho', 'pessoal')),
    kind        text NOT NULL CHECK (kind IN ('regra', 'memoria', 'resumo', 'agente', 'conversa', 'arquivo')),
    key         text NOT NULL,          -- identidade estavel: caminho, sessao ou nome
    title       text NOT NULL,
    source_path text,                   -- de onde veio
    stored_path text,                   -- copia do original, relativa a dados/
    sha256      text NOT NULL,
    version     int NOT NULL DEFAULT 1,
    active      boolean NOT NULL DEFAULT true,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS documents_atual
    ON documents (kind, key, scope, coalesce(project_id, 0)) WHERE active;

CREATE TABLE IF NOT EXISTS document_chunks (
    id          bigserial PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
    ordinal     int NOT NULL,
    content     text NOT NULL,
    happened_at timestamptz,
    model       text,
    embedding   vector(768),            -- vazio ate o Ollama calcular
    search      tsvector GENERATED ALWAYS AS (to_tsvector('portuguese', content)) STORED,
    UNIQUE (document_id, ordinal)
);
CREATE INDEX IF NOT EXISTS document_chunks_search ON document_chunks USING gin (search);

CREATE TABLE IF NOT EXISTS memories (
    document_id   bigint PRIMARY KEY REFERENCES documents ON DELETE CASCADE,
    memory_type   text NOT NULL CHECK (memory_type IN ('decisao', 'erro', 'preferencia', 'fato', 'referencia')),
    content       text NOT NULL,
    superseded_by bigint REFERENCES documents
);

-- texto integral das conversas: sobrevive a limpeza de 30 dias do Claude Code
CREATE TABLE IF NOT EXISTS messages (
    uuid       text PRIMARY KEY,
    project_id int NOT NULL REFERENCES projects,
    session_id text NOT NULL,
    role       text NOT NULL,
    sent_at    timestamptz NOT NULL,
    content    text NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_sessao ON messages (session_id, sent_at);
CREATE INDEX IF NOT EXISTS messages_projeto ON messages (project_id, sent_at);

CREATE TABLE IF NOT EXISTS ingested_files (
    path  text PRIMARY KEY,
    size  bigint NOT NULL,
    mtime double precision NOT NULL
);
