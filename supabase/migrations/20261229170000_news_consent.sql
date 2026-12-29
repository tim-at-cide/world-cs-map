-- Who has said yes to news by email. Nothing is sent from here. Every yes and no is a row of its own, with the words that
-- stood next to the box, so it can be shown later what someone agreed to. The newest row counts.

begin;

create table public.news_consent (
  user_id uuid not null references auth.users (id) on delete cascade,
  at timestamptz not null default clock_timestamp(),
  yes boolean not null,
  wording text not null,
  primary key (user_id, at)
);
alter table public.news_consent enable row level security;
revoke all on public.news_consent from public, anon, authenticated;

create function public.my_news() returns boolean language sql stable security definer set search_path = '' as $$
  select coalesce((select c.yes from public.news_consent c where c.user_id = auth.uid() order by c.at desc limit 1), false)
$$;

-- The words are here and not sent by the page, so they can't be made up. They must be the same as NEWS_ASK in index.html: run.py checks.
create function public.set_news(turn_on boolean) returns boolean
language plpgsql security definer set search_path = '' as $$
begin
  if auth.uid() is null or private.is_app() then raise exception 'Sign in first' using errcode = 'insufficient_privilege'; end if;
  if coalesce(turn_on, false) <> public.my_news() then
    insert into public.news_consent (user_id, yes, wording) values (auth.uid(), turn_on, 'Email me news about Playerpool. Now and then. You can turn it off any time under Settings.');
  end if;
  return public.my_news();
end $$;

-- the addresses to send to, for the SQL editor: only confirmed ones whose last word was yes
create function private.news_list() returns table (email text, since timestamptz)
language sql stable security definer set search_path = '' as $$
  select u.email::text, c.at from (select distinct on (user_id) * from public.news_consent order by user_id, at desc) c
    join auth.users u on u.id = c.user_id where c.yes and u.email_confirmed_at is not null and u.email <> ''
$$;

revoke execute on function public.my_news(), public.set_news(boolean), private.news_list() from public, anon, authenticated;
grant execute on function public.my_news(), public.set_news(boolean) to authenticated;

-- the same as before, with news_consent
create or replace function private.backup() returns void
language plpgsql security definer set search_path = '' as $$
begin
  delete from private.backups where day <= current_date - 7;
  if pg_database_size(current_database()) > 350 * 1024 * 1024 then
    insert into private.runs (note) values ('no copy made: the database is getting full'); return; end if;
  insert into private.backups (data) select jsonb_build_object(
    'people', (select jsonb_agg(jsonb_build_object('id', p.id, 'name', p.display_name, 'discord',
      (select i.provider_id from auth.identities i where i.user_id = p.id and i.provider = 'discord' limit 1), 'mail',
      (select encode(sha256(convert_to(lower(u.email), 'UTF8')), 'hex') from auth.users u where u.id = p.id and u.email <> ''))) from public.profiles p),
    'teams', (select jsonb_agg(to_jsonb(t)) from public.teams t), 'team_members', (select jsonb_agg(to_jsonb(t)) from public.team_members t),
    'tracked_players', (select jsonb_agg(to_jsonb(t)) from public.tracked_players t), 'player_notes', (select jsonb_agg(to_jsonb(t)) from public.player_notes t),
    'player_log', (select jsonb_agg(to_jsonb(t)) from public.player_log t), 'asks', (select jsonb_agg(to_jsonb(t)) from public.asks t),
    'lineups', (select jsonb_agg(to_jsonb(t)) from public.lineups t), 'needs', (select jsonb_agg(to_jsonb(t)) from public.needs t),
    'need_players', (select jsonb_agg(to_jsonb(t)) from public.need_players t), 'need_matches', (select jsonb_agg(to_jsonb(t)) from public.need_matches t),
    'news_consent', (select jsonb_agg(to_jsonb(t)) from public.news_consent t))
    on conflict (day) do update set data = excluded.data;
end $$;

revoke execute on function private.backup() from public, anon, authenticated;

commit;
