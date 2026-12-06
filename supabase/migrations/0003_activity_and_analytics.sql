-- =====================================================================================================================
-- 0003  Activity log, analysis events, presence
--
-- Written only by the backend (service role). Users can read their own rows; administrators read everything through
-- the backend. Nothing here stores passwords, tokens or dataset contents: `metadata` is an allow-listed JSON object.
-- =====================================================================================================================
create table if not exists public.activity_events (
  id          bigint generated always as identity primary key,
  created_at  timestamptz not null default now(),
  actor_id    uuid references public.profiles (id) on delete set null,   -- kept (anonymised) after the account is purged
  event_type  text not null check (char_length(event_type) between 1 and 64),
  entity_type text check (char_length(entity_type) <= 32),
  entity_id   text check (char_length(entity_id) <= 128),
  metadata    jsonb not null default '{}'::jsonb check (pg_column_size(metadata) <= 4096)
);
create index if not exists activity_created_idx on public.activity_events (created_at desc);
create index if not exists activity_actor_idx   on public.activity_events (actor_id, created_at desc);
create index if not exists activity_type_idx    on public.activity_events (event_type, created_at desc);

-- append-only
create or replace function public.activity_events_immutable() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' and current_setting('app.retention_purge', true) = 'on' then return old; end if;
  raise exception 'activity_events is append-only';
end $$;
create trigger activity_no_update before update on public.activity_events for each row execute function public.activity_events_immutable();
create trigger activity_no_delete before delete on public.activity_events for each row execute function public.activity_events_immutable();

create table if not exists public.analyses (
  id           uuid primary key default gen_random_uuid(),
  created_at   timestamptz not null default now(),
  dataset_id   text references public.datasets (id) on delete set null,
  user_id      uuid references public.profiles (id) on delete set null,
  kind         text not null check (char_length(kind) between 1 and 48),   -- pipeline, anomalies, ai_question, report, ...
  feature      text check (char_length(feature) <= 64),
  status       text not null check (status in ('success', 'failed')),
  duration_ms  integer check (duration_ms >= 0),
  error_code   text check (char_length(error_code) <= 64)
);
create index if not exists analyses_created_idx on public.analyses (created_at desc);
create index if not exists analyses_user_idx    on public.analyses (user_id, created_at desc);
create index if not exists analyses_kind_idx    on public.analyses (kind, created_at desc);

create table if not exists public.user_presence (
  session_id       uuid primary key,
  user_id          uuid not null references public.profiles (id) on delete cascade,
  started_at       timestamptz not null default now(),
  last_seen_at     timestamptz not null default now(),
  current_activity text check (char_length(current_activity) <= 32)
);
create index if not exists presence_seen_idx on public.user_presence (last_seen_at desc);
create index if not exists presence_user_idx on public.user_presence (user_id);

alter table public.activity_events enable row level security;
alter table public.analyses        enable row level security;
alter table public.user_presence   enable row level security;
alter table public.activity_events force row level security;
alter table public.analyses        force row level security;
alter table public.user_presence   force row level security;
revoke all on public.activity_events, public.analyses, public.user_presence from anon, authenticated;
grant select on public.activity_events, public.analyses to authenticated;

create policy activity_select_own on public.activity_events for select to authenticated using (actor_id = auth.uid());
create policy analyses_select_own on public.analyses        for select to authenticated using (user_id = auth.uid());
-- (writes: service role only; user_presence is not readable by end users at all)
