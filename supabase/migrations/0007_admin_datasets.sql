-- =====================================================================================================================
-- 0007  Admin dataset directory
--
-- Lists/searches/filters datasets across all owners, or returns one (detail view), with the owner's email and share counts.
-- METADATA ONLY: names, sizes, row/column counts, status. The file contents live in Storage and are never read here, and the
-- loader's report (which can mention column names) is deliberately not returned. Service role only: the backend calls it after
-- its own super-admin check. The search text is a bound parameter with LIKE wildcards escaped.
-- Storage accounting is derived from datasets.size_bytes, so deleting a row releases the owner's quota use at once.
-- =====================================================================================================================
create or replace function public.admin_datasets(
  p_search text default null, p_status text default null, p_owner uuid default null, p_sort text default 'created_desc',
  p_limit integer default 25, p_offset integer default 0, p_id text default null) returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare
  v_pat text := case when nullif(trim(p_search), '') is null then null
                     else '%' || replace(replace(replace(trim(p_search), '\', '\\'), '%', '\%'), '_', '\_') || '%' end;
  v_result jsonb;
begin
  with filtered as (
    select d.id, d.name, d.file_type, d.size_bytes, d."rows" as n_rows, d."columns" as n_cols, d.status, d.created_at, d.analyzed_at,
           d.analysis_version, d.sample_size, d.error->>'title' as error_title,
           d.owner_id, p.email::text as owner_email, p.full_name as owner_name,
           (select count(*) from public.dataset_shares s where s.dataset_id = d.id and s.role = 'viewer') as viewers,
           (select count(*) from public.dataset_shares s where s.dataset_id = d.id and s.role = 'editor') as editors
      from public.datasets d join public.profiles p on p.id = d.owner_id
     where (p_id is null or d.id = p_id)
       and (p_status is null or d.status = p_status)
       and (p_owner is null or d.owner_id = p_owner)
       and (v_pat is null or d.name ilike v_pat escape '\' or p.email::text ilike v_pat escape '\')
  ), ranked as (
    select f.*, row_number() over (
             order by case when p_sort = 'name_asc' then lower(name) end asc,
                      case when p_sort = 'owner_asc' then lower(owner_email) end asc,
                      case when p_sort = 'created_asc' then created_at end asc,
                      case when p_sort = 'size_desc' then size_bytes end desc,
                      case when p_sort = 'rows_desc' then n_rows end desc,
                      created_at desc, id) as rn
      from filtered f
  ), page as (
    select * from ranked order by rn
     limit greatest(1, least(coalesce(p_limit, 25), 100)) offset greatest(0, coalesce(p_offset, 0))
  )
  select jsonb_build_object(
    'total', (select count(*) from filtered),
    'total_bytes', (select coalesce(sum(size_bytes), 0) from filtered),
    'items', coalesce((select jsonb_agg(jsonb_build_object(
        'id', id, 'name', name, 'file_type', file_type, 'size_bytes', size_bytes, 'rows', n_rows, 'columns', n_cols, 'status', status,
        'created_at', created_at, 'analyzed_at', analyzed_at, 'analysis_version', analysis_version, 'sample_size', sample_size, 'error_title', error_title,
        'owner', jsonb_build_object('id', owner_id, 'email', owner_email, 'name', owner_name),
        'shares', jsonb_build_object('viewers', viewers, 'editors', editors)) order by rn) from page), '[]'::jsonb))
    into v_result;
  return v_result;
end $$;
revoke all on function public.admin_datasets(text, text, uuid, text, integer, integer, text) from public, anon, authenticated;
grant execute on function public.admin_datasets(text, text, uuid, text, integer, integer, text) to service_role;
