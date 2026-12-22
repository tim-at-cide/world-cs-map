-- One of the first sends got a connection error (525) from the other project: try once more after ten seconds.

create or replace function private.copy_outside() returns text
language plpgsql security definer set search_path = '' as $$
declare j jsonb; a text; ok boolean;
begin
  select data into j from private.backups where day = current_date;
  if j is null then perform private.backup(); select data into j from private.backups where day = current_date; end if;
  if j is null then return 'no copy to send'; end if;
  for i in 1..2 loop
    a := private.post_copy(current_date, j);
    ok := coalesce(a ~ '^[0-9a-f]{32}$', false);          -- another md5 than ours: an earlier copy from today is there already
    exit when ok or i = 2;
    perform pg_catalog.pg_sleep(10);
  end loop;
  if not ok then insert into private.runs (note) values ('the copy didn''t reach the other project: ' || coalesce(a, 'no answer')); end if;
  return case when not ok then 'failed: ' || coalesce(a, 'no answer') when a = md5(j::text) then 'sent' else 'already there' end;
end $$;
