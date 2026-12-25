-- The AI connection (MCP) with an account (25 Dec 2026, Tim: "only enable mcp for an account once they have an account",
-- "have it enabled setting in settings"). Off until the person turns it on under Your page > Settings.
--
-- An AI assistant signs in through Supabase's OAuth server and gets a token for the person. To the database that token
-- looks like the person themself, so without check_request() any connected app could change and delete what they can.

begin;

create table private.ai_access (
  user_id uuid primary key references public.profiles (id) on delete cascade,
  since timestamptz not null default now()
);
alter table private.ai_access enable row level security;
revoke all on private.ai_access from public, anon, authenticated;

-- a request from a connected app, not from the site: only those tokens have a client_id
create function private.is_app() returns boolean language sql stable set search_path = '' as $$
  select coalesce(nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'client_id', '') <> ''
$$;

-- Runs before every request to the API. A connected app may only ask for what's listed here, all of it reading.
create function public.check_request() returns void language plpgsql stable set search_path = '' as $$
begin
  if coalesce(nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'client_id', '') <> ''
     and coalesce(current_setting('request.path', true), '') !~ '^/?(rest/v1/)?rpc/ai_(on|scouting|notes|lineups)/?$' then
    raise exception 'Connected apps can only read, through the AI connection' using errcode = 'insufficient_privilege';
  end if;
end $$;

-- Whether the AI connection works for this person. A paid plan would be one more condition here.
create function private.ai_is_on() returns boolean language sql stable security definer set search_path = '' as $$
  select exists (select 1 from private.ai_access where user_id = (select auth.uid()))
$$;
create function public.ai_on() returns boolean language sql stable set search_path = '' as $$ select private.ai_is_on() $$;

create function public.set_ai(turn_on boolean) returns boolean
language plpgsql security definer set search_path = '' as $$
begin
  if auth.uid() is null or private.is_app() then raise exception 'Sign in first' using errcode = 'insufficient_privilege'; end if;
  if turn_on then insert into private.ai_access (user_id) values (auth.uid()) on conflict do nothing;
  else delete from private.ai_access where user_id = auth.uid(); end if;
  return turn_on;
end $$;

-- What the person has saved. Not security definer: the same rules as on the site decide what they can see, so a
-- colleague's "only me" note never comes along. Empty while the connection is off.
create function public.ai_scouting() returns jsonb language sql stable set search_path = '' as $$
  select coalesce(jsonb_agg(jsonb_build_object(
    'workspace', case when t.personal_of is null then t.name else 'Private' end, 'shared', t.personal_of is null,
    'people', (select jsonb_agg(p.display_name order by m.joined_at) from public.team_members m join public.profiles p on p.id = m.user_id where m.team_id = t.id),
    'reports', (select coalesce(jsonb_agg(jsonb_build_object('name', n.name, 'about', n.about, 'decide_by', n.decide_by,
        'players', (select count(*) from public.need_players x where x.need_id = n.id)) order by n.created_at), '[]') from public.needs n where n.team_id = t.id),
    'players', (select coalesce(jsonb_agg(jsonb_build_object('key', k.player_key, 'nick', k.nick, 'stage', k.stage, 'added', k.added_at::date,
        'on_it', (select p.display_name from public.profiles p where p.id = k.owner_id),
        'reports', (select coalesce(jsonb_agg(n.name order by n.created_at), '[]') from public.need_players x join public.needs n on n.id = x.need_id where x.team_id = t.id and x.player_key = k.player_key),
        'verdicts', (select coalesce(jsonb_agg(jsonb_build_object('by', p.display_name, 'verdict', v.verdict)), '[]') from (
            select distinct on (author_id) author_id, verdict from public.player_notes where team_id = t.id and player_key = k.player_key and verdict is not null order by author_id, created_at desc) v
            left join public.profiles p on p.id = v.author_id),
        'notes', (select count(*) from public.player_notes y where y.team_id = t.id and y.player_key = k.player_key)) order by k.added_at desc, k.player_key), '[]')
      from public.tracked_players k where k.team_id = t.id)
  ) order by t.personal_of is null, t.name), '[]')
  from public.teams t where private.ai_is_on()
$$;

-- notes and verdicts, newest first: about the players or teams with these keys or nicknames, or about anyone
create function public.ai_notes(keys text[] default null, who text default null, most integer default 40) returns jsonb
language sql stable set search_path = '' as $$
  select coalesce(jsonb_agg(to_jsonb(x) - 'id' order by x.at desc, x.id), '[]') from (
    select y.id, case when t.personal_of is null then t.name else 'Private' end as workspace, y.player_key as key, k.nick, p.display_name as by,
      y.verdict, y.based_on, y.body as text, y.only_me, y.created_at as at
    from public.player_notes y join public.teams t on t.id = y.team_id
      left join public.tracked_players k on k.team_id = y.team_id and k.player_key = y.player_key
      left join public.profiles p on p.id = y.author_id
    where private.ai_is_on() and ((keys is null and who is null) or y.player_key = any (keys) or lower(k.nick) = lower(who))
    order by y.created_at desc, y.id limit least(greatest(most, 1), 100)) x
$$;

create function public.ai_lineups() returns jsonb language sql stable set search_path = '' as $$
  select coalesce(jsonb_agg(to_jsonb(x) order by x.updated desc, x.name), '[]') from (
    select case when t.personal_of is null then t.name else 'Private' end as workspace, l.name, l.data, l.updated_at as updated, p.display_name as made_by
    from public.lineups l join public.teams t on t.id = l.team_id left join public.profiles p on p.id = l.created_by
    where private.ai_is_on() order by l.updated_at desc limit 100) x
$$;

revoke execute on function private.is_app(), private.ai_is_on() from public, anon, authenticated;
grant execute on function private.ai_is_on() to authenticated;
revoke execute on function public.ai_on(), public.set_ai(boolean), public.ai_scouting(), public.ai_notes(text[], text, integer), public.ai_lineups() from public, anon;
grant execute on function public.ai_on(), public.set_ai(boolean), public.ai_scouting(), public.ai_notes(text[], text, integer), public.ai_lineups() to authenticated;
grant execute on function public.check_request() to anon, authenticated;

-- authenticator is the role Supabase's API signs in with; a plain Postgres (the tests) doesn't have it
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'authenticator') then
    alter role authenticator set pgrst.db_pre_request = 'public.check_request';
  end if;
end $$;
notify pgrst, 'reload config';

commit;
