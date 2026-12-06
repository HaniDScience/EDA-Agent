-- =====================================================================================================================
-- 0001  Profiles, platform settings, signup guard
--
-- Supabase Auth owns credentials (auth.users). `profiles` is the application's view of a user and the ONLY place roles
-- and account status live. Nothing a browser can send (signup fields, user_metadata) can change them.
-- Apply with the Supabase CLI (`supabase db push`) or paste into the SQL editor, in order.
-- =====================================================================================================================
create extension if not exists citext;

-- ---------------------------------------------------------------------------------------------------------- settings
create table if not exists public.platform_settings (
  id                          smallint primary key default 1 check (id = 1),          -- exactly one row
  registration_enabled        boolean  not null default true,
  google_auth_enabled         boolean  not null default true,
  max_upload_mb               integer  not null default 200 check (max_upload_mb between 1 and 5000),
  default_storage_quota_mb    integer  not null default 2000 check (default_storage_quota_mb >= 0),
  online_timeout_seconds      integer  not null default 300 check (online_timeout_seconds between 30 and 86400),
  maintenance_mode            boolean  not null default false,
  maintenance_message         text     not null default 'EDA Analyst is undergoing maintenance. Please try again shortly.',
  account_deletion_grace_days integer  not null default 30 check (account_deletion_grace_days between 0 and 365),
  activity_log_retention_days integer  not null default 365 check (activity_log_retention_days between 7 and 3650),
  updated_by                  uuid,
  updated_at                  timestamptz not null default now()
);
insert into public.platform_settings (id) values (1) on conflict do nothing;

-- -------------------------------------------------------------------------------------------------------- profiles
create table if not exists public.profiles (
  id                        uuid primary key references auth.users (id) on delete cascade,
  email                     citext not null unique,
  full_name                 text   not null default '' check (char_length(full_name) <= 200),
  role                      text   not null default 'client' check (role in ('admin', 'client')),
  status                    text   not null default 'active' check (status in ('active', 'suspended', 'deleted')),
  auth_provider             text,
  suspended_at              timestamptz,
  suspended_reason          text check (char_length(suspended_reason) <= 500),
  deletion_requested_at     timestamptz,
  deletion_scheduled_for    timestamptz,                    -- end of the grace period; a retention job purges after this
  storage_quota_bytes       bigint check (storage_quota_bytes is null or storage_quota_bytes >= 0),  -- null = platform default
  last_seen_at              timestamptz,                    -- last application heartbeat / request
  last_meaningful_at        timestamptz,                    -- last upload, analysis, AI question, report or share (not page views)
  created_at                timestamptz not null default now(),
  updated_at                timestamptz not null default now()
);
create index if not exists profiles_created_idx   on public.profiles (created_at desc);
create index if not exists profiles_status_idx    on public.profiles (status);
create index if not exists profiles_last_seen_idx on public.profiles (last_seen_at desc nulls last);

-- ----------------------------------------------------------------------------------------------- helper predicates
-- SECURITY DEFINER so policies on other tables can call them without recursive RLS evaluation.
create or replace function public.current_user_active() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from public.profiles where id = auth.uid() and status = 'active')
$$;

create or replace function public.is_admin() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from public.profiles where id = auth.uid() and role = 'admin' and status = 'active')
$$;

-- The caller's email, but only when Supabase Auth has confirmed it (invitations must never match an unverified address).
create or replace function public.my_verified_email() returns citext
language sql stable security definer set search_path = public as $$
  select u.email::citext from auth.users u where u.id = auth.uid() and u.email_confirmed_at is not null
$$;

create or replace function public.touch_updated_at() returns trigger language plpgsql as $$
begin new.updated_at := now(); return new; end $$;

create trigger profiles_touch before update on public.profiles for each row execute function public.touch_updated_at();

-- ------------------------------------------------------------------------------------------------- signup trigger
-- Creates the profile for every new auth user and enforces the platform's signup settings, because signup goes from the
-- browser straight to Supabase Auth and never passes through our backend.
--   * role is ALWAYS 'client'; user_metadata (which the signing-up user controls) is only read for the display name.
--   * accounts created by an administrator through the admin API carry raw_app_meta_data.created_by_admin = true
--     (app_metadata cannot be set by a public signup) and are allowed even when registration is closed.
create or replace function public.handle_new_user() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  s public.platform_settings;
  provider text := coalesce(new.raw_app_meta_data ->> 'provider', 'email');
  by_admin boolean := coalesce((new.raw_app_meta_data ->> 'created_by_admin')::boolean, false);
begin
  select * into s from public.platform_settings where id = 1;
  if not by_admin then
    if not s.registration_enabled then
      raise exception 'registration_disabled' using errcode = 'P0001', hint = 'New registrations are currently closed.';
    end if;
    if provider = 'google' and not s.google_auth_enabled then
      raise exception 'google_auth_disabled' using errcode = 'P0001', hint = 'Google sign-in is currently disabled.';
    end if;
  end if;
  insert into public.profiles (id, email, full_name, auth_provider)
  values (new.id, new.email, left(coalesce(new.raw_user_meta_data ->> 'full_name', new.raw_user_meta_data ->> 'name', ''), 200), provider);
  return new;
end $$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created after insert on auth.users for each row execute function public.handle_new_user();

-- Keep the profile email in step with Auth (e.g. after an email change).
create or replace function public.sync_profile_email() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if new.email is distinct from old.email then update public.profiles set email = new.email where id = new.id; end if;
  return new;
end $$;
drop trigger if exists on_auth_user_email_changed on auth.users;
create trigger on_auth_user_email_changed after update of email on auth.users for each row execute function public.sync_profile_email();

-- Backfill users that existed before this migration (never admins).
insert into public.profiles (id, email, full_name, auth_provider)
select u.id, u.email, left(coalesce(u.raw_user_meta_data ->> 'full_name', ''), 200), coalesce(u.raw_app_meta_data ->> 'provider', 'email')
from auth.users u on conflict (id) do nothing;

-- ---------------------------------------------------------------------------------------------------------- RLS
alter table public.profiles          enable row level security;
alter table public.platform_settings enable row level security;
alter table public.profiles          force row level security;

-- Supabase grants new tables to anon/authenticated by default. Start from nothing and grant only what is needed.
revoke all on public.profiles, public.platform_settings from anon, authenticated;
grant select on public.profiles          to authenticated;
grant update (full_name) on public.profiles to authenticated;     -- role, status, quota, email... are NOT writable by users
grant select on public.platform_settings to authenticated;

create policy profiles_select on public.profiles for select to authenticated
  using (id = auth.uid() or public.is_admin());
create policy profiles_update_self on public.profiles for update to authenticated
  using (id = auth.uid() and status = 'active') with check (id = auth.uid());
create policy settings_select on public.platform_settings for select to authenticated using (true);
-- No insert/delete policies anywhere: profiles are created by the signup trigger, changed by the backend (service role)
-- or by SECURITY DEFINER admin functions, and settings are written only by the backend's admin endpoints.
