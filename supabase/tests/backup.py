"""The daily copy: does it reach the other project, can nobody touch it there, and does everything come back from it?

python3 supabase/tests/backup.py "<connection>": makes throwaway databases, one as the site's, one as the other project, one as a new start.
"""
import json, pathlib, subprocess, sys, uuid

HERE = pathlib.Path(__file__).parent
CONN = sys.argv[1] if len(sys.argv) > 1 else ""
MAIN, AWAY, NEW = (f"pp_{n}_{uuid.uuid4().hex[:8]}" for n in ("main", "away", "new"))
ran = failed = 0


def psql(db, sql):
    p = subprocess.run(["psql", f"{CONN} dbname={db}", "-XqAt", "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=verbose"], input=sql, capture_output=True, text=True)
    return p.returncode == 0, (p.stdout if p.returncode == 0 else p.stderr).strip()


def q(db, sql):
    ok, out = psql(db, sql)
    assert ok, out
    return out


def check(name, got, want):
    global ran, failed
    ran += 1
    ok = want(got) if callable(want) else got == want
    failed += not ok
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"\n      got {got}"))


def site(db):
    q("postgres", f"create database {db}")
    for f in [HERE / "stub.sql", *(HERE / "stub_jobs.sql" if "jobs" in g.name else g for g in sorted((HERE.parent / "migrations").glob("*.sql")))]:
        q(db, f.read_text())


def user(db, name, discord=None, confirmed="now()"):
    u = q(db, f"insert into auth.users (email, email_confirmed_at, raw_user_meta_data) values ('{name}@x.se', {confirmed}, '{{\"full_name\": \"{name}\"}}') returning id")
    if discord: q(db, f"insert into auth.identities values ('{u}', 'discord', '{discord}')")
    return u


act = lambda db, who, sql: q(db, f"set request.jwt.claim.sub = '{who}'; set role authenticated; {sql}")
TABLES = ("teams", "team_members", "tracked_players", "needs", "need_players", "need_matches", "player_notes", "asks", "lineups", "player_log", "news_consent")
def everything(db):
    return {t: sorted(json.dumps({k: v for k, v in r.items() if not (t == "player_log" and k == "id")}, sort_keys=True)
                      for r in json.loads(q(db, f"select coalesce(jsonb_agg(to_jsonb(t)), '[]') from public.{t} t"))) for t in TABLES}
quote = lambda j: "$copy$" + j + "$copy$::jsonb"
RESTORE = (HERE.parent / "backup/restore.sql").read_text()
restore = lambda db, j, one="null": q(db, f"begin; {RESTORE} select string_agg(added::text, ' ') from pg_temp.restore({quote(j)}, {one}); commit;")
anon = lambda sql: psql(AWAY, "set role anon; " + sql)
refused = lambda r: not r[0]

try:
    site(MAIN)
    anna, bo, cia = user(MAIN, "anna", "111"), user(MAIN, "bo", "222"), user(MAIN, "cia", "333")
    act(MAIN, anna, "select set_news(true)")
    eva, fia = user(MAIN, "Eva"), user(MAIN, "fia")   # these two use email
    for p in (eva, fia): act(MAIN, p, "insert into tracked_players (team_id, player_key, nick) select id, 'E', 'e' from teams where personal_of is not null")
    W = act(MAIN, anna, "select create_team('Alpha')")
    tok = act(MAIN, anna, f"select create_invite('{W}')")
    for p in (bo, cia): act(MAIN, p, f"select join_team('{tok}')")
    priv = {p: act(MAIN, p, "select id from teams where personal_of is not null") for p in (anna, bo, cia)}
    for p, w in ((anna, W), (bo, W), (anna, priv[anna]), (cia, priv[cia])):
        k = "Donk" if p == anna else f"fc:{p}"
        act(MAIN, p, f"insert into tracked_players (team_id, player_key, nick, owner_id) values ('{w}', '{k}', 'n''\"ick', '{p}')")
        act(MAIN, p, f"insert into player_notes (team_id, player_key, body, verdict) values ('{w}', '{k}', $$åäö \"{p}\" \\ 100%$$, 'sign')")
        act(MAIN, p, f"insert into player_notes (team_id, player_key, body, only_me) values ('{w}', '{k}', 'mine', true)")
        act(MAIN, p, f"insert into lineups (team_id, name, data) values ('{w}', 'Five {k[:8]}', '{{\"p\": [\"{k}\", null, null, null, null], \"c\": \"\"}}')")
        act(MAIN, p, f"insert into needs (team_id, name, suggest, roles) values ('{w}', 'Report {k[:8]}', true, '{{awp}}')")
        n = q(MAIN, f"select id from needs where team_id = '{w}' and name = 'Report {k[:8]}'")
        act(MAIN, p, f"insert into need_players (need_id, team_id, player_key) values ('{n}', '{w}', '{k}')")
        q(MAIN, f"insert into need_matches (need_id, player_key, nick, fresh, hidden) values ('{n}', 'Zz', 'zz', false, true)")
    act(MAIN, anna, f"insert into asks (team_id, player_key, nick, to_id) values ('{W}', 'Donk', 'donk', '{bo}')")
    before = everything(MAIN)
    check("there's something of everything", [t for t in TABLES if not before[t]], [])

    # sending it
    q("postgres", f"create database {AWAY}"); q(AWAY, "alter default privileges in schema public grant execute on functions to anon, authenticated;")
    q(AWAY, (HERE.parent / "backup/setup.sql").read_text()); q(AWAY, "insert into private.writer (key_hash) values (sha256('right'))")
    q(MAIN, """create table test.sent (d date, j jsonb, a text);
      create or replace function private.post_copy(d date, j jsonb) returns text language sql as $$ insert into test.sent values (d, j); select md5(j::text) $$""")
    check("sent", q(MAIN, "select private.copy_outside()"), "sent")
    copy = q(MAIN, "select j::text from test.sent")
    keep = lambda key="right", day="current_date", j=copy: anon(f"select keep_copy('{key}', {day}, {quote(j)})")
    check("arrives whole", keep(), (True, q(MAIN, "select md5(j::text) from test.sent")))
    check("a wrong key gets nowhere", keep("wrong"), refused)
    check("nor no key", anon(f"select keep_copy(null, current_date, {quote(copy)})"), refused)
    check("only today's", keep(day="current_date - 3"), refused)
    check("only a copy", keep(j='{"teams": null}'), refused)
    check("the day's first copy can't be replaced", (keep(j='{"teams": []}')[1], q(AWAY, "select data = " + quote(copy) + " from private.copies")), (q(AWAY, "select md5(data::text) from private.copies"), "t"))
    for who in ("anon", "authenticated"):
        for sql in ("select 1 from private.copies", "delete from private.copies", "select key_hash from private.writer"):
            check(f"{who} can't: {sql}", psql(AWAY, f"set role {who}; {sql}"), refused)
    check("the date can be read", anon("select last_copy() = current_date"), (True, "t"))
    q(AWAY, "insert into private.copies select current_date - i, '{\"teams\": []}' from generate_series(1, 12) i; delete from private.copies where day = current_date"); keep()
    check("a week is kept", q(AWAY, "select count(*) || ' ' || (max(day) - min(day)) from private.copies"), "7 6")
    q(MAIN, "create or replace function private.post_copy(d date, j jsonb) returns text language sql as $$ select 'answered 500' $$")
    check("when it doesn't arrive, it's written down", (q(MAIN, "select private.copy_outside()"), q(MAIN, "select count(*) from private.runs where note like 'the copy didn%'")), ("failed: answered 500", "1"))
    check("a silent answer counts as failed", q(MAIN, "create or replace function private.post_copy(d date, j jsonb) returns text language sql as $$ select null::text $$; select private.copy_outside()"), "failed: no answer")

    # someone deletes things by mistake
    restore(MAIN, copy); check("nothing gone: nothing changes", everything(MAIN), before)
    act(MAIN, anna, f"delete from teams where id = '{W}'"); check("a workspace deleted by mistake", q(MAIN, f"select count(*) from teams where id = '{W}'"), "0")
    act(MAIN, cia, "delete from player_notes")
    restore(MAIN, copy, f"'{W}'"); part = everything(MAIN)
    check("only that workspace comes back", ([x for x in before["teams"] if x not in part["teams"]], len(before["player_notes"]) - len(part["player_notes"])), ([], 2))
    restore(MAIN, copy); check("all of it comes back, exactly as it was", {t: before[t] == v for t, v in everything(MAIN).items()}, dict.fromkeys(TABLES, True))
    act(MAIN, anna, f"update tracked_players set stage = 'talks' where player_key = 'Donk'"); restore(MAIN, copy)
    check("newer changes stay", q(MAIN, "select string_agg(distinct stage, ',') from tracked_players where player_key = 'Donk'"), "talks")
    check("the triggers are on again", (act(MAIN, bo, f"insert into tracked_players (team_id, player_key, nick) values ('{W}', 'New', 'new')"), q(MAIN, "select count(*) from player_log where player_key = 'New'")), ("", "1"))
    act(MAIN, cia, "select delete_my_account()"); restore(MAIN, copy)
    check("a deleted account isn't brought back", q(MAIN, f"select (select count(*) from profiles where id = '{cia}') + (select count(*) from teams where id = '{priv[cia]}') + (select count(*) from team_members where user_id = '{cia}')"), "0")

    # everything is lost: a new project, where anna and bo have signed in again and cia hasn't
    site(NEW); anna2, bo2 = user(NEW, "anna", "111"), user(NEW, "bo", "222"); user(NEW, "dan", "444"); eva2, fia2 = user(NEW, "eva"), user(NEW, "fia", confirmed="null"); restore(NEW, copy)
    see = lambda p, sql: act(NEW, p, sql)
    check("anna has both workspaces again", see(anna2, "select count(*) from teams"), "2")
    check("her private one is still one", q(NEW, f"select count(*) from teams where personal_of = '{anna2}'"), "1")
    check("with what was in it", see(anna2, "select count(*) from tracked_players k join teams t on t.id = k.team_id where personal_of is not null"), "1")
    check("she owns the shared one", see(anna2, f"select role from team_members where user_id = '{anna2}' and team_id = '{W}'"), "owner")
    check("notes are theirs, private ones too", (see(anna2, "select count(*) from player_notes"), see(bo2, "select count(*) from player_notes")), ("5", "3"))
    check("nobody sees more than before", see(bo2, f"select count(*) from player_notes where only_me and author_id <> '{bo2}'"), "0")
    check("on the player", see(bo2, "select count(*) from tracked_players where owner_id = auth.uid()"), "1")
    check("not for us stays", see(bo2, "select count(*) from need_matches where hidden"), "2")
    check("the question is still open", see(bo2, "select count(*) from asks where to_id = auth.uid()"), "1")
    check("who hasn't come back: no private workspace, no access", q(NEW, f"select (select count(*) from teams where id = '{priv[cia]}') || ' ' || (select count(*) from team_members where team_id = '{W}')"), "0 2")
    check("who said yes to news", q(NEW, "select string_agg(email, ',') from private.news_list()"), "anna@x.se")
    check("signed in by email: hers again", act(NEW, eva2, "select count(*) from tracked_players"), "1")
    check("not for an address nobody has confirmed", act(NEW, fia2, "select count(*) from tracked_players"), "0")
    check("the copy holds no addresses", "@x.se" in copy, False)
    check("they can go on working", see(anna2, f"insert into tracked_players (team_id, player_key, nick) values ('{W}', 'New', 'new'); select count(*) from player_log where player_key = 'New'"), "1")
finally:
    for db in (MAIN, AWAY, NEW): psql("postgres", f"drop database if exists {db} with (force)")
print(f"\n{ran - failed} of {ran} passed")
sys.exit(failed > 0)
