-- =====================================================================================================================
-- 0011  Roles & permissions: introspection of the REAL database permissions, and one tightening
--
-- 1. admin_permissions_introspect()  (service role only). Reports, from the live catalogs (pg_class / pg_policies / privilege functions),
--    which tables have row-level security, which policies exist, and which privileges the `anon` and `authenticated` roles hold on
--    public tables (whole table, or which columns) and on public functions. Nothing is stored; Admin > Roles & permissions compares
--    it with what the design says should be true and shows any difference.
--
-- 2. profiles_select is tightened to "own row only". It used to be `id = auth.uid() OR is_admin()`, which let ANY account with
--    role='admin' read every user's profile (name, e-mail, status) straight from the Supabase API with its own token. Administrators
--    are not meant to have database access: the Super Admin panel reads profiles through the backend (service role), and the panel is
--    open to the one pinned account only. A second account that happens to hold role='admin' now has no extra read access at all.
--    (is_admin() is kept; nothing else calls it.)
-- =====================================================================================================================
drop policy if exists profiles_select on public.profiles;
create policy profiles_select on public.profiles for select to authenticated using (id = auth.uid());

create or replace function public.admin_permissions_introspect() returns jsonb
language plpgsql stable security definer set search_path = public, pg_catalog as $$
declare
  v_roles text[] := array['anon', 'authenticated'];
  v_privs text[] := array['SELECT', 'INSERT', 'UPDATE', 'DELETE'];
  v_tables jsonb;
  v_functions jsonb;
begin
  select coalesce(jsonb_agg(t order by t ->> 'table'), '[]'::jsonb) into v_tables from (
    select jsonb_build_object(
      'table', c.relname,
      'rls_enabled', c.relrowsecurity,
      'rls_forced', c.relforcerowsecurity,
      'policies', (select coalesce(jsonb_agg(jsonb_build_object('name', p.policyname, 'command', p.cmd, 'roles', to_jsonb(p.roles), 'using', p.qual, 'check', p.with_check) order by p.policyname), '[]'::jsonb)
                   from pg_policies p where p.schemaname = 'public' and p.tablename = c.relname),
      'privileges', (select jsonb_object_agg(r, (select jsonb_object_agg(lower(pv),
                        case when has_table_privilege(r, c.oid, pv) then jsonb_build_object('scope', 'table')
                             else coalesce((select jsonb_build_object('scope', 'columns', 'columns', jsonb_agg(a.attname order by a.attnum))
                                            from pg_attribute a where a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
                                              and pv in ('SELECT', 'INSERT', 'UPDATE') and has_column_privilege(r, c.oid, a.attnum, pv)
                                            having count(*) > 0), jsonb_build_object('scope', 'none')) end)
                        from unnest(v_privs) pv)) from unnest(v_roles) r)
    ) as t
    from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'public' and c.relkind in ('r', 'p')
  ) q;

  select coalesce(jsonb_agg(jsonb_build_object('name', p.proname, 'security_definer', p.prosecdef,
                      'anon_can_execute', has_function_privilege('anon', p.oid, 'EXECUTE'),
                      'authenticated_can_execute', has_function_privilege('authenticated', p.oid, 'EXECUTE')) order by p.proname), '[]'::jsonb)
    into v_functions
  from pg_proc p join pg_namespace n on n.oid = p.pronamespace
  where n.nspname = 'public' and p.prokind = 'f'
    and not exists (select 1 from pg_depend d where d.objid = p.oid and d.deptype = 'e');  -- skip functions that belong to extensions (e.g. pg_trgm)

  return jsonb_build_object('tables', v_tables, 'functions', v_functions);
end $$;
revoke all on function public.admin_permissions_introspect() from public, anon, authenticated;
grant execute on function public.admin_permissions_introspect() to service_role;

-- Signed-out callers (anon) have no table privileges, so no policy or helper ever needs to run for them. PostgreSQL grants EXECUTE on new
-- functions to PUBLIC by default, which left helpers such as dataset_role()/is_admin() callable through the API while signed out. They return
-- nothing useful for anon, but "no function is callable while signed out" is simpler to guarantee and to verify. Extension functions are skipped.
do $$
declare f record;
begin
  for f in select p.oid::regprocedure as sig,
                  has_function_privilege('authenticated', p.oid, 'EXECUTE') as auth_ok,
                  has_function_privilege('service_role', p.oid, 'EXECUTE') as svc_ok
           from pg_proc p join pg_namespace n on n.oid = p.pronamespace
           where n.nspname = 'public' and p.prokind = 'f' and not exists (select 1 from pg_depend d where d.objid = p.oid and d.deptype = 'e')
  loop
    execute format('revoke execute on function %s from public, anon', f.sig);
    -- keep exactly the rights authenticated / service_role had before (PUBLIC's implicit grant is what is being removed)
    if f.auth_ok then execute format('grant execute on function %s to authenticated', f.sig); end if;
    if f.svc_ok then execute format('grant execute on function %s to service_role', f.sig); end if;
  end loop;
end $$;
