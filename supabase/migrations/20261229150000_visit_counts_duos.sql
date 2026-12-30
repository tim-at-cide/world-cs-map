-- Visits to Duos & trios are counted like the other pages: the same function, with 'start:duos' and 'page:duos' on the list.

begin;

create or replace function public.count_visit(what text, src text, phone boolean) returns void
language plpgsql security definer set search_path = '' as $$
declare d date := (now() at time zone 'Europe/Stockholm')::date; s text := lower(coalesce(count_visit.src, ''));
begin
  if count_visit.what is null or count_visit.what not in ('visit', 'stay:30s', 'stay:3m',
    'start:home', 'start:map', 'start:pro', 'start:low', 'start:upcoming', 'start:duos', 'start:market', 'start:team', 'start:scouting', 'start:me', 'start:profile', 'start:teamprof',
    'page:home', 'page:map', 'page:pro', 'page:low', 'page:upcoming', 'page:duos', 'page:market', 'page:team', 'page:scouting', 'page:me', 'page:profile', 'page:teamprof',
    'do:search', 'do:filter', 'do:lineup', 'do:star', 'do:link', 'do:picture', 'do:out', 'do:signin', 'do:signedin') then return; end if;
  if s !~ '^[a-z0-9][a-z0-9._-]{0,39}$' then s := 'other'; end if;
  if not exists (select 1 from private.visit_counts c where c.day = d and c.src = s)
     and (select count(distinct c.src) from private.visit_counts c where c.day = d) >= 60 then s := 'other'; end if;
  insert into private.visit_counts as c (day, what, src, phone) values (d, count_visit.what, s, coalesce(count_visit.phone, false))
    on conflict on constraint visit_counts_pkey do update set n = least(c.n + 1, 1000000000);
end $$;

commit;
