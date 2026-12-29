"""Checks that teams can't reach each other's lists. Needs a local Postgres: python3 supabase/tests/run.py "<connection>"

Makes a throwaway database, runs the migration in it and acts as different people, the way the site's API does.
"""
import copy, json, pathlib, re, subprocess, sys, uuid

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
    for f in [HERE / "stub.sql", *(HERE / "stub_jobs.sql" if "jobs" in g.name else g for g in sorted((HERE.parent / "migrations").glob("*.sql")))]:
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
    check("note too long", act(bo, note(A, "k", "x" * 4001)), refused)

    five = """'{"p": ["ZywOo", "", "", "", ""], "c": "", "b": ""}'"""
    line = lambda t, d=five: f"insert into lineups (team_id, name, data) values ('{t}', 'v1', {d})"
    check("save a lineup", act(anna, line(A)), "")
    check("teammate sees and changes it", act(bo, "update lineups set name = 'v2' returning name"), "v2")
    check("teammate can't delete it", act(bo, "with d as (delete from lineups returning 1) select count(*) from d"), "0")
    check("lineup must look like one", act(anna, line(A, "'[1]'")), refused)
    check("lineup has a size limit", act(anna, line(A, "'{\"p\": [\"" + "x" * 2100 + "\"]}'")), refused)
    check("outsider can't save one", act(eve, line(A)), denied)

    for t in "teams team_members tracked_players player_notes team_invites profiles lineups reports needs need_matches need_players player_events team_hooks asks player_log".split():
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
    # ---------- news, needs, reports, Discord, with the site's real files ----------
    SITE = "https://playerpool.app/map/"   # where the data files are
    files = {f: json.loads((HERE.parent.parent / "map" / f).read_text()) for f in ("data.json", "extra.json", "market.json")}

    def publish(fs):
        psql("truncate test.files;" + "".join(f"insert into test.files values ('{SITE}{f}', $j${json.dumps(j)}$j$);" for f, j in fs.items()))

    q = lambda sql: psql(sql)[1]
    tick = lambda: q("select private.tick()")
    dan, liv, out = user('{"full_name": "dan"}'), user('{"full_name": "liv"}'), user()
    W = act(dan, "select create_team('Scouts')")[1]
    act(liv, f"select join_team('{act(dan, f'select create_invite({chr(39)}{W}{chr(39)})')[1]}')")
    publish(files)
    check("first run tells no news", (True, tick()), "0 news, 0 Discord messages")
    check("every player is read", (True, q("select count(*) from private.player_state")), str(len({n[14] or n[0] + "|" + n[1] for n in files["data.json"]["nodes"]})))
    check("same data again, no news", (True, tick()), "0 news, 0 Discord messages")

    nodes = files["data.json"]["nodes"]
    pick = lambda st, n=0: [x for x in nodes if x[7] == st and x[14] and x[8 if st != "free" else 0]][n]
    mover, leaver, benched, other = pick("signed", 0), pick("signed", 50), pick("signed", 90), pick("signed", 130)
    for x in (mover, leaver, benched):
        act(dan, f"insert into tracked_players (team_id, player_key, nick) values ('{W}', $k${x[14]}$k$, $k${x[0]}$k$)")
    fc = next(x for x in nodes if x[22] and x[7] == "signed" and x not in (mover, leaver, benched, other))
    act(dan, f"insert into tracked_players (team_id, player_key, nick) values ('{W}', 'fc:{fc[22][0]}', 'talent')")
    psql(f"update private.player_state set pid = null where pid = '{fc[22][0]}'")
    need = lambda who, t, **k: act(who, f"insert into needs (team_id, name, {', '.join(k)}) values ('{t}', 'n', {', '.join(json.dumps(v).replace(chr(34), chr(39)) for v in k.values())}) returning id")
    ok1, nd = need(dan, W, role="awp", max_age=23, avail=True)
    fits = int(act(dan, f"select count(*) from need_matches where need_id = '{nd}'")[1])
    check("a need finds players at once", (True, "yes" if 0 < fits < 200 else str(fits)), "yes")
    check("they really are AWPers of 23 or less who could be had", (True, q(f"select count(*) from need_matches m join private.player_state s on s.key = m.player_key where m.need_id = '{nd}' and not ('awp' = any(s.roles) and s.birth > current_date - interval '24 years' and s.avail is not null)")), "0")
    check("which is not news", act(dan, "select count(*) from my_feed() where kind = 'need'"), "0")
    ok3, nd3 = act(dan, f"insert into needs (team_id, name, roles, all_roles, ccs, kinds) values ('{W}', 'n', '{{rifle,lurk}}', false, '{{dk,se}}', '{{free}}') returning id")
    check("several roles, nationality and why they're available", (True, q(f"select count(*) > 0 and bool_and((s.roles && '{{rifle,lurk}}') and (s.ccs && '{{dk,se}}') and s.avail = 'free') from need_matches m join private.player_state s on s.key = m.player_key where m.need_id = '{nd3}'")), "t")
    for c, v in (("roles", "'{god}'"), ("kinds", "'{x}'"), ("ccs", "'{\"<b>\"}'"), ("min_age", "3"), ("min_leave", "200")): check(f"made-up {c}", act(dan, f"insert into needs (team_id, name, {c}) values ('{W}', 'n', {v})"), refused)
    act(dan, f"delete from needs where id = '{nd3}'")
    check("outsider sees no needs or matches", act(out, "select (select count(*) from needs) + (select count(*) from need_matches)"), "0")
    check("outsider can't add a need", need(out, W, role="awp"), denied)
    check("unknown role", need(dan, W, role="god"), refused)

    hook = "https://discord.com/api/webhooks/123456789012345678/" + "a" * 68
    psql("grant execute on function public.set_discord(uuid, text) to authenticated")   # off on the site for now; still tested
    check("members can't connect Discord", act(liv, f"select set_discord('{W}', '{hook}')"), denied)
    check("only Discord addresses", act(dan, f"select set_discord('{W}', 'https://evil.example/api/webhooks/123456789012345678/{'a' * 68}')"), refused)
    check("connect Discord", act(dan, f"select set_discord('{W}', '{hook}')"), "")
    check("says so in the channel", (True, q("select b->>'content' like 'Playerpool is connected%' from test.posts")), "t")
    check("the link can't be read back", act(dan, "select url from team_hooks"), denied)
    check("members see that it's on", act(liv, "select count(team_id) from team_hooks"), "1")

    fs = copy.deepcopy(files); by = {x[14]: x for x in fs["data.json"]["nodes"]}
    by[mover[14]][8] = "New *Team* @everyone"; by[leaver[14]][7], by[leaver[14]][8] = "free", ""; by[benched[14]][7] = "benched"; by[other[14]][8] = "Elsewhere"
    awp = next(x for x in fs["data.json"]["nodes"] if x[17] in ("awp", "awper") and x[16] > "2004-06" and x[7] == "signed" and q(f"select avail is null from private.player_state where key = $k${x[14]}$k$") == "t")
    awp[7] = "benched"
    rum = dict(files["market.json"]["rumours"][0], key=mover[14], nick=mover[0], to="Dream Team", state="open", stage="reported", kind="move", q="medium", who="HLTV", src="https://x.test/1")
    fs["market.json"]["rumours"] = fs["market.json"]["rumours"] + [rum, dict(rum, who="someone", q="low")]
    publish(fs)
    check("news found", (True, tick()), lambda g: g[1].endswith(", 1 Discord messages"))
    feed = act(liv, "select kind || ' ' || player_key || ' ' || coalesce(info->>'team', info->>'to', '') from my_feed() order by 1")[1].split("\n")
    for w in (f"joined {mover[14]} New *Team* @everyone", f"free {leaver[14]} ", f"benched {benched[14]} {benched[8]}", f"rumour {mover[14]} Dream Team", f"need {awp[14]} "):
        check(f"told: {w}", (True, str(w in feed)), "True")
    check("a tracked talent turning pro", (True, str(any(x.startswith(f"pro fc:{fc[22][0]}") for x in feed))), "True")
    check("one rumour, not one per outlet", (True, str(sum(x.startswith("rumour ") for x in feed))), "1")
    check("nothing about players nobody tracks", (True, str(any(other[14] in x for x in feed))), "False")
    check("nor for someone outside", act(out, "select count(*) from my_feed()"), "0")
    post = q("select b->>'content' from test.posts order by id desc limit 1")
    psql("revoke execute on function public.set_discord(uuid, text) from authenticated")
    check("Discord message can't ping or format", (True, str("@" not in post and "*" not in post and "joined New Team everyone" in post)), "True")
    check("pings are off as well", (True, q("select b->'allowed_mentions' from test.posts order by id desc limit 1")), '{"parse": []}')
    check("told only once", (True, tick()), "0 news, 0 Discord messages")
    fs["market.json"]["rumours"] = [dict(x, state="dead", stage="dead") if x["key"] == mover[14] else x for x in fs["market.json"]["rumours"]]; publish(fs); tick()
    check("told when a rumour is off", act(dan, f"select count(*) from my_feed() where kind = 'rumour_off' and info->>'to' = 'Dream Team'"), "1")

    # ---------- notes with a verdict, notes to yourself, questions, stages, who's on a player ----------
    one = lambda who, sql: act(who, f"with d as ({sql} returning 1) select count(*) from d")
    M = mover[14]; me_ = lambda who: act(who, "select auth.uid()")[1]
    vnote = lambda t, k, b="''", v="null", only="false": f"insert into player_notes (team_id, player_key, body, verdict, based_on, only_me) values ('{t}', $k${k}$k$, {b}, {v}, '4 demos', {only})"
    check("the old reports are closed", act(liv, f"insert into reports (team_id, player_key, verdict) values ('{W}', 'k', 'sign')"), denied)
    check("neither text nor verdict", act(liv, vnote(W, M)), refused)
    check("unknown verdict", act(liv, vnote(W, M, "'x'", "'maybe'")), refused)
    ask = lambda who, to, k=M: act(who, f"insert into asks (team_id, player_key, nick, to_id) values ('{W}', $k${k}$k$, 'n', '{to}')")
    check("ask a colleague", ask(dan, liv), "")
    check("ask twice", ask(dan, liv), refused)
    check("can't ask someone outside", ask(dan, out), refused)
    check("outsider can't ask", ask(out, dan), denied)
    check("can't ask yourself", ask(dan, dan), refused)
    check("can't ask in someone else's name", act(liv, f"insert into asks (team_id, player_key, nick, to_id, from_id) values ('{W}', 'k', 'n', '{dan}', '{dan}')"), denied)
    check("note to yourself", act(liv, vnote(W, M, "'between us'", "null", "true")), "")
    check("is hidden from colleagues and owners", act(dan, "select count(*) from player_notes"), "0")
    check("an owner can't delete it", one(dan, "delete from player_notes"), "0")
    check("isn't in their news", act(dan, "select count(*) from my_feed() where kind = 'note'"), "0")
    check("and doesn't answer the question", act(dan, "select count(*) from asks where done_at is null"), "1")
    check("a verdict is enough", act(liv, vnote(W, M, "'aim'", "'sign'")), "")
    check("colleague reads it and gets news", act(dan, "select (select body from player_notes) || (select info->>'verdict' from my_feed() where kind = 'note')"), "aimsign")
    check("not news to the one who wrote it", act(liv, "select count(*) from my_feed() where kind = 'note'"), "0")
    check("which answers the question", act(dan, "select count(*) from asks where done_at is null"), "0")
    check("colleague can't change it", one(dan, "update player_notes set verdict = 'pass'"), "0")
    check("outsider sees no notes, questions or history", act(out, "select (select count(*) from player_notes) + (select count(*) from asks) + (select count(*) from player_log)"), "0")

    move = lambda who, sets, k=M: one(who, f"update tracked_players set {sets} where player_key = $k${k}$k$")
    check("starts as watching", act(liv, f"select stage from tracked_players where player_key = $k${M}$k$"), "watching")
    psql("update player_log set at = at - interval '1 hour'")
    check("move on", move(liv, "stage = 'shortlist'"), "1"); move(liv, "stage = 'talks'")
    check("changing your mind is one line of history", act(dan, f"select string_agg(kind || coalesce(info->>'stage', ''), ',' order by id) from player_log where player_key = $k${M}$k$ and kind <> 'asked'"), "addedwatching,stagetalks")
    check("a colleague hears about it", act(dan, "select string_agg(info->>'stage', ',') from my_feed() where kind = 'moved'"), "talks")
    check("unknown stage", move(liv, "stage = 'x'"), refused)
    check("put someone on a player", move(dan, f"owner_id = '{liv}'"), "1")
    check("but nobody from outside", move(dan, f"owner_id = '{out}'"), refused)
    check("the history can't be written by hand", act(dan, f"insert into player_log (team_id, player_key, nick, kind) values ('{W}', 'k', 'n', 'stage')"), denied)
    check("nor changed", act(dan, "update player_log set kind = 'x'"), denied)
    put = lambda who, n, t=W, k=M: act(who, f"insert into need_players (need_id, team_id, player_key) values ('{n}', '{t}', $k${k}$k$)")
    logs = lambda: q(f"select string_agg(kind || coalesce(info->>'reports', ''), ',' order by id) from player_log where player_key = $k${M}$k$ and kind like '%report'") or ""
    ok4, rep2 = act(dan, f"insert into needs (id, team_id, name, about, suggest) values (gen_random_uuid(), '{W}', 'Talents', 'for the academy', false) returning id")
    check("a report without suggestions finds nobody", (ok4, q(f"select count(*) from need_matches where need_id = '{rep2}'")), "0")
    psql("update player_log set at = at - interval '1 hour'")
    check("put them in a report", put(dan, nd), ""); check("and in a second one", put(dan, rep2), "")
    check("told in one line", (True, logs()), 'report["n", "Talents"]')
    check("a colleague hears about it", act(liv, "select info->>'reports' from my_feed() where kind = 'report'"), '["n", "Talents"]')
    check("twice is refused", put(dan, nd), lambda g: not g[0])
    check("take them out again", one(dan, f"delete from need_players where need_id = '{rep2}'"), "1")
    check("which leaves one in that line", (True, logs()), 'report["n"]')
    psql("update player_log set at = at - interval '1 hour'")
    put(dan, rep2); check("later is a new line", (True, logs()), 'report["n"],report["Talents"]')
    one(dan, f"delete from need_players where need_id = '{rep2}'"); check("taken back at once leaves nothing", (True, logs()), 'report["n"]')
    check("only players on the list", put(dan, nd, k="nobody"), refused)
    check("can't say someone else put them in", act(dan, f"insert into need_players (need_id, team_id, player_key, added_by) values ('{rep2}', '{W}', $k${M}$k$, '{liv}')"), denied)
    check("outsider sees nobody in it", act(out, "select count(*) from need_players"), "0")
    check("outsider can't put anyone in", put(out, rep2), denied); check("nor take anyone out", one(out, "delete from need_players"), "0")
    V = act(out, "select create_team('Other')")[1]; nd2 = need(out, V, role="igl")[1]
    check("not in another workspace's report", put(dan, nd2), refused)
    act(out, f"insert into tracked_players (team_id, player_key, nick) values ('{V}', $k${M}$k$, 'n')")
    check("nor by naming that workspace", put(dan, nd2, V), denied)
    check("stop suggesting", one(dan, f"update needs set suggest = false where id = '{nd}'"), "1"); check("then nobody is suggested", act(dan, f"select count(*) from need_matches where need_id = '{nd}'"), "0")
    check("suggest again", one(dan, f"update needs set suggest = true where id = '{nd}'"), "1")
    check("change a report", one(liv, f"update needs set max_age = 20, decide_by = '2027-01-12' where id = '{nd}'"), "1")
    check("who fits follows", (True, q(f"select count(*) > 0 and count(*) < {fits} from need_matches where need_id = '{nd}'")), "t")
    check("outsider can't change it", one(out, f"update needs set max_age = 30 where id = '{nd}'"), "0")
    fit1 = q(f"select player_key from need_matches where need_id = '{nd}' order by 1 limit 1")
    check("not for us", one(liv, f"update need_matches set hidden = true where need_id = '{nd}' and player_key = $k${fit1}$k$"), "1")
    act(liv, f"update needs set max_age = 16 where id = '{nd}'"); act(liv, f"update needs set max_age = 23 where id = '{nd}'")
    check("stays hidden", act(dan, f"select hidden from need_matches where player_key = $k${fit1}$k$"), "t")
    check("a fit can't be made up", act(dan, f"insert into need_matches (need_id, player_key, nick, fresh) values ('{nd}', 'k', 'n', true)"), denied)
    check("outsider can't hide one", one(out, f"update need_matches set hidden = true where need_id = '{nd}'"), "0")

    check("say what you do", one(liv, f"update team_members set title = 'Scout' where user_id = '{liv}' and team_id = '{W}'"), "1")
    check("not what others do", one(liv, f"update team_members set title = 'x' where user_id = '{dan}'"), "0")
    check("nor your own role", act(liv, "update team_members set role = 'owner'"), denied)
    role = lambda who, p, r: act(who, f"select set_role('{W}', '{p}', '{r}')")
    check("members can't change roles", role(liv, liv, "owner"), denied)
    check("the only owner can't step down", role(dan, dan, "member"), refused)
    ask(dan, liv)
    check("read only", role(dan, liv, "reader"), "")
    check("they're taken off players and questions", act(dan, "select (select count(*) from tracked_players where owner_id is not null) + (select count(*) from asks where done_at is null)"), "0")
    check("a reader reads", act(liv, "select count(*) > 0 from tracked_players"), "t")
    for nm, sql in (("add", add(W, "zz")), ("note", note(W, "zz", "b")), ("lineup", line(W))): check(f"a reader can't {nm}", act(liv, sql), denied)
    check("a reader can't ask", ask(liv, dan), denied)
    check("a reader can't build a report", need(liv, W, role="awp"), denied)
    check("a reader can't move anyone", move(liv, "stage = 'passed'"), "0")
    check("nor remove anyone", one(liv, "delete from tracked_players"), "0")
    check("nor change a report", one(liv, "update needs set name = 'x'"), "0")
    check("nor put anyone in one", put(liv, rep2), denied); check("nor take anyone out of one", one(liv, "delete from need_players"), "0")
    check("nor can they be put on a player", move(dan, f"owner_id = '{liv}'"), refused)
    role(dan, liv, "member"); move(dan, f"owner_id = '{liv}'")
    act(dan, f"delete from needs where id = '{nd}'")
    check("a deleted report leaves the players", act(dan, f"select (select count(*) from tracked_players where player_key = $k${M}$k$) || ' ' || (select count(*) from need_players)"), "1 0")
    put(dan, rep2); psql("update player_log set at = at - interval '1 hour'")
    check("seen, per workspace", act(dan, f"select mark_team_seen('{W}'); select at >= now() - interval '1 minute' from my_seen_by_team() where team_id = '{W}'"), lambda g: g[0] and g[1].strip() == "t")
    check("others can't see when you looked at a workspace", act(liv, "select seen_at from team_members"), denied)
    check("remove a player", one(dan, f"delete from tracked_players where player_key = $k${M}$k$"), "1")
    check("and they leave their reports, without a word of it", (True, q("select count(*) from need_players") + " " + q(f"select count(*) from player_log where player_key = $k${M}$k$ and kind = 'unreport'")), "0 0")
    check("the history stays", act(dan, f"select count(*) > 0 from player_log where player_key = $k${M}$k$ and kind = 'stage'"), "t")
    act(dan, f"insert into tracked_players (team_id, player_key, nick, owner_id) values ('{W}', $k${M}$k$, 'n', '{liv}')")
    check("seen", act(dan, "select mark_seen(); select my_seen() >= max(at) from my_feed()"), lambda g: g[0] and g[1].strip() == "t")
    check("others can't see when you looked", act(liv, "select seen_at from profiles"), denied)

    short = copy.deepcopy(files); short["data.json"]["nodes"] = short["data.json"]["nodes"][:600]; publish(short)
    check("half the data missing: nothing is told", (True, tick()), "0 news, 0 Discord messages")
    check("and what we knew is kept", (True, str(int(q("select count(*) from private.player_state")) > 1500)), "True")
    wild = copy.deepcopy(files)
    for x in wild["data.json"]["nodes"][:400]: x[8] = "Renamed"
    publish(wild); check("400 changes at once: nothing is told", (True, tick()), "0 news, 0 Discord messages")
    psql("truncate test.files"); check("site down: noted, not broken", (True, tick()), lambda g: True)
    psql("update test.answer set s = 404"); publish(files); tick(); fs2 = copy.deepcopy(files); {x[14]: x for x in fs2["data.json"]["nodes"]}[mover[14]][8] = "X"; publish(fs2); tick()
    check("a removed Discord channel is dropped", (True, q("select count(*) from public.team_hooks")), "0")
    psql("select private.backup()"); psql("select private.backup()")
    check("a copy a day", (True, q("select count(*) || ' ' || jsonb_array_length(data->'player_notes') from private.backups group by data")), "1 2")
    for f in ("private.backups", "private.player_state", "private.seen"):
        check(f"nobody can read {f}", act(dan, f"select 1 from {f}"), denied)
    for f in ("private.tick()", "private.send_discord()", "private.backup()", "private.fetch_json('x')", "private.post_json('x', '{}')"):
        check(f"nobody can run {f}", act(dan, f"select {f}"), denied)
    check("Discord is off for now", act(dan, f"select set_discord('{W}', '{hook}')"), denied)
    check("someone who's on a player deletes their account", act(liv, "select delete_my_account()"), "")
    check("the player stays, with nobody on them", act(dan, f"select owner_id is null from tracked_players where player_key = $k${M}$k$"), "t")
    check("the verdict stays without a name, notes to yourself are gone", act(dan, "select count(*) from player_notes") [1] and (True, q("select string_agg(body || (author_id is null), ',') from player_notes")), "aimtrue")
    check("a visitor can't ask for news", act(None, "select * from my_feed()"), denied)

    # Leetify marks
    L = [f"00000000-0000-0000-0000-{i:012d}" for i in range(6)]
    row = lambda i, where="none", elo=3000: ["n", "se", None, where, -1, "", "", "", "", L[i], "n", elo]
    radar = lambda rows: psql("delete from test.files where u like '%radar.json'; insert into test.files values ('https://playerpool.app/map/radar.json', $j$" + json.dumps({"rows": rows}) + "$j$)")
    psql("""create table test.lt (pid text, ok boolean, has boolean, age interval);
      create or replace function private.ask_leetify(p text, out ok boolean, out has boolean, out age interval) language sql as $$ select ok, has, age from test.lt where pid = p $$""")
    psql("insert into test.lt values " + ",".join(f"('{L[i]}', true, {'true' if i in (0, 2, 3) else 'false'}, '0')" for i in range(6)))
    radar([row(0, elo=3100), row(1, elo=3300), row(2, elo=3200), row(3, "pool", 4000), row(4, elo=None)])
    check("who to ask about: talents with an Elo, not pros", (True, q("select private.leetify_list()")), "3")
    check("nothing marked before anyone is asked", act(None, "select leetify_on()"), "{}")
    check("highest first", (True, q("select private.leetify_round(2)") + q("select string_agg(right(pid, 1), '' order by ord) from private.leetify_marks where tried is not null")), "212")
    check("the rest next time, then nobody for a while", (True, q("select private.leetify_round()") + q("select private.leetify_round()")), "10")
    check("a visitor sees who has stats", act(None, "select leetify_on()"), "{" + L[2] + "," + L[0] + "}")
    check("and someone signed in", act(dan, "select array_length(leetify_on(), 1)"), "2")
    check("nobody can read the table", act(dan, "select 1 from private.leetify_marks"), denied)
    for f in ("private.leetify_round()", "private.leetify_list()", "private.ask_leetify('x')"):
        check(f"nobody can run {f}", act(None, f"select {f}"), denied)
    psql("update private.leetify_marks set at = now() - interval '7 hours 31 minutes'")
    check("too old: not shown", act(None, "select leetify_on()"), "{}")
    q("select private.leetify_round()"); check("and wiped", (True, q("select count(*) from private.leetify_marks where has is not null or at is not null")), "0")
    psql("update private.leetify_marks set tried = null; update test.lt set age = '3 hours'"); q("select private.leetify_round()")
    check("an answer from the function's memory counts from when it was asked", (True, q("select bool_and(at between now() - interval '3 hours 1 minute' and now() - interval '2 hours 59 minutes') from private.leetify_marks")), "t")
    psql("update private.leetify_marks set tried = null; update test.lt set ok = false")
    check("Leetify down: stops at the first, keeps what it knew", (True, q("select private.leetify_round()") + q("select count(tried) || '/' || count(has) from private.leetify_marks")), "01/3")
    radar([row(0)]); q("select private.leetify_list()"); check("taken off the site: gone", act(None, "select leetify_on()"), "{" + L[0] + "}")
    radar([]); q("select private.leetify_list()"); check("an empty file changes nothing", (True, q("select count(*) from private.leetify_marks")), "1")

    # the AI connection: off until you turn it on, and then it only reads
    am, bm = user('{"full_name": "Ama"}'), user('{"full_name": "Ben"}')
    AT = act(am, "select create_team('Ai team')")[1]; act(bm, "select join_team('" + act(am, f"select create_invite('{AT}')")[1] + "')")
    AP = act(am, "select id from teams where personal_of is not null")[1]
    act(am, f"insert into tracked_players (team_id, player_key, nick) values ('{AT}', 'Donk', 'donk'), ('{AP}', 'ZywOo', 'ZywOo'); insert into needs (id, team_id, name) values ('{AT}', '{AT}', 'Riflers'); insert into need_players (need_id, team_id, player_key) values ('{AT}', '{AT}', 'Donk')")
    act(am, f"insert into player_notes (team_id, player_key, body, verdict) values ('{AT}', 'Donk', 'sharp', 'sign')"); act(am, f"insert into player_notes (team_id, player_key, body) values ('{AP}', 'ZywOo', 'mine')")
    act(bm, f"insert into player_notes (team_id, player_key, body, only_me) values ('{AT}', 'Donk', 'ben alone', true)"); act(am, f"insert into lineups (team_id, name, data) values ('{AT}', 'Five', '{{\"p\": [\"Donk\"]}}')")
    everything = "select ai_scouting()::text || ai_notes()::text || ai_lineups()::text"
    check("AI: off from the start, and then empty", (True, act(am, "select ai_on()")[1] + act(am, everything)[1]), "f[][][]")
    for x in ("ai_on()", "set_ai(true)", "ai_scouting()", "ai_notes()", "ai_lineups()"):
        check(f"AI: a visitor can't call {x}", act(None, f"select {x}"), denied)
    check("AI: turned on", (True, act(am, "select set_ai(true)")[1] + act(am, "select ai_on()")[1]), "tt")
    check("AI: only for the one who did", act(bm, "select ai_on()"), "f")
    got = act(am, everything)[1]
    check("AI: what's saved comes along", (True, str(all(x in got for x in ('"Private"', '"Ai team"', '"Riflers"', '"sharp"', '"mine"', '"sign"', '"Five"', '"Ben"')))), "True")
    check("AI: not a colleague's own note", (True, str("ben alone" in got)), "False")
    check("AI: notes about one player", act(am, "select jsonb_array_length(ai_notes(array['Donk'])) || ' ' || jsonb_array_length(ai_notes(null, 'zywoo')) || ' ' || jsonb_array_length(ai_notes(array['x']))"), "1 1 0")
    act(bm, "select set_ai(true)"); got = act(bm, everything)[1]
    check("AI: a colleague sees the shared one, their own note and nothing private", (True, str(["sharp" in got, "ben alone" in got, "mine" in got])), "[True, True, False]")
    act(bm, f"delete from team_members where user_id = '{bm}' and team_id = '{AT}'"); check("AI: nothing after leaving", (True, str("sharp" in act(bm, everything)[1])), "False")
    app = lambda path, sql: act(am, f"""set request.jwt.claims = '{{"client_id": "c1"}}'; set request.path = '{path}'; select check_request(); {sql}""")
    for p in ("/rpc/ai_on", "/rpc/ai_scouting", "/rpc/ai_notes", "/rpc/ai_lineups"):
        check(f"AI: an app may ask for {p}", app(p, "select 1"), "1")
    for p in ("/tracked_players", "/player_notes", "/rpc/delete_my_account", "/rpc/create_invite", "/rpc/set_ai", "/rpc/graphql", "/rpc/ai_onx", "/x/rpc/ai_on", "/", ""):
        check(f"AI: but not {p or 'nothing'}", app(p, "select 1"), denied)
    check("AI: an app can't turn itself on", act(am, """set request.jwt.claims = '{"client_id": "c1"}'; select set_ai(true)"""), denied)
    check("AI: the site itself isn't held back", act(am, """set request.jwt.claims = '{"sub": "x"}'; set request.path = '/tracked_players'; select check_request(); select 1"""), "1")
    check("AI: nor visitors", act(None, "select check_request(); select 1"), "1")
    check("AI: nobody can read who has it on", act(am, "select 1 from private.ai_access"), denied)
    check("AI: turned off, empty again", (True, act(am, "select set_ai(false)")[1] + act(am, "select ai_on()")[1] + act(am, everything)[1]), "ff[][][]")
    act(am, "select set_ai(true)"); act(am, "select delete_my_account()"); check("AI: gone with the account", psql(f"select count(*) from private.ai_access where user_id = '{am}'"), "0")

    for i in range(11):
        last = act(bo, f"select create_team('t{i}')")
    check("no more than 10 shared workspaces each", last, refused)
    # how the site is used: anyone can add to today's totals, only an admin can read them
    hit = lambda who, what, src, phone="false": act(who, f"select count_visit('{what}', '{src}', {phone})")
    for a in [(None, "visit", "x"), (None, "visit", "X", "true"), (bo, "visit", "again"), (None, "do:star", "x"), (None, "visit", "<script>"), (None, "drop", "x")]: hit(*a)
    check("visits are totals, and only known things count", psql("select string_agg(what || ' ' || src || ' ' || phone || ' ' || n, ',' order by what, src, phone) from private.visit_counts"), "do:star x false 1,visit again false 1,visit other false 1,visit x false 1,visit x true 1")
    hit(None, "visit", "x"); check("the same again adds one", psql("select n from private.visit_counts where what = 'visit' and src = 'x' and not phone"), "2")
    psql("".join(f"select public.count_visit('visit', 's{i}', false);" for i in range(80)))
    check("at most 60 sources a day, the rest together", psql("select (select count(distinct src) from private.visit_counts) || ' ' || (select sum(n) > 20 from private.visit_counts where src = 'other')"), "60 true")
    check("the totals hold no time, id or address", psql("select string_agg(attname, ',' order by attnum) from pg_attribute where attrelid = 'private.visit_counts'::regclass and attnum > 0"), "day,what,src,phone,n")
    for who, nm in [(None, "a visitor"), (bo, "someone signed in")]:
        check(f"{nm} can't read the totals", act(who, "select visit_numbers(7)"), denied)
        check(f"{nm} can't read the table", act(who, "select * from private.visit_counts"), denied)
        check(f"{nm} can't make themselves admin", act(who, f"insert into private.admins values ('{bo}')"), denied)
    tim = user(); psql(f"insert into private.admins values ('{tim}')")
    got = json.loads(act(tim, "select visit_numbers(7)")[1])
    check("the admin can: 7 days, today's visits, those on phones and pages opened again", (len(got["days"]), got["days"][-1][1:4], got["what"]["x"]), lambda g: g[0] == 7 and g[1][1:] == [1, 1] and g[1][0] == 84 and g[2] == {"visit": 3, "do:star": 1})
    # news by email: off until someone says yes, every change kept, only the owner of the account
    nw = psql("insert into auth.users (email, email_confirmed_at) values ('news@x.se', now()) returning id")[1]
    check("news: off from the start", act(nw, "select my_news()"), "f")
    check("news: yes, twice is once, then no, then yes", [act(nw, f"select set_news({x})")[1] for x in ("true", "true", "false", "true")] and psql(f"select string_agg(yes::text, ',' order by at) from public.news_consent where user_id = '{nw}'"), "true,false,true")
    check("news: on the list", psql("select string_agg(email, ',') from private.news_list()"), "news@x.se")
    act(nw, "select set_news(false)"); check("news: off it at once", psql("select count(*) from private.news_list()"), "0")
    words = re.search(r'NEWS_ASK = \["([^"]+)", "([^"]+)"\]', (HERE.parents[1] / "index.html").read_text())
    check("news: the words kept are the words shown", psql("select distinct wording from public.news_consent"), " ".join(words.groups()))
    for w in (None, nw, bo): check("news: the table is closed", act(w, "select * from public.news_consent"), denied)
    check("news: nor the list", act(bo, "select * from private.news_list()"), denied)
    check("news: a visitor can't say yes", act(None, "select set_news(true)"), denied)
    check("news: nor a connected app", act(nw, """set request.jwt.claims = '{"client_id": "c1"}'; select set_news(true)"""), denied)
    act(nw, "select delete_my_account()"); check("news: gone with the account", psql("select count(*) from public.news_consent"), "0")
    # signing in by email
    pw = psql("insert into auth.users (email, encrypted_password) values ('e@x.se', 'theirs') returning id")[1]; psql(f"update auth.users set encrypted_password = 'again' where id = '{pw}'")
    check("no password is ever kept", psql(f"select encrypted_password is null from auth.users where id = '{pw}'"), "t")
    check("a name nobody can tell the address from", psql(f"select display_name = 'Scout ' || left(id::text, 4) from public.profiles where id = '{pw}'"), "t")
    psql("insert into auth.users (email, created_at, email_confirmed_at, last_sign_in_at) values ('old1@x.se', now() - interval '2 days', null, null), ('old2@x.se', now() - interval '2 days', now(), null), ('old3@x.se', now() - interval '2 days', null, now())")
    psql("select private.drop_unused()"); check("accounts whose code was never used go after a day, no others", psql(f"select string_agg(email, ',' order by email) from auth.users where email like 'old%' or id = '{pw}'"), "e@x.se,old2@x.se,old3@x.se")
    for f in ("private.drop_unused()", "private.backup()"): check(f"nobody can run {f}", act(bo, f"select {f}"), denied)
    check("every table has row security", psql("select count(*) from pg_class c where relnamespace = 'public'::regnamespace and relkind = 'r' and not relrowsecurity"), "0")
finally:
    psql(f"drop database {DB} with (force)", "postgres")
print(f"\n{ran - failed} of {ran} passed")
sys.exit(failed > 0)
