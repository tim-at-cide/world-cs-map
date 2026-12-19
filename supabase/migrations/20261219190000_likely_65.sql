-- "Likely to move" starts at a 65% chance of leaving within 6 months instead of 50% (review of 19 Dec 2026): about half of
-- all pros leave within 6 months, so 50% was just average. Same number as LIKELY in map/index.html and the AI connection.
-- Nothing else in the function has changed.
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
         when status = 'signed' and (case when p6 is not null and nw is not null then (nw ->> 0)::numeric else p6 end) >= 65 then 'likely' end as avail,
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
