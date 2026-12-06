-- =====================================================================================================================
-- 0009  Global feature controls for Admin > Platform settings
--
-- Three switches next to the existing platform_settings columns. All default to ON so nothing changes until the super admin
-- turns one off. They are read by the backend (service role) on every relevant request (cached for a few seconds), and are
-- written only by the super-admin API: users can read the row but cannot update it (see 0001: no update grant, no policy).
-- =====================================================================================================================
alter table public.platform_settings
  add column if not exists ai_analyst_enabled     boolean not null default true,
  add column if not exists report_export_enabled  boolean not null default true,
  add column if not exists demo_enabled           boolean not null default true;
