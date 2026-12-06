-- =====================================================================================================================
-- 0005  Admin overview aggregates
--
-- One SQL function returns the platform-wide numbers shown on the Super Admin home page. Everything is computed from the real
-- tables at call time (nothing is cached or estimated here). It is callable ONLY by the service role: the backend calls it after
-- its own super-admin check, and no browser token can execute it. It returns counts, sums and per-day series: never dataset
-- contents, names or e-mail addresses.
-- =====================================================================================================================
create or replace function public.admin_overview(p_online_seconds integer default 300) returns jsonb
language sql stable security definer set search_path = public as $$
  select jsonb_build_object(
    'users', (select jsonb_build_object(
        'total',            count(*) filter (where status <> 'deleted'),
        'active',           count(*) filter (where status = 'active'),
        'suspended',        count(*) filter (where status = 'suspended'),
        'pending_deletion', count(*) filter (where deletion_scheduled_for is not null and status <> 'deleted'),
        'admins',           count(*) filter (where role = 'admin' and status = 'active'),
        'new_7d',           count(*) filter (where created_at > now() - interval '7 days'),
        'new_30d',          count(*) filter (where created_at > now() - interval '30 days'),
        'online_now',       count(*) filter (where last_seen_at > now() - make_interval(secs => greatest(p_online_seconds, 1))),
        'seen_24h',         count(*) filter (where last_seen_at > now() - interval '24 hours'),
        'seen_7d',          count(*) filter (where last_seen_at > now() - interval '7 days'),
        'seen_30d',         count(*) filter (where last_seen_at > now() - interval '30 days'),
        'presence_tracked_since', min(last_seen_at))
      from public.profiles),
    'datasets', (select jsonb_build_object(
        'total',         count(*),
        'ready',         count(*) filter (where status = 'ready'),
        'analyzing',     count(*) filter (where status = 'analyzing'),
        'failed',        count(*) filter (where status = 'failed'),
        'interrupted',   count(*) filter (where status = 'interrupted'),
        'storage_bytes', coalesce(sum(size_bytes), 0),
        'total_rows',    coalesce(sum("rows"), 0),
        'new_7d',        count(*) filter (where created_at > now() - interval '7 days'),
        'shared',        (select count(distinct dataset_id) from public.dataset_shares))
      from public.datasets),
    'events_24h', (select count(*) from public.activity_events where created_at > now() - interval '24 hours'),
    'signups_by_day', (select coalesce(jsonb_agg(jsonb_build_object('day', d::date, 'count', c) order by d), '[]'::jsonb)
        from (select g d, (select count(*) from public.profiles p where p.created_at >= g and p.created_at < g + interval '1 day') c
              from generate_series(date_trunc('day', now()) - interval '29 days', date_trunc('day', now()), interval '1 day') g) s),
    'uploads_by_day', (select coalesce(jsonb_agg(jsonb_build_object('day', d::date, 'count', c) order by d), '[]'::jsonb)
        from (select g d, (select count(*) from public.datasets x where x.created_at >= g and x.created_at < g + interval '1 day') c
              from generate_series(date_trunc('day', now()) - interval '29 days', date_trunc('day', now()), interval '1 day') g) s)
  )
$$;
revoke all on function public.admin_overview(integer) from public, anon, authenticated;
grant execute on function public.admin_overview(integer) to service_role;
