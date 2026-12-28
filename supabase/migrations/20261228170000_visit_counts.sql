-- How the site is used, as totals per day: how many visits, where they came from and what was used in them.
-- One number per day, thing, source and kind of screen. Nothing about who: no id, no address, no time of day.
-- The page (COUNT in index.html) sends each thing at most once per visit, so the numbers are visits, not clicks.

begin;

create table private.visit_counts (
  day date not null,
  what text not null,
  src text not null,          -- where the visit came from: x, google, a site's name, or the tag in ?from=
  phone boolean not null,
  n integer not null default 1,
  primary key (day, what, src, phone)
);
alter table private.visit_counts enable row level security;
revoke all on private.visit_counts from public, anon, authenticated;

-- who may read the totals; added by hand
create table private.admins (user_id uuid primary key references auth.users (id) on delete cascade);
alter table private.admins enable row level security;
revoke all on private.admins from public, anon, authenticated;

-- Anyone can call this, so what it stores is bounded: only the things listed here, and at most 60 sources a day.
create function public.count_visit(what text, src text, phone boolean) returns void
language plpgsql security definer set search_path = '' as $$
declare d date := (now() at time zone 'Europe/Stockholm')::date; s text := lower(coalesce(count_visit.src, ''));
begin
  if count_visit.what is null or count_visit.what not in ('visit', 'stay:30s', 'stay:3m',
    'start:home', 'start:map', 'start:pro', 'start:low', 'start:upcoming', 'start:market', 'start:team', 'start:scouting', 'start:me', 'start:profile', 'start:teamprof',
    'page:home', 'page:map', 'page:pro', 'page:low', 'page:upcoming', 'page:market', 'page:team', 'page:scouting', 'page:me', 'page:profile', 'page:teamprof',
    'do:search', 'do:filter', 'do:lineup', 'do:star', 'do:link', 'do:picture', 'do:out', 'do:signin', 'do:signedin') then return; end if;
  if s !~ '^[a-z0-9][a-z0-9._-]{0,39}$' then s := 'other'; end if;
  if not exists (select 1 from private.visit_counts c where c.day = d and c.src = s)
     and (select count(distinct c.src) from private.visit_counts c where c.day = d) >= 60 then s := 'other'; end if;
  insert into private.visit_counts as c (day, what, src, phone) values (d, count_visit.what, s, coalesce(count_visit.phone, false))
    on conflict on constraint visit_counts_pkey do update set n = least(c.n + 1, 1000000000);
end $$;

-- the totals for the last so many days, for numbers.html. "again" is a page opened again (refreshed, Back, or after signing in)
create function public.visit_numbers(days integer default 7) returns jsonb
language plpgsql stable security definer set search_path = '' as $$
declare d0 date := (now() at time zone 'Europe/Stockholm')::date - least(greatest(coalesce(visit_numbers.days, 7), 1), 400) + 1;
begin
  if auth.uid() is null or not exists (select 1 from private.admins a where a.user_id = auth.uid()) then
    raise exception 'Only for the person who runs the site' using errcode = 'insufficient_privilege'; end if;
  return jsonb_build_object(
    'since', (select min(c.day) from private.visit_counts c),
    'days', (select coalesce(jsonb_agg(jsonb_build_array(g.day::date, coalesce(x.v, 0), coalesce(x.p, 0), coalesce(x.a, 0), (select count(*) from public.profiles p where (p.created_at at time zone 'Europe/Stockholm')::date = g.day::date)) order by g.day), '[]')
      from generate_series(d0, (now() at time zone 'Europe/Stockholm')::date, interval '1 day') g(day)
      left join (select c.day, sum(c.n) filter (where c.src <> 'again') v, sum(c.n) filter (where c.src <> 'again' and c.phone) p, sum(c.n) filter (where c.src = 'again') a
        from private.visit_counts c where c.what = 'visit' and c.day >= d0 group by c.day) x on x.day = g.day::date),
    'what', (select coalesce(jsonb_object_agg(x.src, x.w), '{}') from (
      select y.src, jsonb_object_agg(y.what, y.n) w from (select c.src, c.what, sum(c.n) n from private.visit_counts c where c.day >= d0 group by 1, 2) y group by y.src) x));
end $$;

revoke execute on function public.count_visit(text, text, boolean), public.visit_numbers(integer) from public, anon, authenticated;
grant execute on function public.count_visit(text, text, boolean) to anon, authenticated;
grant execute on function public.visit_numbers(integer) to authenticated;

commit;
