-- =====================================================================================================================
-- 0002  Datasets (one per project), sharing, invitations
--
-- A dataset is the project: one upload, one saved analysis, one owner. Sharing grants another user 'viewer' or 'editor'
-- access to THAT dataset only; nothing here ever grants access to the owner's other datasets.
-- =====================================================================================================================
create table if not exists public.datasets (
  id               text primary key check (id ~ '^[A-Za-z0-9_-]{1,64}$'),
  owner_id         uuid   not null references public.profiles (id) on delete cascade,
  name             text   not null check (char_length(name) between 1 and 255),
  file_type        text   not null default 'csv' check (file_type in ('csv', 'tsv', 'txt', 'xlsx', 'json', 'parquet')),
  size_bytes       bigint not null default 0 check (size_bytes >= 0),
  "rows"           integer not null default 0 check ("rows" >= 0),
  "columns"        integer not null default 0 check ("columns" >= 0),
  status           text   not null default 'analyzing' check (status in ('analyzing', 'ready', 'failed', 'interrupted')),
  error            jsonb,
  analysis_version integer not null default 1,
  sample_size      integer,
  load_report      jsonb  not null default '{}'::jsonb,
  storage_path     text,                                   -- object path inside the private `datasets` bucket
  analysis_path    text,                                   -- object path inside the private `analysis` bucket
  created_at       timestamptz not null default now(),
  analyzed_at      timestamptz,
  updated_at       timestamptz not null default now()
);
create index if not exists datasets_owner_idx   on public.datasets (owner_id, created_at desc);
create index if not exists datasets_created_idx on public.datasets (created_at desc);
create trigger datasets_touch before update on public.datasets for each row execute function public.touch_updated_at();

create table if not exists public.dataset_shares (
  dataset_id text not null references public.datasets (id) on delete cascade,
  user_id    uuid not null references public.profiles (id) on delete cascade,
  role       text not null check (role in ('viewer', 'editor')),
  granted_by uuid references public.profiles (id) on delete set null,
  created_at timestamptz not null default now(),
  primary key (dataset_id, user_id)
);
create index if not exists dataset_shares_user_idx on public.dataset_shares (user_id);

create table if not exists public.share_invitations (
  id            uuid primary key default gen_random_uuid(),
  dataset_id    text not null references public.datasets (id) on delete cascade,
  invited_email citext not null check (char_length(invited_email) between 3 and 320),
  role          text not null check (role in ('viewer', 'editor')),
  invited_by    uuid not null references public.profiles (id) on delete cascade,
  status        text not null default 'pending' check (status in ('pending', 'accepted', 'declined', 'revoked', 'expired')),
  expires_at    timestamptz not null default now() + interval '14 days',
  created_at    timestamptz not null default now(),
  responded_at  timestamptz,
  accepted_by   uuid references public.profiles (id) on delete set null,
  email_sent_at timestamptz
);
create unique index if not exists share_invitations_one_pending on public.share_invitations (dataset_id, invited_email) where status = 'pending';
create index if not exists share_invitations_email_idx on public.share_invitations (invited_email, status);

-- ----------------------------------------------------------------------------------------------- access predicate
-- The caller's role on one dataset: 'owner' | 'editor' | 'viewer' | null (no access, or account not active).
-- SECURITY DEFINER avoids recursive policy evaluation between datasets and dataset_shares.
create or replace function public.dataset_role(p_dataset text) returns text
language sql stable security definer set search_path = public as $$
  select case
    when not public.current_user_active() then null
    when exists (select 1 from public.datasets d where d.id = p_dataset and d.owner_id = auth.uid()) then 'owner'
    else (select s.role from public.dataset_shares s where s.dataset_id = p_dataset and s.user_id = auth.uid())
  end
$$;

create or replace function public.prevent_self_share() returns trigger language plpgsql security definer set search_path = public as $$
begin
  if exists (select 1 from public.datasets d where d.id = new.dataset_id and d.owner_id = new.user_id) then
    raise exception 'cannot share a dataset with its owner';
  end if;
  return new;
end $$;
create trigger dataset_shares_no_self before insert or update on public.dataset_shares for each row execute function public.prevent_self_share();

-- ------------------------------------------------------------------------------------------------ invitation flow
-- The invitee is identified by a CONFIRMED email address, never by a value they type.
create or replace function public.accept_invitation(p_invitation uuid) returns jsonb
language plpgsql security definer set search_path = public as $$
declare inv public.share_invitations; me uuid := auth.uid(); mail citext := public.my_verified_email();
begin
  if me is null or not public.current_user_active() or mail is null then raise exception 'not_allowed' using errcode = '42501'; end if;
  select * into inv from public.share_invitations where id = p_invitation for update;
  if not found or inv.invited_email <> mail then raise exception 'invitation_not_found' using errcode = 'P0002'; end if;
  if inv.status <> 'pending' then raise exception 'invitation_not_pending' using errcode = 'P0001'; end if;
  if inv.expires_at < now() then
    update public.share_invitations set status = 'expired', responded_at = now() where id = inv.id;
    raise exception 'invitation_expired' using errcode = 'P0001';
  end if;
  insert into public.dataset_shares (dataset_id, user_id, role, granted_by) values (inv.dataset_id, me, inv.role, inv.invited_by)
    on conflict (dataset_id, user_id) do update set role = excluded.role, granted_by = excluded.granted_by;
  update public.share_invitations set status = 'accepted', responded_at = now(), accepted_by = me where id = inv.id;
  return jsonb_build_object('dataset_id', inv.dataset_id, 'role', inv.role);
end $$;

create or replace function public.decline_invitation(p_invitation uuid) returns void
language plpgsql security definer set search_path = public as $$
declare mail citext := public.my_verified_email();
begin
  if auth.uid() is null or mail is null or not public.current_user_active() then raise exception 'not_allowed' using errcode = '42501'; end if;
  update public.share_invitations set status = 'declined', responded_at = now()
   where id = p_invitation and invited_email = mail and status = 'pending';
  if not found then raise exception 'invitation_not_found' using errcode = 'P0002'; end if;
end $$;

-- ---------------------------------------------------------------------------------------------------------- RLS
alter table public.datasets           enable row level security;
alter table public.dataset_shares     enable row level security;
alter table public.share_invitations  enable row level security;
alter table public.datasets           force row level security;
alter table public.dataset_shares     force row level security;
alter table public.share_invitations  force row level security;

revoke all on public.datasets, public.dataset_shares, public.share_invitations from anon, authenticated;
grant select on public.datasets, public.dataset_shares, public.share_invitations to authenticated;
grant insert (id, owner_id, name, file_type, size_bytes, "rows", "columns", status, analysis_version, sample_size, load_report, storage_path)
  on public.datasets to authenticated;
grant update (name) on public.datasets to authenticated;            -- status/analysis fields are written by the backend worker
grant delete on public.datasets, public.dataset_shares to authenticated;
grant insert (dataset_id, invited_email, role, invited_by) on public.share_invitations to authenticated;
grant update (status) on public.share_invitations to authenticated;  -- the owner revokes; invitees use the functions above
grant update (role) on public.dataset_shares to authenticated;       -- the owner changes a collaborator's level
grant execute on function public.accept_invitation(uuid), public.decline_invitation(uuid) to authenticated;
revoke execute on function public.accept_invitation(uuid), public.decline_invitation(uuid) from anon, public;

-- datasets
create policy datasets_select on public.datasets for select to authenticated using (public.dataset_role(id) is not null);
create policy datasets_insert on public.datasets for insert to authenticated
  with check (owner_id = auth.uid() and public.current_user_active());
create policy datasets_update on public.datasets for update to authenticated
  using (public.dataset_role(id) in ('owner', 'editor')) with check (public.dataset_role(id) in ('owner', 'editor'));
create policy datasets_delete on public.datasets for delete to authenticated using (public.dataset_role(id) = 'owner');

-- shares: the owner sees and manages every share of their dataset; a collaborator sees (and may drop) only their own.
create policy shares_select on public.dataset_shares for select to authenticated
  using (user_id = auth.uid() or public.dataset_role(dataset_id) = 'owner');
create policy shares_update on public.dataset_shares for update to authenticated
  using (public.dataset_role(dataset_id) = 'owner') with check (public.dataset_role(dataset_id) = 'owner');
create policy shares_delete on public.dataset_shares for delete to authenticated
  using (user_id = auth.uid() or public.dataset_role(dataset_id) = 'owner');
-- (no insert policy: shares are created only by accept_invitation())

-- invitations
create policy invitations_select on public.share_invitations for select to authenticated
  using (invited_by = auth.uid() or invited_email = public.my_verified_email());
create policy invitations_insert on public.share_invitations for insert to authenticated
  with check (invited_by = auth.uid() and status = 'pending' and public.dataset_role(dataset_id) = 'owner'
              and invited_email <> coalesce(public.my_verified_email(), ''));
create policy invitations_revoke on public.share_invitations for update to authenticated
  using (invited_by = auth.uid() and status = 'pending' and public.dataset_role(dataset_id) = 'owner')
  with check (status = 'revoked');
