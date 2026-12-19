-- Spots: several roles at once, and more detailed filters (Tim, 19 Dec 2026).

alter table public.needs
  add column roles text[] not null default '{}' check (roles <@ array['igl', 'awp', 'rifle', 'entry', 'lurk', 'support']),
  add column all_roles boolean not null default false,                                  -- plays every one of them, not just any
  add column min_age smallint check (min_age between 15 and 50),
  add column ccs text[] not null default '{}' check (cardinality(ccs) <= 30 and array_to_string(ccs, '') ~ '^[a-z-]*$'),
  add column kinds text[] not null default '{}' check (kinds <@ array['free', 'benched', 'ending', 'likely', 'trial']),   -- why they could be available
  add column min_rank smallint check (min_rank between 1 and 500),                      -- their team is outside Valve's top N
  add column best_rank smallint check (best_rank between 1 and 500),                    -- has played on a team in Valve's top N
  add column min_matches smallint check (min_matches between 1 and 500),                -- Valve-ranked matches, last 12 months
  add column min_top smallint check (min_top between 1 and 500),                        -- of those, against top 30 teams
  add column min_leave smallint check (min_leave between 1 and 100);                    -- chance of leaving within 6 months, %
update public.needs set roles = array[role] where role <> '';                           -- role stays for pages opened before this
update public.needs set role = '' where role <> '';
grant insert (roles, all_roles, min_age, ccs, kinds, min_rank, best_rank, min_matches, min_top, min_leave),
  update (roles, all_roles, min_age, ccs, kinds, min_rank, best_rank, min_matches, min_top, min_leave) on public.needs to authenticated;

alter table private.player_state add column ccs text[] not null default '{}', add column best integer, add column m12 integer not null default 0,
  add column top12 integer not null default 0, add column p6 numeric;

-- fitsNeed() in map/index.html is the same rule
create or replace function private.fits(n public.needs, s private.player_state) returns boolean
language sql stable set search_path = '' as $$
  select s.status in ('signed', 'benched', 'free')
    and (n.role = '' or n.role = any (s.roles))
    and (cardinality(n.roles) = 0 or case when n.all_roles then n.roles <@ s.roles else n.roles && s.roles end)
    and (n.region is null or n.region = s.region)
    and (cardinality(n.ccs) = 0 or n.ccs && s.ccs)
    and (n.max_age is null or extract(year from age(current_date, s.birth)) <= n.max_age)
    and (n.min_age is null or extract(year from age(current_date, s.birth)) >= n.min_age)
    and (n.max_value is null or s.lo <= n.max_value)      -- the low end of the estimate fits the budget; free = 0
    and (n.max_rank is null or s.rank <= n.max_rank or s.status = 'free')
    and (n.min_rank is null or s.rank is null or s.rank > n.min_rank or s.status = 'free')
    and (n.best_rank is null or s.best <= n.best_rank)
    and (n.min_matches is null or s.m12 >= n.min_matches)
    and (n.min_top is null or s.top12 >= n.min_top)
    and (n.min_leave is null or s.p6 >= n.min_leave or s.status = 'free')
    and (not n.avail or s.avail is not null)
    and (cardinality(n.kinds) = 0 or s.avail = any (n.kinds))
$$;
drop trigger need_rewritten on public.needs;
create trigger need_rewritten after update on public.needs for each row
  when ((old.role, old.roles, old.all_roles, old.region, old.ccs, old.min_age, old.max_age, old.max_value, old.max_rank, old.min_rank, old.best_rank, old.min_matches, old.min_top, old.min_leave, old.avail, old.kinds)
    is distinct from (new.role, new.roles, new.all_roles, new.region, new.ccs, new.min_age, new.max_age, new.max_value, new.max_rank, new.min_rank, new.best_rank, new.min_matches, new.min_top, new.min_leave, new.avail, new.kinds))
  execute function private.on_need();

-- as before, plus the last five columns: nationalities, best team rank, matches in 12 months, those against the top 30, chance of leaving
create or replace function private.take_data(d jsonb, x jsonb, m jsonb) returns integer
language plpgsql security definer set search_path = '' as $$
declare first boolean; was integer; now_ integer; moved integer; made integer := 0; k integer; ref date; need uuid; said text := '';
begin
  perform pg_advisory_xact_lock(7201);
  ref := coalesce(private.has_day(d -> 'valve' ->> 'to'), current_date);
  drop table if exists pg_temp.ns;
  create temp table ns on commit drop as
  with a as (
    select n, coalesce(nullif(n ->> 14, ''), (n ->> 0) || '|' || (n ->> 1)) as key, n -> 21 as ct from jsonb_array_elements(d -> 'nodes') n
  ), b as (
    select a.*, x -> 'p' -> key as e, x -> 'val' -> key as v, x -> 'nw' -> key as nw, n ->> 7 as status,
      coalesce(ct ->> 1, '') as kind, private.has_day(ct ->> 0) as since, private.has_day(n ->> 9) as last from a
  ), c as (
    select b.*, coalesce(case when jsonb_array_length(e) > 8 then e ->> 5 else ct ->> 12 end, '') as rep,
      coalesce(case when jsonb_array_length(e) > 8 then e ->> 8 else ct ->> 14 end, '') as repq,
      coalesce(case when jsonb_array_length(ct) > 9 then (ct ->> 9)::numeric else (e ->> 2)::numeric end) as p6 from b
  )
  select distinct on (key) key, n ->> 0 as nick, n ->> 1 as cc, status, coalesce(n ->> 8, '') as team, kind,
    case when status = 'free' then case when ref - last <= 270 or ref - since <= 183 then 'free' end
         when status = 'benched' or kind = 'benched' then 'benched'
         when status = 'signed' and rep <> '' and left(rep, 7) <= to_char(current_date + interval '6 months', 'YYYY-MM') then 'ending'
         when status = 'signed' and kind = 'trial' then 'trial'
         when status = 'signed' and (case when p6 is not null and nw is not null then (nw ->> 0)::numeric else p6 end) >= 50 then 'likely' end as avail,
    coalesce((select array_agg(distinct case when r in ('awp', 'awper') then 'awp' when r in ('rifle', 'rifler') then 'rifle'
        when r in ('entry', 'entryfragger', 'entry fragger') then 'entry' when r in ('lurk', 'lurker') then 'lurk' else r end)
      from unnest(string_to_array(lower(coalesce(n ->> 17, '')), ', ')) r where r <> ''), '{}') as roles,
    nullif((x -> 'vrs' ->> (n ->> 1))::smallint, -1) as region, private.has_day(n ->> 16) as birth,
    case when status = 'free' or v = '"free"' then 0 when jsonb_typeof(v) = 'array' then (v ->> 0)::integer end as lo,
    case when status = 'free' or v = '"free"' then 0 when jsonb_typeof(v) = 'array' then (v ->> 1)::integer end as hi,
    (e ->> 0)::integer as rank, rep, repq, nullif(n -> 22 ->> 0, '') as pid,
    string_to_array(concat_ws(',', n ->> 1, nullif(n ->> 19, '')), ',') as ccs, (n ->> 4)::integer as best, coalesce((n -> 23 ->> 4)::integer, 0) as m12, coalesce((n -> 23 ->> 6)::integer, 0) as top12,
    case when p6 is not null and nw is not null then (nw ->> 0)::numeric else p6 end as p6
  from c order by key;

  select count(*) into was from private.player_state; select count(*) into now_ from pg_temp.ns; first := was = 0;
  if now_ < 500 or now_ < was * 0.7 then
    insert into private.runs (players, events, note) values (now_, 0, 'left alone: too few players in the data'); return 0; end if;
  select count(*) into moved from pg_temp.ns n join private.player_state o using (key) where (n.status, n.team) is distinct from (o.status, o.team);
  if moved > 250 then said := 'no news: ' || moved || ' players changed at once'; end if;

  if not first and said = '' then
    insert into public.player_events (player_key, nick, kind, info)
      select n.key, n.nick, case when n.status = 'benched' then 'benched' when n.status = 'signed' and n.team = o.team then 'back'
          when n.status = 'signed' then 'joined' else n.status end,
        jsonb_strip_nulls(jsonb_build_object('team', nullif(n.team, ''), 'from', nullif(case when n.team is distinct from o.team or n.status = 'free' then o.team end, ''), 'as', case when n.kind in ('loan', 'trial') then n.kind end))
      from pg_temp.ns n join private.player_state o using (key)
      where (n.status is distinct from o.status and n.status in ('benched', 'free', 'retired', 'staff', 'signed')
          and not (n.status = 'signed' and n.team = o.team and o.status is distinct from 'benched'))
        or (n.status = 'signed' and o.status = 'signed' and n.team is distinct from o.team and n.team <> '');
    get diagnostics made = row_count;
    insert into public.player_events (player_key, nick, kind, info)
      select n.key, n.nick, 'contract', jsonb_build_object('team', n.team, 'ends', n.rep, 'q', n.repq)
      from pg_temp.ns n join private.player_state o using (key) where n.rep <> '' and n.rep <> o.rep and n.status in ('signed', 'benched');
    get diagnostics k = row_count; made := made + k;
    -- a tracked talent who is in the pro scene now (their key on the site changes then)
    insert into public.player_events (player_key, nick, kind, info)
      select 'fc:' || n.pid, n.nick, 'pro', jsonb_build_object('team', n.team, 'key', n.key) from pg_temp.ns n
      where n.pid is not null and exists (select 1 from public.tracked_players t where t.player_key = 'fc:' || n.pid)
        and not exists (select 1 from private.player_state o where o.pid = n.pid);
    get diagnostics k = row_count; made := made + k;
  end if;

  -- rumours: told once per player, kind, team and stage, however many outlets repeat them
  with r as (
    select distinct on (id) * from (
      select case when q ->> 'state' = 'open' then 'rum' else 'off' end || ':' || concat_ws('|', q ->> 'key', q ->> 'kind', q ->> 'to', case when q ->> 'state' = 'open' then q ->> 'stage' end) as id, q
      from jsonb_array_elements(coalesce(m -> 'rumours', '[]')) q
      where coalesce(q ->> 'key', '') <> '' and q ->> 'kind' <> 'contract' and q ->> 'state' in ('open', 'dead')) z
    order by id, case q ->> 'q' when 'high' then 0 when 'medium' then 1 else 2 end, q ->> 'said' desc
  ), fresh as (insert into private.seen (id) select id from r on conflict do nothing returning id)
  insert into public.player_events (player_key, nick, kind, info, src)
    select q ->> 'key', q ->> 'nick', case when q ->> 'state' = 'open' then 'rumour' else 'rumour_off' end,
      jsonb_build_object('kind', q ->> 'kind', 'from', q ->> 'fr', 'to', q ->> 'to', 'stage', q ->> 'stage', 'who', q ->> 'who', 'q', q ->> 'q'), coalesce(q ->> 'src', '')
    from r join fresh using (id) where not first;
  get diagnostics k = row_count; made := made + k;

  delete from private.player_state;
  insert into private.player_state (key, nick, cc, status, team, kind, avail, roles, region, birth, lo, hi, rank, rep, repq, pid, ccs, best, m12, top12, p6)
    select key, nick, cc, status, team, kind, avail, roles, region, birth, lo, hi, rank, rep, repq, pid, ccs, best, m12, top12, p6 from pg_temp.ns;
  for need in select id from public.needs loop perform private.rematch(need, not first); end loop;
  delete from public.player_events where created_at < now() - interval '180 days';
  delete from private.runs where at < now() - interval '60 days';
  insert into private.runs (players, events, note) values (now_, made, case when first then 'first time, no news' else said end);
  return made;
end $$;
