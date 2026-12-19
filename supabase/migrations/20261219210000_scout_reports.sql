-- Scout reports instead of spots to fill (Tim, 19 Dec 2026): a named list of players, pros and talents alike. A player can be in
-- several, and everyone scouted stays together in tracked_players. A report is a row in needs (the first name of the table is kept).
-- The old table reports is something else, and closed. So is tracked_players.spot_id from now on: the page doesn't use it.

alter table public.needs
  add column about text not null default '' check (char_length(about) <= 1000),      -- what the report is for
  add column suggest boolean not null default true;                                  -- look for players who fit what it asks for
grant insert (id, about, suggest), update (about, suggest) on public.needs to authenticated;   -- id: so the page can add a player to a report it just made

create table public.need_players (
  need_id uuid not null,
  team_id uuid not null,
  player_key text not null,
  added_by uuid default auth.uid() references public.profiles (id) on delete set null,
  added_at timestamptz not null default now(),
  primary key (need_id, player_key),
  foreign key (need_id, team_id) references public.needs (id, team_id) on delete cascade,
  foreign key (team_id, player_key) references public.tracked_players (team_id, player_key) on delete cascade     -- everyone in a report is in the list too
);
create index need_players_player on public.need_players (team_id, player_key);
create index need_players_added_by on public.need_players (added_by);
alter table public.need_players enable row level security;
create policy "members see who's in a report" on public.need_players for select to authenticated using (private.is_member(team_id));
create policy "members put players in" on public.need_players for insert to authenticated
  with check (private.can_edit(team_id) and added_by = (select auth.uid()));
create policy "members take players out" on public.need_players for delete to authenticated using (private.can_edit(team_id));
revoke all on public.need_players from public, anon, authenticated;
grant select, delete, insert (need_id, team_id, player_key) on public.need_players to authenticated;

insert into public.need_players (need_id, team_id, player_key, added_by, added_at)
  select spot_id, team_id, player_key, added_by, added_at from public.tracked_players where spot_id is not null;
update public.tracked_players set spot_id = null where spot_id is not null;

-- ---------- who fits: only for reports that ask for it. fitsNeed() in map/index.html is the same rule ----------

create or replace function private.fits(n public.needs, s private.player_state) returns boolean
language sql stable set search_path = '' as $$
  select n.suggest and s.status in ('signed', 'benched', 'free')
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
  when ((old.suggest, old.role, old.roles, old.all_roles, old.region, old.ccs, old.min_age, old.max_age, old.max_value, old.max_rank, old.min_rank, old.best_rank, old.min_matches, old.min_top, old.min_leave, old.avail, old.kinds)
    is distinct from (new.suggest, new.role, new.roles, new.all_roles, new.region, new.ccs, new.min_age, new.max_age, new.max_value, new.max_rank, new.min_rank, new.best_rank, new.min_matches, new.min_top, new.min_leave, new.avail, new.kinds))
  execute function private.on_need();

-- ---------- history: "added to <report>". Ticking a few in a row, or changing your mind within ten minutes, is one line ----------

create function private.on_need_player() returns trigger
language plpgsql security definer set search_path = '' as $$
declare me uuid := (select id from public.profiles where id = auth.uid()); r record := coalesce(new, old); l public.player_log; nm text; nk text; this text; other text; rest jsonb;
begin
  select name into nm from public.needs where id = r.need_id;
  select nick into nk from public.tracked_players where team_id = r.team_id and player_key = r.player_key;
  if nm is null or nk is null then return null; end if;      -- the report, the player or the workspace itself is being deleted
  select * into l from public.player_log where team_id = r.team_id and player_key = r.player_key order by id desc limit 1;
  if l.who is distinct from me or l.at <= now() - interval '10 minutes' then l := null; end if;
  this := case tg_op when 'INSERT' then 'report' else 'unreport' end; other := case tg_op when 'INSERT' then 'unreport' else 'report' end;
  if l.kind = other or (tg_op = 'DELETE' and l.kind = 'added') then                       -- taking it back
    if coalesce(l.info -> 'reports', '[]') ? nm then
      rest := (l.info -> 'reports') - nm;
      if l.kind <> 'added' and jsonb_array_length(rest) = 0 then delete from public.player_log where id = l.id;
      else update public.player_log set info = l.info || jsonb_build_object('reports', rest) where id = l.id; end if;
      return null;
    end if;
  end if;
  if l.kind = this or (tg_op = 'INSERT' and l.kind = 'added') then
    update public.player_log set info = l.info || jsonb_build_object('reports', (coalesce(l.info -> 'reports', '[]') - nm) || to_jsonb(nm)), at = now() where id = l.id;
  else
    insert into public.player_log (team_id, player_key, nick, who, kind, info)
      values (r.team_id, r.player_key, nk, me, this, jsonb_build_object('reports', jsonb_build_array(nm)));
  end if;
  return null;
end $$;
create trigger a_members_only before insert on public.need_players for each row execute function private.members_only();
create trigger report_log after insert or delete on public.need_players for each row execute function private.on_need_player();

-- ---------- what's new: who fits a report and isn't in it, and what colleagues put in ----------

create or replace function public.my_feed() returns table (at timestamptz, kind text, player_key text, nick text, teams uuid[], info jsonb, src text, who uuid)
language sql stable set search_path = '' as $$
  with me as (select auth.uid() as id), shared as (select t.id from public.teams t where t.personal_of is null)
  select * from (
    select e.created_at, e.kind, e.player_key, e.nick, array_agg(t.team_id), e.info, e.src, null::uuid
      from public.player_events e join public.tracked_players t on t.player_key = e.player_key and t.added_at < e.created_at
      where e.created_at > now() - interval '60 days' group by e.id
    union all select m.first_seen, 'need', m.player_key, m.nick, array[n.team_id], jsonb_build_object('need', n.name, 'id', n.id), '', null
      from public.need_matches m join public.needs n on n.id = m.need_id where m.fresh and not m.hidden and m.first_seen > now() - interval '60 days'
        and not exists (select 1 from public.need_players p where p.need_id = n.id and p.player_key = m.player_key)
    union all select n.created_at, 'note', n.player_key, '', array[n.team_id], jsonb_strip_nulls(jsonb_build_object('text', left(n.body, 160), 'verdict', n.verdict)), '', n.author_id
      from public.player_notes n join shared on shared.id = n.team_id, me where n.author_id is distinct from me.id and not n.only_me and n.created_at > now() - interval '60 days'
    union all select l.at, case l.kind when 'stage' then 'moved' when 'owner' then 'puton' else l.kind end, l.player_key, l.nick, array[l.team_id], l.info, '', l.who
      from public.player_log l join shared on shared.id = l.team_id, me where l.who is distinct from me.id and l.kind in ('added', 'report', 'stage', 'owner') and l.at > now() - interval '60 days'
  ) f order by 1 desc limit 300
$$;

-- ---------- limits and the daily copy ----------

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
    -- the history is kept long, not forever
    delete from public.player_log where id in (select id from public.player_log where team_id = new.team_id order by id desc offset 10000);
  elsif tg_table_name = 'lineups' then
    select count(*) into n from public.lineups where team_id = new.team_id;
    if n >= 100 then raise exception 'The workspace is full (100 lineups). Delete one first' using errcode = 'check_violation'; end if;
  elsif tg_table_name = 'needs' then
    select count(*) into n from public.needs where team_id = new.team_id;
    if n >= 50 then raise exception 'A workspace can have up to 50 scout reports. Delete one first' using errcode = 'check_violation'; end if;
  elsif tg_table_name = 'asks' then
    delete from public.asks where team_id = new.team_id and done_at < now() - interval '60 days';
    select count(*) into n from public.asks where team_id = new.team_id;
    if n >= 500 then raise exception 'Too many open questions in this workspace' using errcode = 'check_violation'; end if;
  elsif tg_table_name = 'reports' then
    raise exception 'Reload the page: reports are written as notes now' using errcode = 'check_violation';
  else
    select count(*) into n from public.player_notes where team_id = new.team_id;
    if n >= 5000 then raise exception 'The workspace has reached 5,000 notes' using errcode = 'check_violation'; end if;
  end if;
  return new;
end $$;

create or replace function private.backup() returns void
language plpgsql security definer set search_path = '' as $$
begin
  delete from private.backups where day <= current_date - 7;
  if pg_database_size(current_database()) > 350 * 1024 * 1024 then
    insert into private.runs (note) values ('no copy made: the database is getting full'); return; end if;
  insert into private.backups (data) select jsonb_build_object(
    'teams', (select jsonb_agg(to_jsonb(t)) from public.teams t), 'team_members', (select jsonb_agg(to_jsonb(t)) from public.team_members t),
    'tracked_players', (select jsonb_agg(to_jsonb(t)) from public.tracked_players t), 'player_notes', (select jsonb_agg(to_jsonb(t)) from public.player_notes t),
    'player_log', (select jsonb_agg(to_jsonb(t)) from public.player_log t), 'asks', (select jsonb_agg(to_jsonb(t)) from public.asks t),
    'lineups', (select jsonb_agg(to_jsonb(t)) from public.lineups t), 'needs', (select jsonb_agg(to_jsonb(t)) from public.needs t),
    'need_players', (select jsonb_agg(to_jsonb(t)) from public.need_players t))
    on conflict (day) do update set data = excluded.data;
end $$;

revoke execute on function private.on_need_player() from public, anon, authenticated;
