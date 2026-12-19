-- The parts that need Supabase's own extensions: fetching over the web and running on a schedule.
-- supabase/tests replaces the two functions with stand-ins.

create extension if not exists http with schema extensions;
create extension if not exists pg_cron;

create function private.fetch_json(u text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare r record;
begin
  perform extensions.http_set_curlopt('CURLOPT_TIMEOUT_MS', '60000');
  select status, content into r from extensions.http_get(u);
  if r.status <> 200 then raise exception '% answered %', u, r.status; end if;
  return r.content::jsonb;
end $$;

create function private.post_json(u text, b jsonb) returns integer
language plpgsql security definer set search_path = '' as $$
declare s integer;
begin
  perform extensions.http_set_curlopt('CURLOPT_TIMEOUT_MS', '5000');
  select status into s from extensions.http_post(u, b::text, 'application/json');
  return s;
exception when others then return 0;       -- no answer
end $$;
revoke execute on function private.fetch_json(text), private.post_json(text, jsonb) from public, anon, authenticated;

select cron.schedule('player-pool-news', '40 */3 * * *', 'select private.tick()');
select cron.schedule('player-pool-copy', '10 3 * * *', 'select private.backup()');
select cron.schedule('player-pool-tidy', '20 3 * * 0', $$delete from cron.job_run_details where end_time < now() - interval '14 days'$$);
