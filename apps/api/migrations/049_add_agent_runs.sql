-- Migration: Add agent runs
-- Date: 2026-12-23
-- Description: Creates agent_workers, agent_runs and agent_run_turns, the queue
-- of work the user asks an agent to do on the user's own PC, and adds
-- note_attachments.run_id for the figures of a run (docs/design/agent-runs.md).
-- A worker on the PC claims a queued run through the Agent Gateway (scope
-- runs:execute), runs it, and reports the result; the user reads it in the web
-- UI and sends feedback, repeats it, or marks it done.
-- No browser role can write these tables: a row in agent_runs makes a program
-- run on the user's PC, so only the API, after checking the login, adds one.
-- Additive only: the API deployed before this migration does not know the
-- tables and keeps working. Apply it before deploying the API that serves
-- agent runs: that API reads note_attachments.run_id whenever it reads an
-- attachment, so uploads and signed image URLs fail without it.
-- Safe to apply twice: a manual application is not recorded in
-- schema_migrations, so the migration manager runs it again at startup.
-- The DO body is single-quoted (not $$) because the migration manager splits
-- statements on semicolons outside quotes.

DO '
BEGIN
    IF to_regclass(''public.users'') IS NULL THEN
        RAISE EXCEPTION ''Required table public.users is missing. Apply earlier migrations before 049_add_agent_runs.sql.'';
    END IF;
    IF to_regclass(''public.tasks'') IS NULL THEN
        RAISE EXCEPTION ''Required table public.tasks is missing. Apply earlier migrations before 049_add_agent_runs.sql.'';
    END IF;
    IF to_regclass(''public.agent_tokens'') IS NULL THEN
        RAISE EXCEPTION ''Required table public.agent_tokens is missing. Apply 035_add_agent_tokens.sql before 049_add_agent_runs.sql.'';
    END IF;
    IF to_regclass(''public.agent_proposals'') IS NULL THEN
        RAISE EXCEPTION ''Required table public.agent_proposals is missing. Apply 039_add_agent_proposals.sql before 049_add_agent_runs.sql.'';
    END IF;
    IF to_regclass(''public.note_attachments'') IS NULL THEN
        RAISE EXCEPTION ''Required table public.note_attachments is missing. Apply 046_add_note_attachments.sql before 049_add_agent_runs.sql.'';
    END IF;
    IF to_regprocedure(''public.update_updated_at_column()'') IS NULL THEN
        RAISE EXCEPTION ''Required function public.update_updated_at_column() is missing. Apply earlier migrations before 049_add_agent_runs.sql.'';
    END IF;
END
';

CREATE TABLE IF NOT EXISTS public.agent_workers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    token_id UUID REFERENCES public.agent_tokens(id) ON DELETE SET NULL,
    name VARCHAR(100) NOT NULL,
    version VARCHAR(50) NOT NULL,
    workspaces JSONB NOT NULL DEFAULT '[]'::jsonb,
    notice VARCHAR(500),
    last_seen_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_agent_workers_name_nonempty CHECK (char_length(name) >= 1),
    CONSTRAINT uq_agent_workers_token UNIQUE (token_id),
    CONSTRAINT uq_agent_workers_user_name UNIQUE (user_id, name)
);

CREATE TABLE IF NOT EXISTS public.agent_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    worker_id UUID NOT NULL,
    workspace VARCHAR(100) NOT NULL,
    repo VARCHAR(200) NOT NULL,
    task_id UUID REFERENCES public.tasks(id) ON DELETE SET NULL,
    project_id UUID,
    proposal_id UUID REFERENCES public.agent_proposals(id) ON DELETE SET NULL,
    parent_run_id UUID REFERENCES public.agent_runs(id) ON DELETE SET NULL,
    relation TEXT,
    parent_result_shared BOOLEAN,
    title VARCHAR(200) NOT NULL,
    spec JSONB NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    idempotency_key VARCHAR(200),
    max_cost_usd NUMERIC(8, 2) NOT NULL,
    base_commit VARCHAR(64),
    head_commit VARCHAR(64),
    branch VARCHAR(200),
    session_id VARCHAR(100),
    lease_id UUID,
    lease_expires_at TIMESTAMPTZ,
    cancel_requested_at TIMESTAMPTZ,
    progress JSONB NOT NULL DEFAULT '[]'::jsonb,
    total_cost_usd NUMERIC(10, 4) NOT NULL DEFAULT 0,
    closed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- NO ACTION, checked at the end of the statement, and not RESTRICT:
    -- deleting a user deletes the user's workers and runs in one statement,
    -- in either order, while a worker that has runs still cannot be deleted
    -- by itself.
    CONSTRAINT fk_agent_runs_worker FOREIGN KEY (worker_id)
        REFERENCES public.agent_workers(id) ON DELETE NO ACTION,
    CONSTRAINT ck_agent_runs_status CHECK (
        status IN ('queued', 'running', 'waiting_job', 'needs_input', 'review', 'failed', 'interrupted', 'done', 'cancelled')
    ),
    CONSTRAINT ck_agent_runs_relation CHECK (
        relation IS NULL OR relation IN ('replication', 'variation')
    ),
    CONSTRAINT ck_agent_runs_max_cost_positive CHECK (max_cost_usd > 0),
    CONSTRAINT ck_agent_runs_title_nonempty CHECK (char_length(title) >= 1),
    CONSTRAINT ck_agent_runs_leased CHECK (
        status NOT IN ('running', 'waiting_job')
        OR (lease_id IS NOT NULL AND lease_expires_at IS NOT NULL)
    ),
    CONSTRAINT uq_agent_runs_user_idempotency UNIQUE (user_id, idempotency_key)
);

-- The next queued run of a worker.
CREATE INDEX IF NOT EXISTS idx_agent_runs_worker_status_created
    ON public.agent_runs(worker_id, status, created_at);

-- The user's list and the count of runs waiting for the user.
CREATE INDEX IF NOT EXISTS idx_agent_runs_user_status_updated
    ON public.agent_runs(user_id, status, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_agent_runs_task
    ON public.agent_runs(task_id);

CREATE INDEX IF NOT EXISTS idx_agent_runs_parent
    ON public.agent_runs(parent_run_id);

CREATE TABLE IF NOT EXISTS public.agent_run_turns (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL REFERENCES public.agent_runs(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    kind TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    answer JSONB,
    outcome TEXT,
    question JSONB,
    result JSONB,
    facts JSONB,
    error_code TEXT,
    error_message TEXT,
    cost_usd NUMERIC(10, 4),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_agent_run_turns_seq CHECK (seq >= 1),
    CONSTRAINT ck_agent_run_turns_kind CHECK (
        kind IN ('initial', 'feedback', 'answer', 'resume')
    ),
    CONSTRAINT ck_agent_run_turns_outcome CHECK (
        outcome IS NULL
        OR outcome IN ('result', 'question', 'job_approval', 'error', 'interrupted', 'cancelled')
    ),
    CONSTRAINT ck_agent_run_turns_message_length CHECK (char_length(message) <= 8000),
    CONSTRAINT uq_agent_run_turns_run_seq UNIQUE (run_id, seq)
);

CREATE INDEX IF NOT EXISTS idx_agent_run_turns_user
    ON public.agent_run_turns(user_id);

ALTER TABLE public.note_attachments
    ADD COLUMN IF NOT EXISTS run_id UUID REFERENCES public.agent_runs(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_note_attachments_run
    ON public.note_attachments(run_id) WHERE run_id IS NOT NULL;

ALTER TABLE public.agent_workers ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.agent_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.agent_run_turns ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "agent_workers_own_rows" ON public.agent_workers;
CREATE POLICY "agent_workers_own_rows" ON public.agent_workers
    FOR SELECT
    TO authenticated
    USING (auth.uid()::text = user_id::text);

DROP POLICY IF EXISTS "agent_runs_own_rows" ON public.agent_runs;
CREATE POLICY "agent_runs_own_rows" ON public.agent_runs
    FOR SELECT
    TO authenticated
    USING (auth.uid()::text = user_id::text);

DROP POLICY IF EXISTS "agent_run_turns_own_rows" ON public.agent_run_turns;
CREATE POLICY "agent_run_turns_own_rows" ON public.agent_run_turns
    FOR SELECT
    TO authenticated
    USING (auth.uid()::text = user_id::text);

REVOKE ALL ON public.agent_workers FROM anon, authenticated;
REVOKE ALL ON public.agent_runs FROM anon, authenticated;
REVOKE ALL ON public.agent_run_turns FROM anon, authenticated;

GRANT SELECT ON public.agent_workers TO authenticated;
GRANT SELECT ON public.agent_run_turns TO authenticated;

-- Every column but lease_id, which only the worker that holds the run knows.
GRANT SELECT (
    id,
    user_id,
    worker_id,
    workspace,
    repo,
    task_id,
    project_id,
    proposal_id,
    parent_run_id,
    relation,
    parent_result_shared,
    title,
    spec,
    status,
    idempotency_key,
    max_cost_usd,
    base_commit,
    head_commit,
    branch,
    session_id,
    lease_expires_at,
    cancel_requested_at,
    progress,
    total_cost_usd,
    closed_at,
    created_at,
    updated_at
) ON public.agent_runs TO authenticated;

DROP TRIGGER IF EXISTS update_agent_workers_updated_at ON public.agent_workers;
CREATE TRIGGER update_agent_workers_updated_at
    BEFORE UPDATE ON public.agent_workers
    FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();

DROP TRIGGER IF EXISTS update_agent_runs_updated_at ON public.agent_runs;
CREATE TRIGGER update_agent_runs_updated_at
    BEFORE UPDATE ON public.agent_runs
    FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();

COMMENT ON TABLE public.agent_workers IS 'Programs on the user''s PCs that run agent runs';
COMMENT ON COLUMN public.agent_workers.workspaces IS 'Folders the worker may work in, by name and HumanCompiler project, as the worker reported them; never an absolute path';
COMMENT ON COLUMN public.agent_workers.notice IS 'Why the worker takes no runs now (monthly budget reached, no API credit), as it reported; NULL when it does';
COMMENT ON TABLE public.agent_runs IS 'Work the user asked an agent to do on a worker';
COMMENT ON COLUMN public.agent_runs.repo IS 'The one repository the run may change, relative to the workspace folder';
COMMENT ON COLUMN public.agent_runs.project_id IS 'Project the run belongs to; no foreign key, used for filtering only';
COMMENT ON COLUMN public.agent_runs.parent_result_shared IS 'For a repeated run, whether the agent was given the parent run''s result';
COMMENT ON COLUMN public.agent_runs.spec IS 'What was asked, with a copy of the task text at that time; never modified after creation';
COMMENT ON COLUMN public.agent_runs.max_cost_usd IS 'Limit of the API cost of one turn; the worker enforces it';
COMMENT ON COLUMN public.agent_runs.lease_id IS 'New on every claim; the worker must send it with every report';
COMMENT ON TABLE public.agent_run_turns IS 'One exchange of a run: what the user asked and what came back';
COMMENT ON COLUMN public.agent_run_turns.result IS 'What the agent wrote; its own claims';
COMMENT ON COLUMN public.agent_run_turns.facts IS 'What the worker measured: commits, files, time, tokens';
COMMENT ON COLUMN public.note_attachments.run_id IS 'The agent run whose figure this is; it is kept for as long as the run exists';
