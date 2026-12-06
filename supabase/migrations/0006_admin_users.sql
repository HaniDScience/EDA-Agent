-- =====================================================================================================================
-- 0006  Admin user directory
--
-- One function lists/searches/filters users with their dataset count and storage use (or returns a single user for the detail
-- view). Service role only: the backend calls it after its own super-admin check. It returns metadata and counts, never
-- dataset contents. The search text is a bound parameter whose LIKE wildcards are escaped, so it cannot widen the match.
-- =====================================================================================================================
create or replace function public.admin_users(
  p_search text default null, p_role text default null, p_state text default null, p_sort text default 'created_desc',
  p_limit integer default 25, p_offset integer default 0, p_id uuid default null) returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare
  v_pat text := case when nullif(trim(p_search), '') is null then null
                     else '%' || replace(replace(replace(trim(p_search), '\', '\\'), '%', '\%'), '_', '\_') || '%' end;
  v_result jsonb;
begin
  with base as (
    select p.*, case when p.status = 'suspended' and p.deletion_scheduled_for is not null then 'pending_deletion'
                     when p.status = 'suspended' then 'suspended' else 'active' end as state
      from public.profiles p
     where p.status <> 'deleted'
       and (p_id is null or p.id = p_id)
       and (v_pat is null or p.email::text ilike v_pat escape '\' or coalesce(p.full_name, '') ilike v_pat escape '\')
       and (p_role is null or p.role = p_role)
  ), filtered as (
    select b.*, coalesce(u.n, 0) as dataset_count, coalesce(u.bytes, 0) as storage_bytes,
           (select count(*) from public.dataset_shares s where s.user_id = b.id) as shared_with_me
      from base b
      left join lateral (select count(*) as n, sum(size_bytes) as bytes from public.datasets d where d.owner_id = b.id) u on true
     where p_state is null or b.state = p_state
  ), ranked as (
    select f.*, row_number() over (
             order by case when p_sort = 'email_asc' then email::text end asc,
                      case when p_sort = 'created_asc' then created_at end asc,
                      case when p_sort = 'last_seen_desc' then last_seen_at end desc nulls last,
                      case when p_sort = 'storage_desc' then storage_bytes end desc,
                      case when p_sort = 'datasets_desc' then dataset_count end desc,
                      created_at desc, id) as rn
      from filtered f
  ), page as (
    select * from ranked order by rn
     limit greatest(1, least(coalesce(p_limit, 25), 100)) offset greatest(0, coalesce(p_offset, 0))
  )
  select jsonb_build_object(
    'total', (select count(*) from filtered),
    'items', coalesce((select jsonb_agg(jsonb_build_object(
        'id', id, 'email', email, 'full_name', full_name, 'role', role, 'status', status, 'state', state, 'created_at', created_at,
        'last_seen_at', last_seen_at, 'last_meaningful_at', last_meaningful_at, 'suspended_at', suspended_at, 'suspended_reason', suspended_reason,
        'deletion_requested_at', deletion_requested_at, 'deletion_scheduled_for', deletion_scheduled_for, 'storage_quota_bytes', storage_quota_bytes,
        'dataset_count', dataset_count, 'storage_bytes', storage_bytes, 'shared_with_me', shared_with_me)
      order by rn) from page), '[]'::jsonb))
    into v_result;
  return v_result;
end $$;
revoke all on function public.admin_users(text, text, text, text, integer, integer, uuid) from public, anon, authenticated;
grant execute on function public.admin_users(text, text, text, text, integer, integer, uuid) to service_role;
