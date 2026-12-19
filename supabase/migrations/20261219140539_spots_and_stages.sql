-- Scouting together (19 Dec 2026): spots to fill, a stage and a person per player, one history, requests for a verdict.
--
-- A "spot" is a row in needs (the old name is kept). The four labels become stages. Notes and reports become one thing:
-- a note can carry a verdict. The label column and the reports table stay for now, so pages opened before this don't break.

-- ---------- who may change things: a member can be read-only ----------

alter table public.team_members drop constraint team_members_role_check;
alter table public.team_members add constraint team_members_role_check check (role in ('owner', 'member', 'reader'));
alter table public.team_members add column title text not null default '' check (char_length(title) <= 40);   -- what you do there, in your own words
alter table public.team_members add column seen_at timestamptz not null default now();                          -- when you last read this workspace's news
update public.team_members m set seen_at = p.seen_at from public.profiles p where p.id = m.user_id;

create function private.can_edit(t uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.team_members m
                 where m.team_id = t and m.user_id = (select auth.uid()) and m.role in ('owner', 'member'))
$$;

alter policy "members add to the list" on public.tracked_players with check (private.can_edit(team_id) and added_by = (select auth.uid()));
alter policy "members change labels" on public.tracked_players using (private.can_edit(team_id)) with check (private.can_edit(team_id));
alter policy "members remove from the list" on public.tracked_players using (private.can_edit(team_id));
alter policy "members save lineups" on public.lineups with check (private.can_edit(team_id) and created_by = (select auth.uid()));
alter policy "members change lineups" on public.lineups using (private.can_edit(team_id)) with check (private.can_edit(team_id));
alter policy "delete your own lineups, or any as owner" on public.lineups
  using ((private.can_edit(team_id) and created_by = (select auth.uid())) or private.is_owner(team_id));
alter policy "members write needs" on public.needs with check (private.can_edit(team_id) and created_by = (select auth.uid()));
alter policy "members delete needs" on public.needs using (private.can_edit(team_id));

-- when you last looked is nobody else's business, so the columns are named one by one
revoke select on public.team_members from authenticated;
grant select (team_id, user_id, role, joined_at, title) on public.team_members to authenticated;
create policy "say what you do" on public.team_members for update to authenticated
  using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));
grant update (title) on public.team_members to authenticated;

create function public.set_role(team uuid, person uuid, new_role text) returns void
language plpgsql security definer set search_path = '' as $$
begin
  if not private.is_owner(team) then raise exception 'Only an owner can change this' using errcode = 'insufficient_privilege'; end if;
  if private.is_personal(team) then raise exception 'Your private workspace is only yours' using errcode = 'insufficient_privilege'; end if;
  if new_role is null or new_role not in ('owner', 'member', 'reader') then raise exception 'Unknown role' using errcode = 'check_violation'; end if;
  perform 1 from public.teams where id = team for update;
  if new_role <> 'owner' and not exists (select 1 from public.team_members where team_id = team and role = 'owner' and user_id <> person) then
    raise exception 'A workspace needs an owner. Make someone else an owner first' using errcode = 'check_violation'; end if;
  update public.team_members set role = new_role where team_id = team and user_id = person;
  if not found then raise exception 'They''re not in this workspace any more' using errcode = 'no_data_found'; end if;
  if new_role = 'reader' then
    update public.tracked_players set owner_id = null where team_id = team and owner_id = person;
    delete from public.asks where team_id = team and to_id = person and done_at is null;
  end if;
end $$;

-- ---------- spots ----------

alter table public.needs add column decide_by date, add constraint needs_id_team unique (id, team_id);
alter table public.need_matches add column hidden boolean not null default false;      -- "Not for us"
create policy "members change needs" on public.needs for update to authenticated
  using (private.can_edit(team_id)) with check (private.can_edit(team_id));
create policy "members hide a fit" on public.need_matches for update to authenticated
  using (exists (select 1 from public.needs n where n.id = need_id and private.can_edit(n.team_id)))
  with check (exists (select 1 from public.needs n where n.id = need_id and private.can_edit(n.team_id)));
grant insert (decide_by), update (name, role, region, max_age, max_value, max_rank, avail, decide_by) on public.needs to authenticated;
grant update (hidden) on public.need_matches to authenticated;
create trigger need_changed before update on public.needs for each row execute function private.touch_note();
create trigger need_rewritten after update of role, region, max_age, max_value, max_rank, avail on public.needs
  for each row execute function private.on_need();

-- someone hidden stays hidden, also when they stop fitting for a while
create or replace function private.rematch(need uuid, is_fresh boolean) returns void
language plpgsql security definer set search_path = '' as $$
declare n public.needs;
begin
  select * into n from public.needs where id = need; if not found then return; end if;
  delete from public.need_matches m where m.need_id = need and not m.hidden
    and not exists (select 1 from private.player_state s where s.key = m.player_key and coalesce(private.fits(n, s), false));
  insert into public.need_matches (need_id, player_key, nick, fresh)
    select need, s.key, s.nick, is_fresh from private.player_state s where coalesce(private.fits(n, s), false)
    on conflict do nothing;
end $$;

-- ---------- a player on the list: stage, spot and who's on it ----------

alter table public.tracked_players
  add column stage text not null default 'watching' check (stage in ('watching', 'shortlist', 'talks', 'signed', 'passed')),
  add column spot_id uuid,
  add column owner_id uuid references public.profiles (id) on delete set null,
  add column stage_at timestamptz not null default now(),
  add constraint tracked_players_spot foreign key (spot_id, team_id) references public.needs (id, team_id) on delete set null (spot_id);
create index tracked_players_spot on public.tracked_players (spot_id);
create index tracked_players_owner on public.tracked_players (owner_id);
update public.tracked_players set stage = case when label in ('target', 'backup') then 'shortlist' else 'watching' end, stage_at = added_at;
grant insert (stage, spot_id, owner_id), update (stage, spot_id, owner_id) on public.tracked_players to authenticated;

-- ---------- notes: also with a verdict, or for yourself only ----------

alter table public.player_notes
  add column verdict text check (verdict in ('sign', 'follow', 'pass')),
  add column based_on text not null default '' check (char_length(based_on) <= 200),
  add column only_me boolean not null default false,
  drop constraint player_notes_body_check,
  add constraint player_notes_body_check check (char_length(body) <= 4000 and (char_length(btrim(body)) >= 1 or verdict is not null));
grant insert (verdict, based_on, only_me), update (verdict, based_on, only_me) on public.player_notes to authenticated;

insert into public.player_notes (team_id, player_key, author_id, body, verdict, based_on, created_at, updated_at)
  select team_id, player_key, author_id, left(concat_ws(chr(10), nullif(role, ''), nullif(strengths, ''), case when concerns <> '' then 'Unsure: ' || concerns end), 4000),
    verdict, based_on, created_at, updated_at from public.reports;
revoke insert, update on public.reports from authenticated;

alter policy "members read notes" on public.player_notes
  using (private.is_member(team_id) and (not only_me or author_id = (select auth.uid())));
alter policy "members write notes" on public.player_notes with check (private.can_edit(team_id) and author_id = (select auth.uid()));
alter policy "edit your own notes" on public.player_notes
  using (private.can_edit(team_id) and author_id = (select auth.uid())) with check (private.can_edit(team_id) and author_id = (select auth.uid()));
alter policy "delete your own notes, or any as owner" on public.player_notes
  using ((private.is_member(team_id) and author_id = (select auth.uid())) or (private.is_owner(team_id) and not only_me));

-- ---------- asking a colleague ----------

create table public.asks (
  id uuid primary key default gen_random_uuid(),
  team_id uuid not null references public.teams (id) on delete cascade,
  player_key text not null check (char_length(player_key) between 1 and 200),
  nick text not null check (char_length(nick) between 1 and 60),
  from_id uuid default auth.uid() references public.profiles (id) on delete cascade,
  to_id uuid not null references public.profiles (id) on delete cascade,
  created_at timestamptz not null default now(),
  done_at timestamptz
);
create unique index asks_open on public.asks (team_id, player_key, to_id) where done_at is null;
create index asks_team on public.asks (team_id, player_key);
create index asks_to on public.asks (to_id) where done_at is null;
create index asks_from on public.asks (from_id);
alter table public.asks enable row level security;
create policy "members see who was asked" on public.asks for select to authenticated using (private.is_member(team_id));
create policy "members ask" on public.asks for insert to authenticated
  with check (private.can_edit(team_id) and from_id = (select auth.uid()));
create policy "take back, or say no" on public.asks for delete to authenticated
  using (private.is_member(team_id) and (select auth.uid()) in (from_id, to_id));

-- ---------- what happened to a player ----------

create table public.player_log (
  id bigint generated always as identity primary key,
  team_id uuid not null references public.teams (id) on delete cascade,
  player_key text not null, nick text not null,
  who uuid references public.profiles (id) on delete set null,
  kind text not null,            -- added, removed, stage, owner, asked
  info jsonb not null default '{}',
  at timestamptz not null default now()
);
create index player_log_player on public.player_log (team_id, player_key, at);
create index player_log_who on public.player_log (who);
alter table public.player_log enable row level security;
create policy "members see what happened" on public.player_log for select to authenticated using (private.is_member(team_id));

insert into public.player_log (team_id, player_key, nick, who, kind, info, at)
  select team_id, player_key, nick, added_by, 'added', jsonb_build_object('stage', stage), added_at from public.tracked_players;

-- changing your mind within ten minutes replaces the line instead of adding one
create function private.log(t uuid, k text, n text, what text, i jsonb) returns void
language plpgsql security definer set search_path = '' as $$
declare me uuid := (select id from public.profiles where id = auth.uid()); l public.player_log;   -- empty while someone deletes their account
begin
  if not exists (select 1 from public.teams where id = t) then return; end if;      -- the workspace itself is being deleted
  select * into l from public.player_log where team_id = t and player_key = k order by id desc limit 1;
  if l.id is not null and l.who is not distinct from me and l.at > now() - interval '10 minutes'
     and (l.kind = what or (l.kind = 'added' and what = 'stage')) and what <> 'asked' then
    update public.player_log set info = l.info || i, at = now() where id = l.id;
  else
    insert into public.player_log (team_id, player_key, nick, who, kind, info) values (t, k, n, me, what, i);
  end if;
end $$;

create function private.on_track() returns trigger
language plpgsql security definer set search_path = '' as $$
declare spot text;
begin
  if tg_op = 'DELETE' then
    perform private.log(old.team_id, old.player_key, old.nick, 'removed', '{}');
    delete from public.asks where team_id = old.team_id and player_key = old.player_key and done_at is null;
    return null;
  end if;
  if tg_op = 'INSERT' then
    select name into spot from public.needs where id = new.spot_id;
    perform private.log(new.team_id, new.player_key, new.nick, 'added', jsonb_strip_nulls(jsonb_build_object('stage', new.stage, 'spot', spot)));
    return null;
  end if;
  if new.stage <> old.stage then perform private.log(new.team_id, new.player_key, new.nick, 'stage', jsonb_build_object('stage', new.stage)); end if;
  if new.owner_id is distinct from old.owner_id and private.is_member(new.team_id) then      -- not when someone leaves
    perform private.log(new.team_id, new.player_key, new.nick, 'owner', jsonb_build_object('to', new.owner_id)); end if;
  return null;
end $$;
create trigger track_log after insert or update or delete on public.tracked_players for each row execute function private.on_track();

create function private.before_track() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if new.owner_id is not null and (tg_op = 'INSERT' or new.owner_id is distinct from old.owner_id)
     and not exists (select 1 from public.team_members where team_id = new.team_id and user_id = new.owner_id and role <> 'reader') then
    raise exception 'They can''t be put on a player in this workspace' using errcode = 'check_violation'; end if;
  if tg_op = 'UPDATE' and new.stage <> old.stage then new.stage_at := now(); end if;
  return new;
end $$;
create trigger c_owner before insert or update on public.tracked_players for each row execute function private.before_track();

create function private.before_ask() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if new.to_id = new.from_id or private.is_personal(new.team_id)
     or not exists (select 1 from public.team_members where team_id = new.team_id and user_id = new.to_id and role <> 'reader') then
    raise exception 'They can''t be asked in this workspace' using errcode = 'check_violation'; end if;
  perform private.log(new.team_id, new.player_key, new.nick, 'asked', jsonb_build_object('to', new.to_id));
  return new;
end $$;
create trigger a_members_only before insert on public.asks for each row execute function private.members_only();
create trigger b_room before insert on public.asks for each row execute function private.check_room();
create trigger c_ask before insert on public.asks for each row execute function private.before_ask();

-- a note the others can read answers the question
create function private.on_note() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if not new.only_me then
    update public.asks set done_at = now() where team_id = new.team_id and player_key = new.player_key and to_id = new.author_id and done_at is null; end if;
  return null;
end $$;
create trigger note_answers after insert or update of only_me on public.player_notes for each row execute function private.on_note();

-- ---------- leaving ----------

-- your notes to yourself go with you; what others can read stays
create function private.on_profile_gone() returns trigger
language plpgsql security definer set search_path = '' as $$
begin delete from public.player_notes where author_id = old.id and only_me; return old; end $$;
create trigger profile_gone before delete on public.profiles for each row execute function private.on_profile_gone();

create or replace function private.on_member_gone() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  perform 1 from public.teams where id = old.team_id for update;
  if not found then return null; end if;   -- the whole team is being deleted
  update public.tracked_players set owner_id = null where team_id = old.team_id and owner_id = old.user_id;
  delete from public.asks where team_id = old.team_id and done_at is null and old.user_id in (from_id, to_id);
  delete from public.player_notes where team_id = old.team_id and author_id = old.user_id and only_me;
  if not exists (select 1 from public.team_members where team_id = old.team_id) then
    delete from public.teams where id = old.team_id;
  elsif not exists (select 1 from public.team_members where team_id = old.team_id and role = 'owner') then
    update public.team_members set role = 'owner' where team_id = old.team_id and user_id = (
      select user_id from public.team_members where team_id = old.team_id order by (role = 'reader'), joined_at, user_id limit 1);
  end if;
  return null;
end $$;

-- ---------- what's new, per workspace ----------

create or replace function public.my_feed() returns table (at timestamptz, kind text, player_key text, nick text, teams uuid[], info jsonb, src text, who uuid)
language sql stable set search_path = '' as $$
  with me as (select auth.uid() as id), shared as (select t.id from public.teams t where t.personal_of is null)
  select * from (
    select e.created_at, e.kind, e.player_key, e.nick, array_agg(t.team_id), e.info, e.src, null::uuid
      from public.player_events e join public.tracked_players t on t.player_key = e.player_key and t.added_at < e.created_at
      where e.created_at > now() - interval '60 days' group by e.id
    union all select m.first_seen, 'need', m.player_key, m.nick, array[n.team_id], jsonb_build_object('need', n.name, 'id', n.id), '', null
      from public.need_matches m join public.needs n on n.id = m.need_id where m.fresh and not m.hidden and m.first_seen > now() - interval '60 days'
        and not exists (select 1 from public.tracked_players t where t.team_id = n.team_id and t.player_key = m.player_key)
    union all select n.created_at, 'note', n.player_key, '', array[n.team_id], jsonb_strip_nulls(jsonb_build_object('text', left(n.body, 160), 'verdict', n.verdict)), '', n.author_id
      from public.player_notes n join shared on shared.id = n.team_id, me where n.author_id is distinct from me.id and not n.only_me and n.created_at > now() - interval '60 days'
    union all select l.at, case l.kind when 'stage' then 'moved' when 'owner' then 'puton' else l.kind end, l.player_key, l.nick, array[l.team_id], l.info, '', l.who
      from public.player_log l join shared on shared.id = l.team_id, me where l.who is distinct from me.id and l.kind in ('added', 'stage', 'owner') and l.at > now() - interval '60 days'
  ) f order by 1 desc limit 300
$$;
create function public.my_seen_by_team() returns table (team_id uuid, at timestamptz)
language sql stable security definer set search_path = '' as $$
  select m.team_id, m.seen_at from public.team_members m where m.user_id = auth.uid()
$$;
create function public.mark_team_seen(team uuid) returns void language sql security definer set search_path = '' as $$
  update public.team_members set seen_at = now() where team_id = team and user_id = auth.uid()
$$;

-- ---------- Discord channels: off for now (Tim, 19 Dec 2026). Nothing can be connected, so nothing is posted ----------

revoke execute on function public.set_discord(uuid, text) from authenticated;

-- ---------- limits, the daily copy, rights ----------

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
    if n >= 20 then raise exception 'A workspace can have up to 20 spots. Delete one first' using errcode = 'check_violation'; end if;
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
    'lineups', (select jsonb_agg(to_jsonb(t)) from public.lineups t), 'needs', (select jsonb_agg(to_jsonb(t)) from public.needs t))
    on conflict (day) do update set data = excluded.data;
end $$;

revoke all on public.asks, public.player_log from public, anon, authenticated;
grant select, delete, insert (team_id, player_key, nick, to_id) on public.asks to authenticated;
grant select on public.player_log to authenticated;
revoke execute on all functions in schema private from public, anon, authenticated;
grant execute on function private.is_member(uuid), private.is_owner(uuid), private.is_teammate(uuid), private.is_personal(uuid), private.can_edit(uuid) to authenticated;
revoke execute on function public.set_role(uuid, uuid, text), public.my_seen_by_team(), public.mark_team_seen(uuid) from public, anon;
grant execute on function public.set_role(uuid, uuid, text), public.my_seen_by_team(), public.mark_team_seen(uuid) to authenticated;
