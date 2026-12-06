-- =====================================================================================================================
-- 0010  Admin monitoring: platform-wide activity series and database health
--
-- One service-role-only function behind Admin > Monitoring. Everything is computed from the real tables at call time: nothing is
-- cached, sampled or estimated here, and no history is invented (a bucket with nothing in it is 0, and the series only goes back
-- as far as the rows do). It returns counts, sums and durations only: never dataset names, contents, e-mail addresses or file paths.
--
--   uploads            datasets.created_at
--   analyses_ready     datasets.analyzed_at            (time from upload to the first finished analysis = created_at -> analyzed_at)
--   analyses_failed    datasets.updated_at where status in ('failed','interrupted')  (the row is touched when it is marked failed)
--   signups            profiles.created_at
--   active_users       distinct activity_events.actor_id in the bucket (users with a RECORDED event: upload, delete, ...).
--                      This is not "online users": presence is only stored as the latest heartbeat (profiles.last_seen_at), so
--                      no online-users history exists and none is shown.
-- =====================================================================================================================
create or replace function public.admin_monitoring_platform(p_since timestamptz, p_bucket text default 'hour', p_online_seconds integer default 300) returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare
  v_bucket text := case when p_bucket = 'day' then 'day' else 'hour' end;
  v_step interval := case when p_bucket = 'day' then interval '1 day' else interval '1 hour' end;
  v_since timestamptz := greatest(coalesce(p_since, now() - interval '24 hours'), now() - interval '31 days');
  v_from timestamptz := date_trunc(v_bucket, v_since);
  v_result jsonb;
begin
  select jsonb_build_object(
    'since', v_since,
    'bucket', v_bucket,
    'series', (select coalesce(jsonb_agg(jsonb_build_object(
        'at', g,
        'uploads',         (select count(*) from public.datasets d where d.created_at >= g and d.created_at < g + v_step),
        'upload_bytes',    (select coalesce(sum(d.size_bytes), 0) from public.datasets d where d.created_at >= g and d.created_at < g + v_step),
        'analyses_ready',  (select count(*) from public.datasets d where d.analyzed_at >= g and d.analyzed_at < g + v_step),
        'analyses_failed', (select count(*) from public.datasets d where d.status in ('failed', 'interrupted') and d.updated_at >= g and d.updated_at < g + v_step),
        'signups',         (select count(*) from public.profiles p where p.created_at >= g and p.created_at < g + v_step),
        'active_users',    (select count(distinct e.actor_id) from public.activity_events e where e.actor_id is not null and e.created_at >= g and e.created_at < g + v_step)
      ) order by g), '[]'::jsonb)
      from generate_series(v_from, date_trunc(v_bucket, now()), v_step) g),
    'window', (select jsonb_build_object(
        'uploads',         count(*) filter (where created_at >= v_since),
        'upload_bytes',    coalesce(sum(size_bytes) filter (where created_at >= v_since), 0),
        'analyses_ready',  count(*) filter (where analyzed_at >= v_since),
        'analyses_failed', count(*) filter (where status in ('failed', 'interrupted') and updated_at >= v_since),
        'analysis_seconds_avg', round((avg(extract(epoch from (analyzed_at - created_at))) filter (where analyzed_at >= v_since))::numeric, 2),
        'analysis_seconds_p50', round((percentile_cont(0.5)  within group (order by extract(epoch from (analyzed_at - created_at))) filter (where analyzed_at >= v_since))::numeric, 2),
        'analysis_seconds_p95', round((percentile_cont(0.95) within group (order by extract(epoch from (analyzed_at - created_at))) filter (where analyzed_at >= v_since))::numeric, 2))
      from public.datasets),
    'now', jsonb_build_object(
        'analyzing',        (select count(*) from public.datasets where status = 'analyzing'),
        'stuck_analyzing',  (select count(*) from public.datasets where status = 'analyzing' and created_at < now() - interval '30 minutes'),
        'online_users',     (select count(*) from public.profiles where last_seen_at > now() - make_interval(secs => greatest(p_online_seconds, 1))),
        'seen_24h',         (select count(*) from public.profiles where last_seen_at > now() - interval '24 hours'),
        'users_active',     (select count(*) from public.profiles where status = 'active'),
        'signups',          (select count(*) from public.profiles where created_at >= v_since),
        'active_with_events', (select count(distinct actor_id) from public.activity_events where actor_id is not null and created_at >= v_since)),
    'database', jsonb_build_object(
        'size_bytes',   pg_database_size(current_database()),
        'connections',  (select count(*) from pg_stat_activity where datname = current_database()),
        'rows', jsonb_build_object(
            'profiles',        (select count(*) from public.profiles),
            'datasets',        (select count(*) from public.datasets),
            'activity_events', (select count(*) from public.activity_events)))
  ) into v_result;
  return v_result;
end $$;
revoke all on function public.admin_monitoring_platform(timestamptz, text, integer) from public, anon, authenticated;
grant execute on function public.admin_monitoring_platform(timestamptz, text, integer) to service_role;
