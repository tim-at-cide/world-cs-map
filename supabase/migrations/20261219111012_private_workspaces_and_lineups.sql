-- Workspaces: a private one for everyone, next to the shared ones (table teams), and saved Team Builder lineups.

alter table public.teams add column personal_of uuid unique references public.profiles (id) on delete cascade;

create function private.is_personal(t uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.teams where id = t and personal_of is not null)
$$;

create function private.make_personal(u uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare t uuid;
begin
  insert into public.teams (name, personal_of) values ('Private', u) on conflict (personal_of) do nothing returning id into t;
  if t is not null then insert into public.team_members (team_id, user_id, role) values (t, u, 'owner'); end if;
end $$;

create or replace function private.on_signup() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.profiles (id, display_name) values (new.id, left(coalesce(
    nullif(btrim(new.raw_user_meta_data -> 'custom_claims' ->> 'global_name'), ''),
    nullif(btrim(new.raw_user_meta_data ->> 'full_name'), ''),
    nullif(btrim(new.raw_user_meta_data ->> 'name'), ''),
    'Scout ' || left(new.id::text, 4)), 40));
  perform private.make_personal(new.id);
  return new;
end $$;

select private.make_personal(id) from public.profiles;   -- people who signed up before this

-- a private workspace can't be renamed, deleted, left or shared; it goes with the account
alter policy "owners rename the team" on public.teams
  using (private.is_owner(id) and personal_of is null) with check (private.is_owner(id) and personal_of is null);
alter policy "owners delete the team" on public.teams using (private.is_owner(id) and personal_of is null);
alter policy "leave, or remove someone as owner" on public.team_members
  using ((user_id = (select auth.uid()) or private.is_owner(team_id)) and not private.is_personal(team_id));

-- ---------- saved lineups ----------
-- data: what the Team Builder's link holds: {"p": [five player keys, "" = empty], "c": coach key, "b": team it started from}

create table public.lineups (
  id uuid primary key default gen_random_uuid(),
  team_id uuid not null references public.teams (id) on delete cascade,
  name text not null check (char_length(btrim(name)) between 1 and 40),
  data jsonb not null check (jsonb_typeof(data) = 'object' and jsonb_typeof(data -> 'p') = 'array' and octet_length(data::text) <= 2000),
  created_by uuid default auth.uid() references public.profiles (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index lineups_team on public.lineups (team_id, updated_at desc);
create index lineups_created_by on public.lineups (created_by);
alter table public.lineups enable row level security;

create policy "members see lineups" on public.lineups for select to authenticated using (private.is_member(team_id));
create policy "members save lineups" on public.lineups for insert to authenticated
  with check (private.is_member(team_id) and created_by = (select auth.uid()));
create policy "members change lineups" on public.lineups for update to authenticated
  using (private.is_member(team_id)) with check (private.is_member(team_id));
create policy "delete your own lineups, or any as owner" on public.lineups for delete to authenticated
  using ((private.is_member(team_id) and created_by = (select auth.uid())) or private.is_owner(team_id));

revoke all on public.lineups from public, anon, authenticated;
grant select, delete, insert (team_id, name, data), update (name, data) on public.lineups to authenticated;

create trigger lineup_changed before update on public.lineups for each row execute function private.touch_note();
create trigger a_members_only before insert on public.lineups for each row execute function private.members_only();
create trigger b_room before insert on public.lineups for each row execute function private.check_room();

-- ---------- limits and messages, now also for lineups and without counting the private workspace ----------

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
  else
    select count(*) into n from public.player_notes where team_id = new.team_id;
    if n >= 5000 then raise exception 'The workspace has reached 5,000 notes' using errcode = 'check_violation'; end if;
  end if;
  return new;
end $$;

create or replace function private.members_only() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if (select auth.uid()) is not null and not private.is_member(new.team_id) then
    raise exception 'You''re not in this workspace any more' using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;

create function private.shared_count(u uuid) returns bigint
language sql stable security definer set search_path = '' as $$
  select count(*) from public.team_members m join public.teams t on t.id = m.team_id where m.user_id = u and t.personal_of is null
$$;

create or replace function public.create_team(team_name text) returns uuid
language plpgsql security definer set search_path = '' as $$
declare me uuid := auth.uid(); t uuid;
begin
  if me is null then raise exception 'Sign in first' using errcode = 'insufficient_privilege'; end if;
  perform 1 from public.profiles where id = me for update;
  if private.shared_count(me) >= 10 then
    raise exception 'You can be in up to 10 shared workspaces' using errcode = 'check_violation'; end if;
  insert into public.teams (name) values (btrim(team_name)) returning id into t;
  insert into public.team_members (team_id, user_id, role) values (t, me, 'owner');
  return t;
end $$;

create or replace function public.create_invite(team uuid) returns text
language plpgsql security definer set search_path = '' as $$
declare token text := replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', '');
begin
  if not private.is_owner(team) then raise exception 'Only an owner can invite' using errcode = 'insufficient_privilege'; end if;
  if private.is_personal(team) then raise exception 'Your private workspace can''t be shared' using errcode = 'insufficient_privilege'; end if;
  perform 1 from public.teams where id = team for update;
  delete from public.team_invites where team_id = team and (expires_at < now() or uses_left = 0);
  if (select count(*) from public.team_invites where team_id = team) >= 20 then
    raise exception 'Too many open invites: cancel one first' using errcode = 'check_violation'; end if;
  insert into public.team_invites (team_id, token_hash, expires_at, uses_left)
    values (team, sha256(convert_to(token, 'UTF8')), now() + interval '7 days', 10);
  return token;
end $$;

create or replace function public.join_team(token text) returns uuid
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
  if private.shared_count(me) >= 10 then
    raise exception 'You can be in up to 10 shared workspaces' using errcode = 'check_violation'; end if;
  if (select count(*) from public.team_members where team_id = t) >= 25 then
    raise exception 'The workspace is full (25 people)' using errcode = 'check_violation'; end if;
  update public.team_invites set uses_left = uses_left - 1
    where token_hash = sha256(convert_to(token, 'UTF8')) and expires_at > now() and uses_left > 0;
  if not found then raise exception 'This invite has expired or was cancelled' using errcode = 'no_data_found'; end if;
  insert into public.team_members (team_id, user_id) values (t, me);
  return t;
end $$;

-- the rules on teams call it; nobody else needs to
revoke execute on function private.is_personal(uuid), private.make_personal(uuid), private.shared_count(uuid) from public, anon, authenticated;
grant execute on function private.is_personal(uuid) to authenticated;
