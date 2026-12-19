-- The name is Playerpool, one word (Tim, 19 Dec 2026), also in what the Discord messages say. Nothing else changes.

create or replace function public.set_discord(team uuid, hook text) returns void
language plpgsql security definer set search_path = '' as $$
declare u text := replace(btrim(coalesce(hook, '')), '//discordapp.com/', '//discord.com/'); s integer;
begin
  if not private.is_owner(team) then raise exception 'Only an owner can set this up' using errcode = 'insufficient_privilege'; end if;
  if u = '' then delete from public.team_hooks where team_id = team; return; end if;
  if u !~ '^https://discord\.com/api/webhooks/[0-9]{15,22}/[A-Za-z0-9_-]{40,120}$' then
    raise exception 'That isn''t a Discord webhook link. It starts with https://discord.com/api/webhooks/' using errcode = 'check_violation'; end if;
  if exists (select 1 from public.team_hooks where team_id = team and created_at > now() - interval '10 seconds') then
    raise exception 'Wait a few seconds and try again' using errcode = 'check_violation'; end if;
  s := private.post_json(u, jsonb_build_object('content', 'Playerpool is connected. News about the players this workspace tracks will be posted here.', 'allowed_mentions', '{"parse": []}'::jsonb));
  if s not between 200 and 299 then raise exception 'Discord didn''t accept that link. Copy it again from the channel''s settings' using errcode = 'check_violation'; end if;
  insert into public.team_hooks (team_id, url) values (team, u)
    on conflict (team_id) do update set url = excluded.url, last_at = now(), fails = 0, created_at = now();
end $$;

create or replace function private.send_discord() returns integer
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
      if char_length(body) + char_length(l[i]) > 1800 then body := body || chr(10) || '…and ' || (n - i + 1) || ' more on Playerpool'; exit; end if;
      body := body || case when body = '' then '' else chr(10) end || l[i];
    end loop;
    s := private.post_json(h.url, jsonb_build_object('content', body, 'allowed_mentions', '{"parse": []}'::jsonb));
    if s between 200 and 299 then update public.team_hooks set last_at = now(), fails = 0 where team_id = h.team_id; sent := sent + 1;
    elsif s in (401, 404) or h.fails >= 20 then delete from public.team_hooks where team_id = h.team_id;   -- the channel's link was removed
    else update public.team_hooks set fails = fails + 1 where team_id = h.team_id; end if;
  end loop;
  return sent;
end $$;
