"""Checks that teams can't reach each other's lists. Needs a local Postgres: python3 supabase/tests/run.py "<connection>"

Makes a throwaway database, runs the migration in it and acts as different people, the way the site's API does.
"""
import pathlib, subprocess, sys, uuid

HERE = pathlib.Path(__file__).parent
CONN = sys.argv[1] if len(sys.argv) > 1 else ""
DB = "pp_test_" + uuid.uuid4().hex[:8]
ran = failed = 0


def psql(sql, db=DB):
    p = subprocess.run(["psql", f"{CONN} dbname={db}", "-XqAt", "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=verbose"],
                       input=sql, capture_output=True, text=True)
    return p.returncode == 0, (p.stdout if p.returncode == 0 else p.stderr).strip()


def act(who, sql):
    """who: a user id, or None for a visitor who isn't signed in"""
    role = "authenticated" if who else "anon"
    return psql(f"set request.jwt.claim.sub = '{who or ''}'; set role {role}; {sql}")


def check(name, got, want):
    global ran, failed
    ran += 1
    ok = want(got) if callable(want) else got == (True, want)
    if not ok:
        failed += 1
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"\n      got {got}"))


denied = lambda r: not r[0] and ("42501" in r[1] or "row-level security" in r[1])
refused = lambda r: not r[0]

ok, out = psql(f"create database {DB}", "postgres")
assert ok, out
try:
    for f in [HERE / "stub.sql", *sorted((HERE.parent / "migrations").glob("*.sql"))]:
        ok, out = psql(f.read_text())
        assert ok, f"{f.name}: {out}"

    def user(meta="{}"):
        return psql(f"insert into auth.users (email, raw_user_meta_data) values ('secret@x.se', '{meta}') returning id")[1]

    anna, bo, eve, cia = user('{"full_name": "anna"}'), user(), user('{"name": "eve"}'), user()
    check("name from Discord", act(anna, "select display_name from profiles"), "anna")
    check("email never used as a name", act(bo, "select display_name ~ '^Scout ' from profiles"), "t")

    P = act(anna, "select id from teams where personal_of is not null")[1]
    check("everyone gets a private workspace", (True, str(len(P))), "36")
    check("nobody else sees it", act(bo, f"select count(*) from teams where id = '{P}'"), "0")
    check("it can't be shared", act(anna, f"select create_invite('{P}')"), denied)
    check("nor left", act(anna, f"with d as (delete from team_members where team_id = '{P}' returning 1) select count(*) from d"), "0")
    check("nor deleted or renamed", act(anna, f"with d as (delete from teams where id = '{P}' returning 1), u as (update teams set name = 'x' where id = '{P}' returning 1) select (select count(*) from d) + (select count(*) from u)"), "0")
    check("a shared one can't be made private", act(anna, "update teams set personal_of = null"), denied)

    A = act(anna, "select create_team(' Alpha ')")[1]
    E = act(eve, "select create_team('Evil')")[1]
    inv = act(anna, f"select create_invite('{A}')")[1]
    check("invite is long", (True, str(len(inv))), "64")
    check("invite shows the team name", act(bo, f"select invite_team_name('{inv}')"), "Alpha")
    check("a visitor can't use an invite", act(None, f"select invite_team_name('{inv}')"), denied)
    check("join", act(bo, f"select join_team('{inv}')"), A)
    check("joining twice is fine", act(bo, f"select join_team('{inv}')"), A)
    check("joining twice uses one place", act(anna, "select uses_left from team_invites"), "9")
    check("made-up invite", act(eve, "select join_team('x')"), refused)
    check("members can't invite", act(bo, f"select create_invite('{A}')"), denied)
    check("members can't see invites", act(bo, "select count(id) from team_invites"), "0")
    check("owners can't read invite hashes", act(anna, "select token_hash from team_invites"), denied)

    add = lambda t, k, l="'target'": f"insert into tracked_players (team_id, player_key, nick, label) values ('{t}', '{k}', 'n', {l})"
    note = lambda t, k, b: f"insert into player_notes (team_id, player_key, body) values ('{t}', '{k}', '{b}')"
    check("add a player", act(anna, add(A, "ZywOo")), "")
    check("teammate sees who added them", act(bo, "select p.display_name from tracked_players t join profiles p on p.id = t.added_by"), "anna")
    check("same player twice is ignored", act(bo, add(A, "ZywOo") + " on conflict do nothing"), "")
    check("teammate changes the label", act(bo, "update tracked_players set label = 'backup' returning label"), "backup")
    check("unknown label", act(bo, add(A, "x", "'nope'")), refused)
    check("write a note", act(anna, note(A, "ZywOo", "calm caller")), "")
    check("teammate reads it", act(bo, "select body from player_notes"), "calm caller")
    check("teammate can't rewrite it", act(bo, "with u as (update player_notes set body = 'x' returning 1) select count(*) from u"), "0")
    check("teammate can't delete it", act(bo, "with u as (delete from player_notes returning 1) select count(*) from u"), "0")
    check("can't sign as someone else", act(bo, f"insert into player_notes (team_id, player_key, body, author_id) values ('{A}', 'k', 'b', '{anna}')"), denied)
    check("note too long", act(bo, note(A, "k", "x" * 2001)), refused)

    five = """'{"p": ["ZywOo", "", "", "", ""], "c": "", "b": ""}'"""
    line = lambda t, d=five: f"insert into lineups (team_id, name, data) values ('{t}', 'v1', {d})"
    check("save a lineup", act(anna, line(A)), "")
    check("teammate sees and changes it", act(bo, "update lineups set name = 'v2' returning name"), "v2")
    check("teammate can't delete it", act(bo, "with d as (delete from lineups returning 1) select count(*) from d"), "0")
    check("lineup must look like one", act(anna, line(A, "'[1]'")), refused)
    check("lineup has a size limit", act(anna, line(A, "'{\"p\": [\"" + "x" * 2100 + "\"]}'")), refused)
    check("outsider can't save one", act(eve, line(A)), denied)

    for t in "teams team_members tracked_players player_notes team_invites profiles lineups".split():
        check(f"a visitor can't read {t}", act(None, f"select 1 from {t}"), denied)
    for t in "tracked_players player_notes lineups".split():
        check(f"another team sees nothing in {t}", act(eve, f"select count(*) from {t}"), "0")
        check(f"another team can't change {t}", act(eve, f"with d as (delete from {t} returning 1) select count(*) from d"), "0")
    check("another team isn't visible", act(eve, "select string_agg(name, ',') from teams where personal_of is null"), "Evil")
    check("nor its people", act(eve, "select string_agg(display_name, ',') from profiles"), "eve")
    check("can't add to another team", act(eve, add(A, "x")), denied)
    check("can't write notes in another team", act(eve, note(A, "x", "hi")), denied)
    check("can't add yourself to a team", act(eve, f"insert into team_members (team_id, user_id) values ('{A}', '{eve}')"), denied)
    check("can't make yourself owner", act(bo, "update team_members set role = 'owner'"), denied)
    check("can't move a list to another team", act(bo, f"update tracked_players set team_id = '{E}'"), denied)
    check("members can't rename the team", act(bo, "with u as (update teams set name = 'x' returning 1) select count(*) from u"), "0")
    check("members can't remove others", act(bo, f"with u as (delete from team_members where user_id = '{anna}' returning 1) select count(*) from u"), "0")
    check("private functions can't be called", act(bo, "select private.on_signup()"), refused)

    psql("update team_invites set expires_at = now() - interval '1 minute'")
    check("expired invite", act(cia, f"select join_team('{inv}')"), refused)
    inv = act(anna, f"select create_invite('{A}')")[1]
    act(anna, "delete from team_invites")
    check("cancelled invite", act(cia, f"select join_team('{inv}')"), refused)
    inv = act(anna, f"select create_invite('{A}')")[1]
    act(cia, f"select join_team('{inv}')")
    check("owner removes someone", act(anna, f"with u as (delete from team_members where user_id = '{cia}' returning 1) select count(*) from u"), "1")
    check("who then sees nothing", act(cia, "select count(*) from tracked_players"), "0")

    psql(f"insert into tracked_players (team_id, player_key, nick) select '{A}', 'p' || g, 'n' from generate_series(1, 499) g")
    check("list stops at 500", act(bo, add(A, "one-more")), refused)

    check("owner deletes their account", act(anna, "select delete_my_account()"), "")
    check("the account is gone", psql(f"select count(*) from auth.users where id = '{anna}'"), "0")
    check("the longest member takes over", act(bo, f"select role from team_members where team_id = '{A}'"), "owner")
    check("the note stays without a name", act(bo, "select body, author_id is null from player_notes"), "calm caller|t")
    check("last one leaves", act(bo, f"delete from team_members where user_id = '{bo}' and team_id = '{A}'"), "")
    check("the empty team is deleted with its list", psql(f"select (select count(*) from teams where id = '{A}') + (select count(*) from tracked_players)"), "0")
    act(eve, note(E, "k", "b"))
    check("owner deletes the team", act(eve, "delete from teams"), "")
    check("nothing is left", psql("select (select count(*) from teams where personal_of is null) + (select count(*) from team_members m join teams t on t.id = m.team_id where t.personal_of is null) + (select count(*) from player_notes)"), "0")
    act(cia, "select create_team('Solo')")
    check("solo owner deletes their account", act(cia, "select delete_my_account()"), "")
    check("their workspaces go too", psql("select (select count(*) from teams where personal_of is null) + (select count(*) from teams where personal_of not in (select id from profiles))"), "0")
    check("and nobody else's", psql("select count(*) from teams where personal_of is not null"), "2")
    for i in range(11):
        last = act(bo, f"select create_team('t{i}')")
    check("no more than 10 shared workspaces each", last, refused)
    check("every table has row security", psql("select count(*) from pg_class c where relnamespace = 'public'::regnamespace and relkind = 'r' and not relrowsecurity"), "0")
finally:
    psql(f"drop database {DB} with (force)", "postgres")
print(f"\n{ran - failed} of {ran} passed")
sys.exit(failed > 0)
