-- Player Pool accounts, step 1: profiles, teams, invites, a shared scouting list and notes.
--
-- The site talks to this database straight from the browser with the publishable key, which anyone can read.
-- So the rules below are what keeps a team's list private: every table has row level security, visitors who
-- aren't signed in get nothing, and signed-in people only reach teams they're in.
--
-- No player data is copied here, only the site's key for a player and the nickname (FACEIT's terms don't allow
-- keeping their stats). Everything else is looked up in the site's own files.

begin;

create schema if not exists private;   -- not reachable through the API
revoke all on schema private from public;

-- ---------- tables ----------

create table public.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  display_name text not null check (char_length(display_name) between 1 and 40),
  created_at timestamptz not null default now()
);

create table public.teams (
  id uuid primary key default gen_random_uuid(),
  name text not null check (char_length(btrim(name)) between 1 and 60),
  created_at timestamptz not null default now()
);

create table public.team_members (
  team_id uuid not null references public.teams (id) on delete cascade,
  user_id uuid not null references public.profiles (id) on delete cascade,
  role text not null default 'member' check (role in ('owner', 'member')),
  joined_at timestamptz not null default now(),
  primary key (team_id, user_id)
);
create index team_members_user on public.team_members (user_id);

-- Only a hash of the invite is kept, so a leaked table can't be used to join a team.
create table public.team_invites (
  id uuid primary key default gen_random_uuid(),
  team_id uuid not null references public.teams (id) on delete cascade,
  token_hash bytea not null unique,
  expires_at timestamptz not null,
  uses_left integer not null check (uses_left >= 0),
  created_at timestamptz not null default now()
);
create index team_invites_team on public.team_invites (team_id);

-- label: the same four as the Scouting tab (SLAB in map/index.html); null = no label
create table public.tracked_players (
  team_id uuid not null references public.teams (id) on delete cascade,
  player_key text not null check (char_length(player_key) between 1 and 200),
  nick text not null check (char_length(nick) between 1 and 60),
  label text check (label in ('target', 'radar', 'backup', 'prospect')),
  added_by uuid default auth.uid() references public.profiles (id) on delete set null,
  added_at timestamptz not null default now(),
  primary key (team_id, player_key)
);
create index tracked_players_added_by on public.tracked_players (added_by);

create table public.player_notes (
  id uuid primary key default gen_random_uuid(),
  team_id uuid not null references public.teams (id) on delete cascade,
  player_key text not null check (char_length(player_key) between 1 and 200),
  author_id uuid default auth.uid() references public.profiles (id) on delete set null,
  body text not null check (char_length(btrim(body)) between 1 and 2000),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index player_notes_player on public.player_notes (team_id, player_key, created_at);
create index player_notes_author on public.player_notes (author_id);

-- ---------- who may see what ----------
-- security definer, because a rule on team_members that reads team_members would call itself

create function private.is_member(t uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.team_members m where m.team_id = t and m.user_id = (select auth.uid()))
$$;

create function private.is_owner(t uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.team_members m
                 where m.team_id = t and m.user_id = (select auth.uid()) and m.role = 'owner')
$$;

create function private.is_teammate(u uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.team_members a join public.team_members b on a.team_id = b.team_id
                 where a.user_id = (select auth.uid()) and b.user_id = u)
$$;

alter table public.profiles enable row level security;
alter table public.teams enable row level security;
alter table public.team_members enable row level security;
alter table public.team_invites enable row level security;
alter table public.tracked_players enable row level security;
alter table public.player_notes enable row level security;

create policy "see yourself and your teammates" on public.profiles for select to authenticated
  using (id = (select auth.uid()) or private.is_teammate(id));
create policy "change your own name" on public.profiles for update to authenticated
  using (id = (select auth.uid())) with check (id = (select auth.uid()));

create policy "members see the team" on public.teams for select to authenticated using (private.is_member(id));
create policy "owners rename the team" on public.teams for update to authenticated
  using (private.is_owner(id)) with check (private.is_owner(id));
create policy "owners delete the team" on public.teams for delete to authenticated using (private.is_owner(id));

create policy "members see who is in the team" on public.team_members for select to authenticated
  using (private.is_member(team_id));
create policy "leave, or remove someone as owner" on public.team_members for delete to authenticated
  using (user_id = (select auth.uid()) or private.is_owner(team_id));

create policy "owners see invites" on public.team_invites for select to authenticated using (private.is_owner(team_id));
create policy "owners cancel invites" on public.team_invites for delete to authenticated using (private.is_owner(team_id));

create policy "members see the list" on public.tracked_players for select to authenticated
  using (private.is_member(team_id));
create policy "members add to the list" on public.tracked_players for insert to authenticated
  with check (private.is_member(team_id) and added_by = (select auth.uid()));
create policy "members change labels" on public.tracked_players for update to authenticated
  using (private.is_member(team_id)) with check (private.is_member(team_id));
create policy "members remove from the list" on public.tracked_players for delete to authenticated
  using (private.is_member(team_id));

create policy "members read notes" on public.player_notes for select to authenticated
  using (private.is_member(team_id));
create policy "members write notes" on public.player_notes for insert to authenticated
  with check (private.is_member(team_id) and author_id = (select auth.uid()));
create policy "edit your own notes" on public.player_notes for update to authenticated
  using (private.is_member(team_id) and author_id = (select auth.uid()))
  with check (private.is_member(team_id) and author_id = (select auth.uid()));
create policy "delete your own notes, or any as owner" on public.player_notes for delete to authenticated
  using ((private.is_member(team_id) and author_id = (select auth.uid())) or private.is_owner(team_id));

-- Column by column, so nobody can sign a note as someone else, move rows between teams or make themselves owner.
revoke all on public.profiles, public.teams, public.team_members, public.team_invites,
  public.tracked_players, public.player_notes from public, anon, authenticated;
grant usage on schema public to authenticated;
grant usage on schema private to authenticated;
grant select on public.profiles, public.teams, public.team_members, public.tracked_players, public.player_notes to authenticated;
grant select (id, team_id, expires_at, uses_left, created_at) on public.team_invites to authenticated;
grant update (display_name) on public.profiles to authenticated;
grant update (name), delete on public.teams to authenticated;
grant delete on public.team_members, public.team_invites to authenticated;
grant insert (team_id, player_key, nick, label), update (label), delete on public.tracked_players to authenticated;
grant insert (team_id, player_key, body), update (body), delete on public.player_notes to authenticated;

-- ---------- things that happen by themselves ----------

-- a profile for everyone who signs up; the name comes from Discord, or a neutral one for email sign-ups
-- (the address itself is never shown to teammates)
create function private.on_signup() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.profiles (id, display_name) values (new.id, left(coalesce(
    nullif(btrim(new.raw_user_meta_data -> 'custom_claims' ->> 'global_name'), ''),
    nullif(btrim(new.raw_user_meta_data ->> 'full_name'), ''),
    nullif(btrim(new.raw_user_meta_data ->> 'name'), ''),
    'Scout ' || left(new.id::text, 4)), 40));
  return new;
end $$;
create trigger player_pool_signup after insert on auth.users for each row execute function private.on_signup();

-- when someone leaves or deletes their account: an empty team goes, and a team without an owner gets its longest member
create function private.on_member_gone() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  perform 1 from public.teams where id = old.team_id for update;
  if not found then return null; end if;   -- the whole team is being deleted
  if not exists (select 1 from public.team_members where team_id = old.team_id) then
    delete from public.teams where id = old.team_id;
  elsif not exists (select 1 from public.team_members where team_id = old.team_id and role = 'owner') then
    update public.team_members set role = 'owner' where team_id = old.team_id and user_id = (
      select user_id from public.team_members where team_id = old.team_id order by joined_at, user_id limit 1);
  end if;
  return null;
end $$;
create trigger member_gone after delete on public.team_members for each row execute function private.on_member_gone();

create function private.touch_note() returns trigger language plpgsql set search_path = '' as $$
begin new.updated_at := now(); return new; end $$;
create trigger note_changed before update of body on public.player_notes for each row execute function private.touch_note();

-- ceilings, so one account can't fill the free database
create function private.check_room() returns trigger
language plpgsql security definer set search_path = '' as $$
declare n integer;
begin
  perform 1 from public.teams where id = new.team_id for update;   -- one at a time per team, so the count holds
  if tg_table_name = 'tracked_players' then
    -- a player who is already on the list is let through (the insert then does nothing)
    if exists (select 1 from public.tracked_players where team_id = new.team_id and player_key = new.player_key) then return new; end if;
    select count(*) into n from public.tracked_players where team_id = new.team_id;
    if n >= 500 then raise exception 'The list is full (500 players)' using errcode = 'check_violation'; end if;
  else
    select count(*) into n from public.player_notes where team_id = new.team_id;
    if n >= 5000 then raise exception 'The team has reached 5,000 notes' using errcode = 'check_violation'; end if;
  end if;
  return new;
end $$;
-- The lock must not be reachable for a team you're not in: row security is checked after before-triggers, so ask first.
create function private.members_only() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if (select auth.uid()) is not null and not private.is_member(new.team_id) then
    raise exception 'Not a member of this team' using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger a_members_only before insert on public.tracked_players for each row execute function private.members_only();
create trigger a_members_only before insert on public.player_notes for each row execute function private.members_only();
create trigger b_room before insert on public.tracked_players for each row execute function private.check_room();
create trigger b_room before insert on public.player_notes for each row execute function private.check_room();

-- ---------- what the site calls ----------

create function public.create_team(team_name text) returns uuid
language plpgsql security definer set search_path = '' as $$
declare me uuid := auth.uid(); t uuid;
begin
  if me is null then raise exception 'Sign in first' using errcode = 'insufficient_privilege'; end if;
  perform 1 from public.profiles where id = me for update;
  if (select count(*) from public.team_members where user_id = me) >= 10 then
    raise exception 'You can be in up to 10 teams' using errcode = 'check_violation'; end if;
  insert into public.teams (name) values (btrim(team_name)) returning id into t;
  insert into public.team_members (team_id, user_id, role) values (t, me, 'owner');
  return t;
end $$;

-- returns the invite once; it works for 7 days and 10 people
create function public.create_invite(team uuid) returns text
language plpgsql security definer set search_path = '' as $$
declare token text := replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', '');
begin
  if not private.is_owner(team) then raise exception 'Only an owner can invite' using errcode = 'insufficient_privilege'; end if;
  perform 1 from public.teams where id = team for update;
  delete from public.team_invites where team_id = team and (expires_at < now() or uses_left = 0);
  if (select count(*) from public.team_invites where team_id = team) >= 20 then
    raise exception 'Too many open invites: cancel one first' using errcode = 'check_violation'; end if;
  insert into public.team_invites (team_id, token_hash, expires_at, uses_left)
    values (team, sha256(convert_to(token, 'UTF8')), now() + interval '7 days', 10);
  return token;
end $$;

-- the team's name, to ask "Join X?" before joining
create function public.invite_team_name(token text) returns text
language sql stable security definer set search_path = '' as $$
  select t.name from public.team_invites i join public.teams t on t.id = i.team_id
  where i.token_hash = sha256(convert_to(token, 'UTF8')) and i.expires_at > now() and i.uses_left > 0
    and (select auth.uid()) is not null
$$;

create function public.join_team(token text) returns uuid
language plpgsql security definer set search_path = '' as $$
declare me uuid := auth.uid(); t uuid;
begin
  if me is null then raise exception 'Sign in first' using errcode = 'insufficient_privilege'; end if;
  perform 1 from public.profiles where id = me for update;
  select team_id into t from public.team_invites
    where token_hash = sha256(convert_to(token, 'UTF8')) and expires_at > now() and uses_left > 0;
  if t is null then raise exception 'This invite has expired or was cancelled' using errcode = 'no_data_found'; end if;
  perform 1 from public.teams where id = t for update;
  if exists (select 1 from public.team_members where team_id = t and user_id = me) then return t; end if;
  if (select count(*) from public.team_members where user_id = me) >= 10 then
    raise exception 'You can be in up to 10 teams' using errcode = 'check_violation'; end if;
  if (select count(*) from public.team_members where team_id = t) >= 25 then
    raise exception 'The team is full (25 people)' using errcode = 'check_violation'; end if;
  update public.team_invites set uses_left = uses_left - 1
    where token_hash = sha256(convert_to(token, 'UTF8')) and expires_at > now() and uses_left > 0;
  if not found then raise exception 'This invite has expired or was cancelled' using errcode = 'no_data_found'; end if;
  insert into public.team_members (team_id, user_id) values (t, me);
  return t;
end $$;

-- Deletes the account for good. Notes stay with the team without a name; a team with nobody else in it is deleted.
create function public.delete_my_account() returns void
language plpgsql security definer set search_path = '' as $$
begin
  if auth.uid() is null then raise exception 'Sign in first' using errcode = 'insufficient_privilege'; end if;
  delete from auth.users where id = auth.uid();
end $$;

revoke execute on all functions in schema private from public, anon, authenticated;
grant execute on function private.is_member(uuid), private.is_owner(uuid), private.is_teammate(uuid) to authenticated;
revoke execute on function public.create_team(text), public.create_invite(uuid), public.invite_team_name(text),
  public.join_team(text), public.delete_my_account() from public, anon;
grant execute on function public.create_team(text), public.create_invite(uuid), public.invite_team_name(text),
  public.join_team(text), public.delete_my_account() to authenticated;

commit;
