// Real embedded PostgreSQL, with synthetic Supabase Auth roles and users.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
const { PGlite } = process.env.PGLITE_MODULE_PATH
  ? await import(pathToFileURL(process.env.PGLITE_MODULE_PATH))
  : await import('@electric-sql/pglite');
const db = new PGlite();
let checks=0;
const first='00000000-0000-4000-8000-000000000001';
const second='00000000-0000-4000-8000-000000000002';
const project='00000000-0000-4000-8000-000000000003';
try {
  await db.exec(`create role anon; create role authenticated;
    create schema auth; create table auth.users(id uuid primary key);
    create function auth.uid() returns uuid language sql stable as
      $$ select nullif(current_setting('request.jwt.claim.sub',true),'')::uuid $$;
    grant usage on schema auth to authenticated;
    grant execute on function auth.uid() to authenticated;
    insert into auth.users values ('${first}'),('${second}');`);
  // gen_random_uuid is built into this PostgreSQL. pgcrypto extension installation is
  // platform provisioning; the shipped statement remains intact for real Supabase.
  const sql=(await readFile(new URL('../supabase/schema.sql',import.meta.url),'utf8'))
    .replace('create extension if not exists pgcrypto;','');
  await db.exec(sql); await db.exec(sql);checks++;
  await db.exec(`set role authenticated; set request.jwt.claim.sub='${first}';`);
  await db.exec(`insert into public.aa_projects(id,name) values('${project}','Synthetic project');`);
  assert.equal((await db.query('select * from public.aa_projects')).rows.length,1);checks++;
  await db.exec(`set request.jwt.claim.sub='${second}';`);
  assert.equal((await db.query('select * from public.aa_projects')).rows.length,0);checks++;
  await assert.rejects(db.exec(`insert into public.aa_projects(owner,name) values('${first}','forbidden');`));checks++;
  await assert.rejects(db.exec(`insert into public.aa_characters(project_id,name) values('${project}','cross-owner');`));checks++;
  await assert.rejects(db.exec(`delete from public.aa_projects;`));checks++;
  await assert.rejects(db.exec(`update public.aa_records set body='forbidden';`));checks++;
  await assert.rejects(db.exec(`update public.aa_events set event_type='forbidden';`));checks++;
  await db.exec(`insert into public.aa_oauth_states(nonce_hash) values('${'a'.repeat(64)}');`);
  const claim=()=>db.query('select public.aa_claim_oauth_state($1) as claimed',['a'.repeat(64)]);
  assert.equal((await claim()).rows[0].claimed,true);
  assert.equal((await claim()).rows[0].claimed,false);checks++;
  await db.exec(`insert into public.aa_oauth_states(nonce_hash,expires_at) values('${'b'.repeat(64)}',now()-interval '1 minute');`);
  assert.equal((await db.query('select public.aa_claim_oauth_state($1) as claimed',['b'.repeat(64)])).rows[0].claimed,false);checks++;
  await db.exec(`set request.jwt.claim.sub='${first}';`);
  assert.equal((await db.query('select * from public.aa_oauth_states')).rows.length,0);checks++;
  await db.exec('reset role; set role anon;');
  for(const table of ['aa_projects','aa_characters','aa_assets','aa_events','aa_records','aa_connections','aa_oauth_states']){
    await assert.rejects(db.query('select * from public.'+table));checks++;
  }
  console.log(`${checks} embedded PostgreSQL checks passed (synthetic Auth; no hosted Supabase connection).`);
} finally { await db.close(); }
