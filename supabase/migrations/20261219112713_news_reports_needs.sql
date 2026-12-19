-- News on tracked players, scouting reports, roster needs, messages to Discord and a daily copy.
--
-- private.tick() runs every few hours (see the jobs migration): it reads the site's own data files, compares them with
-- what it saw last time and writes what changed to player_events. Liquipedia, Valve and news data only, no FACEIT.

-- ---------- scouting reports ----------

create table public.reports (
  id uuid primary key default gen_random_uuid(),
  team_id uuid not null references public.teams (id) on delete cascade,
  player_key text not null check (char_length(player_key) between 1 and 200),
  author_id uuid default auth.uid() references public.profiles (id) on delete set null,
  verdict text not null check (verdict in ('sign', 'follow', 'pass')),
  role text not null default '' check (char_length(role) <= 40),
  based_on text not null default '' check (char_length(based_on) <= 200),
  strengths text not null default '' check (char_length(strengths) <= 1500),
  concerns text not null default '' check (char_length(concerns) <= 1500),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index reports_player on public.reports (team_id, player_key, created_at);
create index reports_author on public.reports (author_id);
alter table public.reports enable row level security;
create policy "members read reports" on public.reports for select to authenticated using (private.is_member(team_id));
create policy "members write reports" on public.reports for insert to authenticated
  with check (private.is_member(team_id) and author_id = (select auth.uid()));
create policy "edit your own reports" on public.reports for update to authenticated
  using (private.is_member(team_id) and author_id = (select auth.uid()))
  with check (private.is_member(team_id) and author_id = (select auth.uid()));
create policy "delete your own reports, or any as owner" on public.reports for delete to authenticated
  using ((private.is_member(team_id) and author_id = (select auth.uid())) or private.is_owner(team_id));

-- ---------- what the site's data said last time ----------

create table private.player_state (
  key text primary key, nick text not null, cc text, status text, team text, kind text, avail text,
  roles text[] not null default '{}', region smallint, birth date, lo integer, hi integer, rank integer,
  rep text not null default '', repq text not null default '', pid text
);
create table private.seen (id text primary key, at timestamptz not null default now());   -- news already told
create table private.runs (at timestamptz primary key default clock_timestamp(), players integer, events integer, note text);

create table public.player_events (
  id bigint generated always as identity primary key,
  player_key text not null, nick text not null,
  kind text not null,          -- benched, back, free, joined, retired, staff, contract, rumour, rumour_off, pro
  info jsonb not null default '{}', src text not null default '',
  created_at timestamptz not null default now()
);
create index player_events_player on public.player_events (player_key, created_at);
alter table public.player_events enable row level security;
create policy "public news, for people who are signed in" on public.player_events for select to authenticated using (true);

-- ---------- roster needs ----------

create table public.needs (
  id uuid primary key default gen_random_uuid(),
  team_id uuid not null references public.teams (id) on delete cascade,
  name text not null check (char_length(btrim(name)) between 1 and 120),
  role text not null default '' check (role in ('', 'igl', 'awp', 'rifle', 'entry', 'lurk', 'support')),
  region smallint check (region between 0 and 2),          -- Valve's: 0 Europe, 1 Americas, 2 Asia
  max_age smallint check (max_age between 15 and 50),
  max_value integer check (max_value between 0 and 10000000),
  max_rank smallint check (max_rank between 1 and 500),
  avail boolean not null default true,
  created_by uuid default auth.uid() references public.profiles (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index needs_team on public.needs (team_id);
create index needs_created_by on public.needs (created_by);
create table public.need_matches (
  need_id uuid not null references public.needs (id) on delete cascade,
  player_key text not null, nick text not null,
  fresh boolean not null,      -- false: fitted already when the need was written, so no news
  first_seen timestamptz not null default now(),
  primary key (need_id, player_key)
);
alter table public.needs enable row level security;
alter table public.need_matches enable row level security;
create policy "members see needs" on public.needs for select to authenticated using (private.is_member(team_id));
create policy "members write needs" on public.needs for insert to authenticated
  with check (private.is_member(team_id) and created_by = (select auth.uid()));
create policy "members delete needs" on public.needs for delete to authenticated using (private.is_member(team_id));
create policy "members see who fits" on public.need_matches for select to authenticated
  using (exists (select 1 from public.needs n where n.id = need_id and private.is_member(n.team_id)));

create function private.fits(n public.needs, s private.player_state) returns boolean
language sql stable set search_path = '' as $$
  select s.status in ('signed', 'benched', 'free')
    and (n.role = '' or n.role = any (s.roles))
    and (n.region is null or n.region = s.region)
    and (n.max_age is null or extract(year from age(current_date, s.birth)) <= n.max_age)
    and (n.max_value is null or s.lo <= n.max_value)      -- the low end of the estimate fits the budget; free = 0
    and (n.max_rank is null or s.rank <= n.max_rank or s.status = 'free')
    and (not n.avail or s.avail is not null)
$$;
create function private.rematch(need uuid, is_fresh boolean) returns void
language plpgsql security definer set search_path = '' as $$
declare n public.needs;
begin
  select * into n from public.needs where id = need; if not found then return; end if;
  delete from public.need_matches m where m.need_id = need
    and not exists (select 1 from private.player_state s where s.key = m.player_key and coalesce(private.fits(n, s), false));
  insert into public.need_matches (need_id, player_key, nick, fresh)
    select need, s.key, s.nick, is_fresh from private.player_state s where coalesce(private.fits(n, s), false)
    on conflict do nothing;
end $$;
create function private.on_need() returns trigger language plpgsql security definer set search_path = '' as $$
begin perform private.rematch(new.id, false); return null; end $$;
create trigger need_written after insert on public.needs for each row execute function private.on_need();

-- ---------- reading the site's data ----------

create function private.has_day(s text) returns date language sql immutable set search_path = '' as $$
  select case when s ~ '^\d{4}-\d{2}-\d{2}' then left(s, 10)::date when s ~ '^\d{4}-\d{2}$' then (s || '-01')::date end
$$;

-- data.json, extra.json, market.json. What's "available" follows avail() in map/index.html, without its FACEIT check.
create function private.take_data(d jsonb, x jsonb, m jsonb) returns integer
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
    (e ->> 0)::integer as rank, rep, repq, nullif(n -> 22 ->> 0, '') as pid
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
  insert into private.player_state (key, nick, cc, status, team, kind, avail, roles, region, birth, lo, hi, rank, rep, repq, pid)
    select key, nick, cc, status, team, kind, avail, roles, region, birth, lo, hi, rank, rep, repq, pid from pg_temp.ns;
  for need in select id from public.needs loop perform private.rematch(need, not first); end loop;
  delete from public.player_events where created_at < now() - interval '180 days';
  delete from private.runs where at < now() - interval '60 days';
  insert into private.runs (players, events, note) values (now_, made, case when first then 'first time, no news' else said end);
  return made;
end $$;

-- ---------- what's new for you ----------

alter table public.profiles add column seen_at timestamptz not null default now();
revoke select on public.profiles from authenticated;      -- when you last looked is nobody else's business
grant select (id, display_name, created_at) on public.profiles to authenticated;

-- Runs with the caller's own rights, so it can only return what they're allowed to see anyway.
create function public.my_feed() returns table (at timestamptz, kind text, player_key text, nick text, teams uuid[], info jsonb, src text, who uuid)
language sql stable set search_path = '' as $$
  with me as (select auth.uid() as id), shared as (select t.id from public.teams t where t.personal_of is null)
  select * from (
    select e.created_at, e.kind, e.player_key, e.nick, array_agg(t.team_id), e.info, e.src, null::uuid
      from public.player_events e join public.tracked_players t on t.player_key = e.player_key and t.added_at < e.created_at
      where e.created_at > now() - interval '60 days' group by e.id
    union all select m.first_seen, 'need', m.player_key, m.nick, array[n.team_id], jsonb_build_object('need', n.name), '', null
      from public.need_matches m join public.needs n on n.id = m.need_id where m.fresh and m.first_seen > now() - interval '60 days'
    union all select n.created_at, 'note', n.player_key, '', array[n.team_id], jsonb_build_object('text', left(n.body, 160)), '', n.author_id
      from public.player_notes n join shared on shared.id = n.team_id, me where n.author_id is distinct from me.id and n.created_at > now() - interval '60 days'
    union all select r.created_at, 'report', r.player_key, '', array[r.team_id], jsonb_build_object('verdict', r.verdict), '', r.author_id
      from public.reports r join shared on shared.id = r.team_id, me where r.author_id is distinct from me.id and r.created_at > now() - interval '60 days'
    union all select t.added_at, 'added', t.player_key, t.nick, array[t.team_id], '{}', '', t.added_by
      from public.tracked_players t join shared on shared.id = t.team_id, me where t.added_by is distinct from me.id and t.added_at > now() - interval '60 days'
  ) f order by 1 desc limit 200
$$;
create function public.my_seen() returns timestamptz language sql stable security definer set search_path = '' as $$
  select seen_at from public.profiles where id = auth.uid()
$$;
create function public.mark_seen() returns void language sql security definer set search_path = '' as $$
  update public.profiles set seen_at = now() where id = auth.uid()
$$;

-- ---------- Discord: news posted to a channel the workspace chooses ----------

create table public.team_hooks (
  team_id uuid primary key references public.teams (id) on delete cascade,
  url text not null, last_at timestamptz not null default now(), fails integer not null default 0,
  created_at timestamptz not null default now()
);
alter table public.team_hooks enable row level security;
create policy "members see that it's on" on public.team_hooks for select to authenticated using (private.is_member(team_id));

create function private.site() returns text language sql immutable set search_path = '' as $$ select 'https://tim-at-cide.github.io/world-cs-map/map/' $$;
create function private.enc(s text) returns text language sql immutable set search_path = '' as $$
  select coalesce(string_agg(case when c ~ '^[A-Za-z0-9_.~-]$' then c else regexp_replace(upper(encode(convert_to(c, 'UTF8'), 'hex')), '(..)', '%\1', 'g') end, '' order by i), '')
  from regexp_split_to_table(s, '') with ordinality z(c, i)
$$;
create function private.plain(s text) returns text language sql immutable set search_path = '' as $$   -- no Discord formatting or pings
  select translate(coalesce(s, ''), '*_`~|@<>[]()#' || chr(10) || chr(13), '')
$$;
create function private.line(kind text, key text, nick text, i jsonb) returns text language sql stable set search_path = '' as $$
  select '• [' || private.plain(nick) || '](<' || private.site() || '#player=' || private.enc(coalesce(i ->> 'key', key)) || '>) ' || case kind
    when 'benched' then 'was benched at ' || private.plain(i ->> 'team') when 'back' then 'is back in the lineup at ' || private.plain(i ->> 'team')
    when 'free' then 'is a free agent' || coalesce(', left ' || private.plain(i ->> 'from'), '')
    when 'joined' then 'joined ' || private.plain(i ->> 'team') || case i ->> 'as' when 'loan' then ' on loan' when 'trial' then ' on trial' else '' end || coalesce(' from ' || private.plain(i ->> 'from'), '')
    when 'retired' then 'is inactive or retired' when 'staff' then 'moved to a coach or staff role'
    when 'contract' then 'has a contract end: ' || (i ->> 'ends') || case when i ->> 'q' = 'low' then ' (low confidence)' else '' end
    when 'rumour' then 'rumour: ' || case i ->> 'kind' when 'leave' then 'leaving ' || private.plain(i ->> 'from') when 'bench' then 'to be benched at ' || private.plain(i ->> 'from')
        when 'listed' then 'open to offers' else 'to ' || coalesce(nullif(private.plain(i ->> 'to'), ''), 'another team') end || ' (' || (i ->> 'q') || ' certainty, ' || private.plain(i ->> 'who') || ')'
    when 'rumour_off' then 'a move' || coalesce(' to ' || nullif(private.plain(i ->> 'to'), ''), '') || ' is off'
    when 'pro' then 'is in the pro scene now' || coalesce(', at ' || nullif(private.plain(i ->> 'team'), ''), '')
    when 'need' then 'fits your need: ' || private.plain(i ->> 'need') else kind end
$$;

create function public.set_discord(team uuid, hook text) returns void
language plpgsql security definer set search_path = '' as $$
declare u text := replace(btrim(coalesce(hook, '')), '//discordapp.com/', '//discord.com/'); s integer;
begin
  if not private.is_owner(team) then raise exception 'Only an owner can set this up' using errcode = 'insufficient_privilege'; end if;
  if u = '' then delete from public.team_hooks where team_id = team; return; end if;
  if u !~ '^https://discord\.com/api/webhooks/[0-9]{15,22}/[A-Za-z0-9_-]{40,120}$' then
    raise exception 'That isn''t a Discord webhook link. It starts with https://discord.com/api/webhooks/' using errcode = 'check_violation'; end if;
  if exists (select 1 from public.team_hooks where team_id = team and created_at > now() - interval '10 seconds') then
    raise exception 'Wait a few seconds and try again' using errcode = 'check_violation'; end if;
  s := private.post_json(u, jsonb_build_object('content', 'Player Pool is connected. News about the players this workspace tracks will be posted here.', 'allowed_mentions', '{"parse": []}'::jsonb));
  if s not between 200 and 299 then raise exception 'Discord didn''t accept that link. Copy it again from the channel''s settings' using errcode = 'check_violation'; end if;
  insert into public.team_hooks (team_id, url) values (team, u)
    on conflict (team_id) do update set url = excluded.url, last_at = now(), fails = 0, created_at = now();
end $$;

create function private.send_discord() returns integer
language plpgsql security definer set search_path = '' as $$
declare h public.team_hooks; l text[]; n integer; body text; i integer; s integer; sent integer := 0;
begin
  for h in select * from public.team_hooks loop
    select array_agg(x order by at, x), count(*) into l, n from (
      select e.created_at as at, private.line(e.kind, e.player_key, e.nick, e.info) as x from public.player_events e
        join public.tracked_players t on t.team_id = h.team_id and t.player_key = e.player_key and t.added_at < e.created_at where e.created_at > h.last_at
      union all select m.first_seen, private.line('need', m.player_key, m.nick, jsonb_build_object('need', nd.name)) from public.need_matches m
        join public.needs nd on nd.id = m.need_id and nd.team_id = h.team_id where m.fresh and m.first_seen > h.last_at) z;
    continue when n = 0;
    body := '';
    for i in 1 .. n loop
      if char_length(body) + char_length(l[i]) > 1800 then body := body || chr(10) || '…and ' || (n - i + 1) || ' more on Player Pool'; exit; end if;
      body := body || case when body = '' then '' else chr(10) end || l[i];
    end loop;
    s := private.post_json(h.url, jsonb_build_object('content', body, 'allowed_mentions', '{"parse": []}'::jsonb));
    if s between 200 and 299 then update public.team_hooks set last_at = now(), fails = 0 where team_id = h.team_id; sent := sent + 1;
    elsif s in (401, 404) or h.fails >= 20 then delete from public.team_hooks where team_id = h.team_id;   -- the channel's link was removed
    else update public.team_hooks set fails = fails + 1 where team_id = h.team_id; end if;
  end loop;
  return sent;
end $$;

create function private.tick() returns text
language plpgsql security definer set search_path = '' as $$
declare d jsonb; x jsonb; m jsonb; n integer;
begin
  d := private.fetch_json(private.site() || 'data.json'); x := private.fetch_json(private.site() || 'extra.json'); m := private.fetch_json(private.site() || 'market.json');
  n := private.take_data(d, x, m);
  return n || ' news, ' || private.send_discord() || ' Discord messages';
exception when others then
  insert into private.runs (players, events, note) values (null, null, 'failed: ' || left(sqlerrm, 300)); return 'failed: ' || sqlerrm;
end $$;

-- ---------- a copy a day, kept for a week: the free plan has no backups ----------

create table private.backups (day date primary key default current_date, data jsonb not null);
create function private.backup() returns void
language plpgsql security definer set search_path = '' as $$
begin
  delete from private.backups where day <= current_date - 7;
  if pg_database_size(current_database()) > 350 * 1024 * 1024 then
    insert into private.runs (note) values ('no copy made: the database is getting full'); return; end if;
  insert into private.backups (data) select jsonb_build_object(
    'teams', (select jsonb_agg(to_jsonb(t)) from public.teams t), 'team_members', (select jsonb_agg(to_jsonb(t)) from public.team_members t),
    'tracked_players', (select jsonb_agg(to_jsonb(t)) from public.tracked_players t), 'player_notes', (select jsonb_agg(to_jsonb(t)) from public.player_notes t),
    'reports', (select jsonb_agg(to_jsonb(t)) from public.reports t), 'lineups', (select jsonb_agg(to_jsonb(t)) from public.lineups t), 'needs', (select jsonb_agg(to_jsonb(t)) from public.needs t))
    on conflict (day) do update set data = excluded.data;
end $$;

-- ---------- limits and rights ----------

create or replace function private.check_room() returns trigger
language plpgsql security definer set search_path = '' as $$
declare n integer;
begin
  perform 1 from public.teams where id = new.team_id for update;   -- one at a time per workspace, so the count holds
  if tg_table_name = 'tracked_players' then
    -- a player who is already on the list is let through (the insert then does nothing)
    if exists (select 1 from public.tracked_players where team_id = new.team_id and player_key = new.player_key) then return new; end if;
    select count(*) into n from public.tracked_players where team_id = new.team_id;
    if n >= 500 then raise exception 'The list is full (500 players)' using errcode = 'check_violation'; end if;
  elsif tg_table_name = 'lineups' then
    select count(*) into n from public.lineups where team_id = new.team_id;
    if n >= 100 then raise exception 'The workspace is full (100 lineups). Delete one first' using errcode = 'check_violation'; end if;
  elsif tg_table_name = 'reports' then
    select count(*) into n from public.reports where team_id = new.team_id;
    if n >= 2000 then raise exception 'The workspace has reached 2,000 reports' using errcode = 'check_violation'; end if;
  elsif tg_table_name = 'needs' then
    select count(*) into n from public.needs where team_id = new.team_id;
    if n >= 20 then raise exception 'A workspace can have up to 20 roster needs. Delete one first' using errcode = 'check_violation'; end if;
  else
    select count(*) into n from public.player_notes where team_id = new.team_id;
    if n >= 5000 then raise exception 'The workspace has reached 5,000 notes' using errcode = 'check_violation'; end if;
  end if;
  return new;
end $$;
create trigger report_changed before update on public.reports for each row execute function private.touch_note();
create trigger a_members_only before insert on public.reports for each row execute function private.members_only();
create trigger b_room before insert on public.reports for each row execute function private.check_room();
create trigger a_members_only before insert on public.needs for each row execute function private.members_only();
create trigger b_room before insert on public.needs for each row execute function private.check_room();

revoke all on public.reports, public.needs, public.need_matches, public.player_events, public.team_hooks from public, anon, authenticated;
grant select, delete, insert (team_id, player_key, verdict, role, based_on, strengths, concerns), update (verdict, role, based_on, strengths, concerns) on public.reports to authenticated;
grant select, delete, insert (team_id, name, role, region, max_age, max_value, max_rank, avail) on public.needs to authenticated;
grant select on public.need_matches, public.player_events to authenticated;
grant select (team_id, created_at, fails) on public.team_hooks to authenticated;        -- never the link itself
revoke all on all tables in schema private from public, anon, authenticated;
revoke execute on all functions in schema private from public, anon, authenticated;
grant execute on function private.is_member(uuid), private.is_owner(uuid), private.is_teammate(uuid), private.is_personal(uuid) to authenticated;
revoke execute on function public.my_feed(), public.my_seen(), public.mark_seen(), public.set_discord(uuid, text) from public, anon;
grant execute on function public.my_feed(), public.my_seen(), public.mark_seen(), public.set_discord(uuid, text) to authenticated;
