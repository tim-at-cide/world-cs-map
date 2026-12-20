-- Which talents have Leetify stats, for the mark in the Talents list: a yes or no per player, never the stats.
-- Leetify's rules: nothing kept over 8 hours. So the 2,000 highest talents by Elo are asked about in a loop, 15 every
-- 3 minutes (7,200 of the key's 10,000 calls a day, the rest is for profiles), and an answer is wiped after 7.5 hours.

create table private.leetify_marks (
  pid text primary key,          -- the player's FACEIT id, as in radar.json
  ord integer not null,
  has boolean,                   -- null: not known now
  at timestamptz,                -- when Leetify said so
  tried timestamptz
);
revoke all on private.leetify_marks from public, anon, authenticated;

-- one question to the function "leetify"; tests replace this
create function private.ask_leetify(p text, out ok boolean, out has boolean, out age interval)
language plpgsql security definer set search_path = '' as $$
declare r record; left_ integer;
begin
  perform extensions.http_set_curlopt('CURLOPT_TIMEOUT_MS', '15000');
  select x.status, x.content, (select h.value from unnest(x.headers) h where lower(h.field) = 'cache-control' limit 1) as cc
    into r from extensions.http_get('https://izgxecebxoflmlitnmgh.supabase.co/functions/v1/leetify?p=' || p) x;
  ok := r.status in (200, 404);                                   -- 404: no longer on the site
  has := r.status = 200 and jsonb_typeof(r.content::jsonb -> 'leetify') = 'object';
  left_ := substring(r.cc from 'max-age=(\d+)')::integer;         -- the function may answer from its own memory: count from when it asked
  age := make_interval(secs => greatest(0, 27000 - coalesce(left_, 27000)));
exception when others then ok := false; has := null; age := null;
end $$;

-- who to ask about: the highest talents by Elo on the site now; anyone taken off the site goes
create function private.leetify_list() returns integer
language plpgsql security definer set search_path = '' as $$
declare n integer; d jsonb := private.fetch_json('https://tim-at-cide.github.io/world-cs-map/map/radar.json');
begin
  create temp table t on commit drop as
    select pid, row_number() over (order by elo desc, pid)::integer as ord from (
      select a ->> 9 as pid, max((a ->> 11)::numeric) as elo from jsonb_array_elements(d -> 'rows') a
      where a ->> 3 <> 'pool' and a ->> 9 ~ '^[0-9a-f-]{36}$' and jsonb_typeof(a -> 11) = 'number' group by 1) x
    order by elo desc, pid limit 2000;
  select count(*) into n from pg_temp.t;
  if n = 0 then return 0; end if;                                 -- a broken file doesn't empty the list
  delete from private.leetify_marks m where not exists (select 1 from pg_temp.t where t.pid = m.pid);
  insert into private.leetify_marks (pid, ord) select pid, ord from pg_temp.t on conflict (pid) do update set ord = excluded.ord;
  drop table pg_temp.t;
  return n;
end $$;

create function private.leetify_round(n integer default 15) returns integer
language plpgsql security definer set search_path = '' as $$
declare m record; a record; done integer := 0; t0 timestamptz := clock_timestamp();
begin
  update private.leetify_marks set has = null, at = null where at < now() - interval '7 hours 30 minutes';
  for m in select pid from private.leetify_marks where tried is null or tried < now() - interval '6 hours 30 minutes' order by tried nulls first, ord limit n loop
    select * into a from private.ask_leetify(m.pid);
    update private.leetify_marks set tried = now(), has = case when a.ok then a.has else has end, at = case when a.ok then now() - a.age else at end where pid = m.pid;
    exit when not a.ok or clock_timestamp() - t0 > interval '60 seconds';   -- Leetify is down or slow: go on next time
    done := done + 1;
  end loop;
  return done;
end $$;
revoke execute on function private.ask_leetify(text), private.leetify_list(), private.leetify_round(integer) from public, anon, authenticated;

-- for the site, signed in or not
create function public.leetify_on() returns text[]
language sql stable security definer set search_path = '' as $$
  select coalesce(array_agg(pid order by ord), '{}') from private.leetify_marks where has and at > now() - interval '7 hours 30 minutes'
$$;
revoke execute on function public.leetify_on() from public;
grant execute on function public.leetify_on() to anon, authenticated;

do $$ begin
  if exists (select 1 from pg_catalog.pg_extension where extname = 'pg_cron') then
    perform cron.schedule('player-pool-leetify', '*/3 * * * *', 'select private.leetify_round()');
    perform cron.schedule('player-pool-leetify-list', '50 8 * * *', 'select private.leetify_list()');
  end if;
end $$;
