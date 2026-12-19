-- In place of the jobs migration: files and Discord are tables here.
create schema test;
create table test.files (u text primary key, j jsonb);
create table test.posts (id serial, u text, b jsonb);
create table test.answer (s integer); insert into test.answer values (204);
create function private.fetch_json(x text) returns jsonb language sql as $$ select j from test.files where u = x $$;
create function private.post_json(x text, y jsonb) returns integer language sql as $$ insert into test.posts (u, b) values (x, y); select s from test.answer $$;
revoke execute on function private.fetch_json(text), private.post_json(text, jsonb) from public, anon, authenticated;
