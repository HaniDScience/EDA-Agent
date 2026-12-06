-- =====================================================================================================================
-- 0008  Admin storage accounting
--
-- Two service-role-only functions behind Admin > Storage. Nothing here reads file contents: storage use is the sum of
-- datasets.size_bytes (the uploaded file size, which is also what quotas are checked against), so deleting a dataset releases
-- the owner's quota at once.
--
-- Effective quota of a user  =  profiles.storage_quota_bytes (their individual quota)  when not null
--                               else platform_settings.default_storage_quota_mb * 1 MiB  (0 here means "no limit").
-- An individual quota of 0 means "no uploads allowed". The backend applies exactly the same rule when it checks an upload.
-- =====================================================================================================================
create or replace function public.admin_storage_overview(p_days integer default 30) returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare
  v_default_bytes bigint;
  v_days integer := greatest(7, least(coalesce(p_days, 30), 365));
  v_result jsonb;
begin
  select nullif(default_storage_quota_mb, 0)::bigint * 1048576 into v_default_bytes from public.platform_settings where id = 1;
  with u as (
    select p.id, p.status, p.storage_quota_bytes as override_bytes,
           coalesce(p.storage_quota_bytes, v_default_bytes) as eff, coalesce(s.bytes, 0) as used
      from public.profiles p
      left join lateral (select sum(size_bytes) as bytes from public.datasets d where d.owner_id = p.id) s on true
     where p.status <> 'deleted'
  )
  select jsonb_build_object(
    'used_bytes', (select coalesce(sum(size_bytes), 0) from public.datasets),
    'dataset_count', (select count(*) from public.datasets),
    'users_total', (select count(*) from u),
    'users_consuming', (select count(*) from u where used > 0),
    'default_quota_bytes', v_default_bytes,
    'users_with_individual_quota', (select count(*) from u where override_bytes is not null),
    'users_unlimited', (select count(*) from u where eff is null),
    'allocated_bytes', (select coalesce(sum(eff), 0) from u where eff is not null),
    'users_at_limit', (select count(*) from u where eff is not null and used >= eff),
    'users_near_limit', (select count(*) from u where eff is not null and eff > 0 and used < eff and used >= eff * 0.8),
    'by_day', (select coalesce(jsonb_agg(jsonb_build_object('day', g::date,
                 'cumulative_bytes', (select coalesce(sum(size_bytes), 0) from public.datasets d where d.created_at < g + interval '1 day'),
                 'uploaded_bytes',   (select coalesce(sum(size_bytes), 0) from public.datasets d where d.created_at >= g and d.created_at < g + interval '1 day')
               ) order by g), '[]'::jsonb)
               from generate_series(date_trunc('day', now()) - make_interval(days => v_days - 1), date_trunc('day', now()), interval '1 day') g)
  ) into v_result;
  return v_result;
end $$;
revoke all on function public.admin_storage_overview(integer) from public, anon, authenticated;
grant execute on function public.admin_storage_overview(integer) to service_role;

create or replace function public.admin_storage_users(
  p_search text default null, p_state text default null, p_usage text default null, p_sort text default 'used_desc',
  p_limit integer default 25, p_offset integer default 0, p_id uuid default null) returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare
  v_pat text := case when nullif(trim(p_search), '') is null then null
                     else '%' || replace(replace(replace(trim(p_search), '\', '\\'), '%', '\%'), '_', '\_') || '%' end;
  v_default_bytes bigint;
  v_result jsonb;
begin
  select nullif(default_storage_quota_mb, 0)::bigint * 1048576 into v_default_bytes from public.platform_settings where id = 1;
  with base as (
    select p.id, p.email, p.full_name, p.status, p.storage_quota_bytes as override_bytes,
           case when p.status = 'suspended' and p.deletion_scheduled_for is not null then 'pending_deletion'
                when p.status = 'suspended' then 'suspended' else 'active' end as state,
           coalesce(p.storage_quota_bytes, v_default_bytes) as eff,
           coalesce(s.bytes, 0) as used, coalesce(s.n, 0) as n_datasets
      from public.profiles p
      left join lateral (select sum(size_bytes) as bytes, count(*) as n from public.datasets d where d.owner_id = p.id) s on true
     where p.status <> 'deleted'
       and (p_id is null or p.id = p_id)
       and (v_pat is null or p.email::text ilike v_pat escape '\' or coalesce(p.full_name, '') ilike v_pat escape '\')
  ), filtered as (
    select b.*, case when eff is not null and eff > 0 then round(used * 100.0 / eff, 1) end as pct
      from base b
     where (p_state is null or b.state = p_state)
       and (p_usage is null
            or (p_usage = 'at_limit'  and eff is not null and used >= eff)
            or (p_usage = 'near_limit' and eff is not null and eff > 0 and used < eff and used >= eff * 0.8)
            or (p_usage = 'custom'    and override_bytes is not null)
            or (p_usage = 'unlimited' and eff is null)
            or (p_usage = 'empty'     and used = 0))
  ), ranked as (
    select f.*, row_number() over (
             order by case when p_sort = 'email_asc' then email::text end asc,
                      case when p_sort = 'percent_desc' then pct end desc nulls last,
                      case when p_sort = 'quota_desc' then eff end desc nulls first,
                      case when p_sort = 'used_desc' then used end desc,
                      used desc, email::text, id) as rn
      from filtered f
  ), page as (
    select * from ranked order by rn
     limit greatest(1, least(coalesce(p_limit, 25), 100)) offset greatest(0, coalesce(p_offset, 0))
  )
  select jsonb_build_object(
    'total', (select count(*) from filtered),
    'total_used_bytes', (select coalesce(sum(used), 0) from filtered),
    'items', coalesce((select jsonb_agg(jsonb_build_object(
        'id', id, 'email', email, 'full_name', full_name, 'status', status, 'state', state, 'dataset_count', n_datasets, 'used_bytes', used,
        'individual_quota_bytes', override_bytes, 'effective_quota_bytes', eff,
        'quota_source', case when override_bytes is not null then 'individual' when eff is not null then 'default' else 'unlimited' end,
        'percent_used', pct, 'at_limit', (eff is not null and used >= eff)) order by rn) from page), '[]'::jsonb))
    into v_result;
  return v_result;
end $$;
revoke all on function public.admin_storage_users(text, text, text, text, integer, integer, uuid) from public, anon, authenticated;
grant execute on function public.admin_storage_users(text, text, text, text, integer, integer, uuid) to service_role;
