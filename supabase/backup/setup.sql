-- The other Supabase project, "Playerpool backup" (ytsxscpgrnvqmsxnnskt, Stockholm): a copy of the workspaces a day,
-- for when the main project is lost. This is all there is in it. Not a migration of the main database.
--
-- The main database holds a key that can add today's copy and nothing else: it can't read, change or delete what is here.
-- Copies older than a week go when a new one arrives (the privacy page says a week). So if the main project
-- disappears, the last seven stay for as long as it takes.

begin;
create schema if not exists private;
revoke all on schema private from public;
alter default privileges in schema public revoke execute on functions from public, anon, authenticated;

create table private.copies (day date primary key, data jsonb not null, got_at timestamptz not null default now());
create table private.writer (one boolean primary key default true check (one), key_hash bytea not null);   -- sha256 of the key
revoke all on all tables in schema private from public, anon, authenticated;

-- answers with the md5 of what was stored, so the sender knows it arrived whole
create function public.keep_copy(key text, day date, copy jsonb) returns text
language plpgsql security definer set search_path = '' as $$
#variable_conflict use_variable
declare m text;
begin
  if not exists (select 1 from private.writer w where w.key_hash = sha256(convert_to(key, 'UTF8'))) then
    raise exception 'wrong key' using errcode = 'insufficient_privilege'; end if;
  if day is null or abs(day - current_date) > 1 then raise exception 'only today''s copy' using errcode = 'check_violation'; end if;
  if jsonb_typeof(copy -> 'teams') is distinct from 'array' or octet_length(copy::text) > 50 * 1024 * 1024 then
    raise exception 'not a copy of the workspaces' using errcode = 'check_violation'; end if;
  insert into private.copies (day, data) values (day, copy) on conflict do nothing;      -- the day's first copy stays
  delete from private.copies c where c.day <= current_date - 7;
  select md5(c.data::text) into m from private.copies c where c.day = day;
  return m;
end $$;

-- for .github/workflows/backup-check.yml: only the date
create function public.last_copy() returns date
language sql stable security definer set search_path = '' as $$ select max(day) from private.copies $$;

revoke execute on function public.keep_copy(text, date, jsonb), public.last_copy() from public, anon, authenticated;
grant execute on function public.keep_copy(text, date, jsonb), public.last_copy() to anon;
commit;
