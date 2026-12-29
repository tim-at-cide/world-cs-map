-- Signing in with a code sent by email, next to Discord.

begin;

-- The site has no passwords, but with email on, Supabase's own API takes them. Without this, someone could register another
-- person's address with a password of their choice and wait for that person to sign in with a code. So none is ever kept.
create function private.no_password() returns trigger
language plpgsql security definer set search_path = '' as $$ begin new.encrypted_password := null; return new; end $$;
create trigger player_pool_no_password before insert or update of encrypted_password on auth.users
  for each row when (new.encrypted_password is not null) execute function private.no_password();

-- Asking for a code makes an account before the code is used. Mistyped addresses, and other people's, go within two days.
create function private.drop_unused() returns void
language sql security definer set search_path = '' as $$
  delete from auth.users where email_confirmed_at is null and last_sign_in_at is null and created_at < now() - interval '1 day'
$$;

-- The copy also recognises people by their email address, as a SHA-256 and not the address itself: those who use email have no Discord ID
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
    'need_players', (select jsonb_agg(to_jsonb(t)) from public.need_players t), 'need_matches', (select jsonb_agg(to_jsonb(t)) from public.need_matches t))
    on conflict (day) do update set data = excluded.data;
end $$;

revoke execute on function private.no_password(), private.drop_unused(), private.backup() from public, anon, authenticated;

do $$ begin
  if exists (select 1 from pg_catalog.pg_extension where extname = 'pg_cron') then
    perform cron.schedule('player-pool-unused', '0 3 * * *', 'select private.drop_unused()');
  end if;
end $$;

commit;
