-- Rollback: Remove commitment from goals and tasks
-- Roll back to an API without the columns first. Which goals and tasks were
-- optional or stretch is lost.

ALTER TABLE public.goals
    DROP COLUMN IF EXISTS commitment;

ALTER TABLE public.tasks
    DROP COLUMN IF EXISTS commitment;
