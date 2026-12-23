-- The page moved from playerpool.app/map/ to playerpool.app/. The data files stay in map/.
create or replace function private.site() returns text language sql immutable set search_path = '' as $$ select 'https://playerpool.app/' $$;

-- the two functions that read the files, otherwise as they were
do $$
declare f regprocedure; was text; now_ text;
begin
  foreach f in array array['private.tick()', 'private.leetify_list()']::regprocedure[] loop
    was := pg_get_functiondef(f); now_ := regexp_replace(was, $r$private\.site\(\) \|\| '(data|extra|market|radar)\.json'$r$, $r$private.site() || 'map/\1.json'$r$, 'g');
    if now_ = was then raise exception '% reads no files from the site', f; end if;
    execute now_;
  end loop;
end $$;
