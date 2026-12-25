-- Migration: Add commitment to goals and tasks
-- Date: 2026-12-25
-- Description: Marks goals and tasks as required, optional or stretch, so the
-- timeline can project the completion of the required work on its own.
-- Existing goals and tasks become required, which keeps their schedule as it is.
-- Apply before deploying the API that reads these columns.

ALTER TABLE public.goals
    ADD COLUMN IF NOT EXISTS commitment VARCHAR(20) NOT NULL DEFAULT 'required';

ALTER TABLE public.tasks
    ADD COLUMN IF NOT EXISTS commitment VARCHAR(20) NOT NULL DEFAULT 'required';

ALTER TABLE public.goals DROP CONSTRAINT IF EXISTS goals_commitment_check;
ALTER TABLE public.goals
    ADD CONSTRAINT goals_commitment_check
    CHECK (commitment IN ('required', 'optional', 'stretch'));

ALTER TABLE public.tasks DROP CONSTRAINT IF EXISTS tasks_commitment_check;
ALTER TABLE public.tasks
    ADD CONSTRAINT tasks_commitment_check
    CHECK (commitment IN ('required', 'optional', 'stretch'));

COMMENT ON COLUMN public.goals.commitment IS 'required, optional or stretch';
COMMENT ON COLUMN public.tasks.commitment IS 'required, optional or stretch. A task is at most as firm as its goal';
