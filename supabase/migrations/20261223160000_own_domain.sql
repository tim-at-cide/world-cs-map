-- The site's own domain, playerpool.app. The old address forwards there.
create or replace function private.site() returns text language sql immutable set search_path = '' as $$ select 'https://playerpool.app/map/' $$;

-- as before, but the address comes from private.site()
create or replace function private.leetify_list() returns integer
language plpgsql security definer set search_path = '' as $$
declare n integer; d jsonb := private.fetch_json(private.site() || 'radar.json');
begin
  create temp table t on commit drop as
    select pid, row_number() over (order by elo desc, pid)::integer as ord from (
      select a ->> 9 as pid, max((a ->> 11)::numeric) as elo from jsonb_array_elements(d -> 'rows') a
      where a ->> 3 <> 'pool' and a ->> 9 ~ '^[0-9a-f-]{36}$' and jsonb_typeof(a -> 11) = 'number' group by 1) x
    order by elo desc, pid limit 2000;
  select count(*) into n from pg_temp.t;
  if n = 0 then return 0; end if;                                 -- a broken file doesn't empty the list
  delete from private.leetify_marks m where not exists (select 1 from pg_temp.t where t.pid = m.pid);
  insert into private.leetify_marks (pid, ord) select pid, ord from pg_temp.t on conflict (pid) do update set ord = excluded.ord;
  drop table pg_temp.t;
  return n;
end $$;
