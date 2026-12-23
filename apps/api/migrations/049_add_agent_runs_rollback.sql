-- Rollback: Remove agent runs
-- Run this after rolling back to the API without agent runs, and after
-- stopping the workers.
-- Runs, their turns and results are deleted with the tables. Results already
-- written to a note are kept, and so are the figures those notes show; the
-- API's cleanup job then deletes the files of the other figures, which no note
-- refers to.

DROP INDEX IF EXISTS public.idx_note_attachments_run;
ALTER TABLE public.note_attachments DROP COLUMN IF EXISTS run_id;

DROP TABLE IF EXISTS public.agent_run_turns;
DROP TABLE IF EXISTS public.agent_runs;
DROP TABLE IF EXISTS public.agent_workers;
