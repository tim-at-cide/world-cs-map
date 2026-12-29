-- Puts workspaces back from a copy. Run in the main database (SQL editor), in one go with a select under it:
--
--   select * from pg_temp.restore((select data from private.backups where day = '2026-12-22'));              -- everything missing
--   select * from pg_temp.restore((select data from private.backups where day = '2026-12-22'), '<workspace id>');  -- one workspace
--
-- A copy from the other project ("Playerpool backup": select data from private.copies where day = ...) goes in as '...'::jsonb.
--
-- It only adds rows that are gone. Nothing that is there now is changed or deleted.
-- In a new project: run the migrations, let people sign in first, then restore. They are recognised by their
-- Discord ID or email address and get their workspaces back. Whoever hasn't signed in, or deleted their account, isn't brought back:
-- what they wrote in shared workspaces comes back without a name, their private workspace doesn't.

create or replace function pg_temp.restore(d jsonb, only_team uuid default null) returns table (tab text, added bigint)
language plpgsql as $$
declare p jsonb; w jsonb; t text := d::text; mine uuid; now_ uuid; one text := only_team::text; cols text; src jsonb; cond text;
begin
  set local session_replication_role = replica;     -- no history lines or limits from the triggers. Supabase refuses set_config() for this
  for p in select * from jsonb_array_elements(coalesce(nullif(d -> 'people', 'null'), '[]')) loop
    select id into now_ from public.profiles where id = (p ->> 'id')::uuid;
    if now_ is null then select i.user_id into now_ from auth.identities i join public.profiles x on x.id = i.user_id where i.provider = 'discord' and i.provider_id = p ->> 'discord'; end if;
    if now_ is null then select u.id into now_ from auth.users u join public.profiles x on x.id = u.id where u.email_confirmed_at is not null and encode(sha256(convert_to(lower(u.email), 'UTF8')), 'hex') = p ->> 'mail' limit 1; end if;
    if now_ is null then t := replace(t, '"' || (p ->> 'id') || '"', 'null');
    elsif now_::text <> p ->> 'id' then t := replace(t, '"' || (p ->> 'id') || '"', '"' || now_ || '"'); end if;
  end loop;
  -- a new account already has an empty private workspace: the old one's content goes into that
  for w in select * from jsonb_array_elements(coalesce(nullif(t::jsonb -> 'teams', 'null'), '[]')) x where x ->> 'personal_of' is not null loop
    select id into mine from public.teams where personal_of = (w ->> 'personal_of')::uuid;
    if mine is not null and mine::text <> w ->> 'id' then
      t := replace(t, '"' || (w ->> 'id') || '"', '"' || mine || '"'); if one = w ->> 'id' then one := mine::text; end if; end if;
  end loop;
  -- private workspaces whose owner is gone
  create temp table skip_ on commit drop as
    select x ->> 'id' as id from jsonb_array_elements(coalesce(nullif(d -> 'teams', 'null'), '[]')) x
      join jsonb_array_elements(t::jsonb -> 'teams') y on y ->> 'id' = x ->> 'id' where x ->> 'personal_of' is not null and y ->> 'personal_of' is null;
  d := t::jsonb;
  foreach tab in array array['teams', 'team_members', 'tracked_players', 'needs', 'need_players', 'need_matches', 'player_notes', 'asks', 'lineups', 'player_log', 'news_consent'] loop
    src := coalesce(nullif(d -> tab, 'null'), '[]'); added := 0;
    if jsonb_array_length(src) > 0 then
      -- only columns the copy has: a column added since gets its default. player_log's numbers may be taken, so it gets new ones
      select string_agg(quote_ident(c.column_name), ', ') into cols from information_schema.columns c
        where c.table_schema = 'public' and c.table_name = tab and src -> 0 ? c.column_name and not (tab = 'player_log' and c.column_name = 'id');
      cond := case tab
        when 'teams' then '($2 is null or r.id = $2) and r.id::text not in (select id from skip_) and exists (select 1 from jsonb_array_elements($3) m where m ->> ''team_id'' = r.id::text and m ->> ''user_id'' is not null)'
        when 'news_consent' then '$2 is null and r.user_id is not null'
        when 'need_matches' then 'exists (select 1 from public.needs n where n.id = r.need_id and ($2 is null or n.team_id = $2))'
        else '($2 is null or r.team_id = $2) and exists (select 1 from public.teams x where x.id = r.team_id)' end
        || case tab when 'team_members' then ' and r.user_id is not null' when 'asks' then ' and r.to_id is not null and r.from_id is not null'
          when 'player_notes' then ' and (not r.only_me or r.author_id is not null)'
          when 'need_players' then ' and exists (select 1 from public.needs n where n.id = r.need_id) and exists (select 1 from public.tracked_players k where k.team_id = r.team_id and k.player_key = r.player_key)'
          when 'player_log' then ' and not exists (select 1 from public.player_log l where l.team_id = r.team_id and l.player_key = r.player_key and l.kind = r.kind and l.at = r.at)' else '' end;
      execute format('insert into public.%I (%s) select %s from jsonb_populate_recordset(null::public.%I, $1) r where %s on conflict do nothing', tab, cols, cols, tab, cond) using src, one::uuid, coalesce(nullif(d -> 'team_members', 'null'), '[]');
      get diagnostics added = row_count;
    end if;
    return next;
  end loop;
  drop table skip_;
  set local session_replication_role = origin;
end $$;
