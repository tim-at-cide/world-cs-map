-- The daily copy also goes to another Supabase project, in another country (Tim, 22 Dec 2026: fix this before a real team
-- starts writing notes). Its side is supabase/backup/setup.sql, putting a copy back is supabase/backup/restore.sql.
-- New in the copy: who the people are (name and Discord ID, so they can be recognised in a new project) and need_matches,
-- which holds what was marked "Not for us".

begin;

create or replace function private.backup() returns void
language plpgsql security definer set search_path = '' as $$
begin
  delete from private.backups where day <= current_date - 7;
  if pg_database_size(current_database()) > 350 * 1024 * 1024 then
    insert into private.runs (note) values ('no copy made: the database is getting full'); return; end if;
  insert into private.backups (data) select jsonb_build_object(
    'people', (select jsonb_agg(jsonb_build_object('id', p.id, 'name', p.display_name, 'discord',
      (select i.provider_id from auth.identities i where i.user_id = p.id and i.provider = 'discord' limit 1))) from public.profiles p),
    'teams', (select jsonb_agg(to_jsonb(t)) from public.teams t), 'team_members', (select jsonb_agg(to_jsonb(t)) from public.team_members t),
    'tracked_players', (select jsonb_agg(to_jsonb(t)) from public.tracked_players t), 'player_notes', (select jsonb_agg(to_jsonb(t)) from public.player_notes t),
    'player_log', (select jsonb_agg(to_jsonb(t)) from public.player_log t), 'asks', (select jsonb_agg(to_jsonb(t)) from public.asks t),
    'lineups', (select jsonb_agg(to_jsonb(t)) from public.lineups t), 'needs', (select jsonb_agg(to_jsonb(t)) from public.needs t),
    'need_players', (select jsonb_agg(to_jsonb(t)) from public.need_players t), 'need_matches', (select jsonb_agg(to_jsonb(t)) from public.need_matches t))
    on conflict (day) do update set data = excluded.data;
end $$;

-- sends one copy; the answer is the md5 of what arrived, or what went wrong. Tests replace this.
-- The key in the header is the other project's public one; the one that counts is backup_key in the vault here.
create function private.post_copy(d date, j jsonb) returns text
language plpgsql security definer set search_path = '' as $$
declare r record; k text;
begin
  select decrypted_secret into k from vault.decrypted_secrets where name = 'backup_key';
  if k is null then return 'no key'; end if;
  perform extensions.http_set_curlopt('CURLOPT_TIMEOUT_MS', '60000');
  select x.status, x.content into r from extensions.http(('POST', 'https://ytsxscpgrnvqmsxnnskt.supabase.co/rest/v1/rpc/keep_copy',
    array[extensions.http_header('apikey', 'sb_publishable_xBeYcnzwTwPGxWGC0mJdgw_ePTlFzPM')], 'application/json',
    jsonb_build_object('key', k, 'day', d, 'copy', j)::text)::extensions.http_request) x;
  if r.status <> 200 then return 'answered ' || r.status; end if;
  return r.content::jsonb #>> '{}';
exception when others then return 'no answer';
end $$;

-- runs twice a night: the other side keeps the day's first copy, so the second is only for when the first didn't arrive
create function private.copy_outside() returns text
language plpgsql security definer set search_path = '' as $$
declare j jsonb; a text; ok boolean;
begin
  select data into j from private.backups where day = current_date;
  if j is null then perform private.backup(); select data into j from private.backups where day = current_date; end if;
  if j is null then return 'no copy to send'; end if;
  a := private.post_copy(current_date, j);
  ok := coalesce(a ~ '^[0-9a-f]{32}$', false);          -- another md5 than ours: an earlier copy from today is there already
  if not ok then insert into private.runs (note) values ('the copy didn''t reach the other project: ' || coalesce(a, 'no answer')); end if;
  return case when not ok then 'failed: ' || coalesce(a, 'no answer') when a = md5(j::text) then 'sent' else 'already there' end;
end $$;

revoke execute on function private.post_copy(date, jsonb), private.copy_outside() from public, anon, authenticated;

do $$ begin
  if exists (select 1 from pg_catalog.pg_extension where extname = 'pg_cron') then
    perform cron.schedule('player-pool-copy-outside', '25 3,9 * * *', 'select private.copy_outside()');
  end if;
end $$;

commit;
