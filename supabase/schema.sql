-- Run once in Supabase SQL editor. No service-role key is needed by this app.
-- Disable public signups in Supabase Auth and manually create the owner account.
create extension if not exists pgcrypto;
create table if not exists public.aa_projects (
  id uuid primary key default gen_random_uuid(), owner uuid not null default auth.uid() references auth.users(id),
  name text not null check (length(name) between 1 and 120), created_at timestamptz not null default now(), unique(owner,id)
);
create table if not exists public.aa_characters (
  id uuid primary key default gen_random_uuid(), owner uuid not null default auth.uid() references auth.users(id),
  project_id uuid not null, name text not null check(length(name) between 1 and 100), code text not null default '', aliases text[] not null default '{}',
  created_at timestamptz not null default now(), unique(owner,id), unique(owner,project_id,name),
  foreign key(owner,project_id) references public.aa_projects(owner,id)
);
create table if not exists public.aa_connections (
  owner uuid primary key default auth.uid() references auth.users(id),
  host text not null check(host in ('api.pcloud.com','eapi.pcloud.com')), pc_uid text not null,
  token_cipher text not null, root_id text not null, inbox_id text not null, created_at timestamptz not null default now()
);
create table if not exists public.aa_assets (
  id uuid primary key default gen_random_uuid(), owner uuid not null default auth.uid() references auth.users(id),
  character_id uuid, original_name text not null, cloud_name text not null, cloud_path text not null,
  pc_file_id text not null, pc_hash text, bytes bigint not null check(bytes>=0), sha256 text, sha1 text,
  mime text not null default 'application/octet-stream', kind text not null default '未分类',
  note text not null default '', source text not null default '手动上传', device text not null default '',
  original_time timestamptz, time_basis text not null default '未知', cloud_modified text,
  created_at timestamptz not null default now(), unique(owner,id), unique(owner,pc_file_id),
  foreign key(owner,character_id) references public.aa_characters(owner,id),
  check(sha256 is null or sha256 ~ '^[0-9a-f]{64}$')
);
create index if not exists aa_assets_sha_idx on public.aa_assets(owner,sha256);
create index if not exists aa_assets_char_idx on public.aa_assets(owner,character_id,created_at desc);
create table if not exists public.aa_events (
  id uuid primary key default gen_random_uuid(), owner uuid not null default auth.uid() references auth.users(id),
  asset_id uuid not null, character_id uuid, event_type text not null, source text not null default '', device text not null default '',
  original_name text not null default '', original_time timestamptz, time_basis text not null default '未知',
  details jsonb not null default '{}', created_at timestamptz not null default now(),
  foreign key(owner,asset_id) references public.aa_assets(owner,id), foreign key(owner,character_id) references public.aa_characters(owner,id)
);
create index if not exists aa_events_asset_idx on public.aa_events(owner,asset_id,created_at desc);
create table if not exists public.aa_records (
  id uuid primary key default gen_random_uuid(), owner uuid not null default auth.uid() references auth.users(id),
  asset_id uuid not null, line_no integer not null, source_time timestamptz, role text not null, body text not null,
  created_at timestamptz not null default now(), unique(owner,asset_id,line_no,role),
  foreign key(owner,asset_id) references public.aa_assets(owner,id)
);
-- All tables are private, including encrypted OAuth tokens. No DELETE grants or policies.
do $$ declare t text; begin
  foreach t in array array['aa_projects','aa_characters','aa_connections','aa_assets','aa_events','aa_records'] loop
    execute format('alter table public.%I enable row level security',t);
    execute format('revoke all on public.%I from anon, authenticated',t);
    execute format('grant select, insert, update on public.%I to authenticated',t);
    execute format('drop policy if exists owner_select on public.%I',t);
    execute format('drop policy if exists owner_insert on public.%I',t);
    execute format('drop policy if exists owner_update on public.%I',t);
    execute format('create policy owner_select on public.%I for select to authenticated using (auth.uid() = owner)',t);
    execute format('create policy owner_insert on public.%I for insert to authenticated with check (auth.uid() = owner)',t);
    execute format('create policy owner_update on public.%I for update to authenticated using (auth.uid() = owner) with check (auth.uid() = owner)',t);
  end loop;
end $$;
-- Raw logs/events are append-only through the authenticated API.
revoke update on public.aa_events, public.aa_records from authenticated;

-- V0.1.1 additive migration (also shipped separately for existing installations).
-- Additive migration. Apply after schema.sql for existing V0.1 databases.
begin;
alter table public.aa_records add column if not exists session_key text;
alter table public.aa_records add column if not exists record_key text;
alter table public.aa_records add column if not exists attachments jsonb not null default '[]';
create index if not exists aa_records_session_idx on public.aa_records(owner,session_key,record_key);

create table if not exists public.aa_oauth_states (
  owner uuid not null default auth.uid() references auth.users(id),
  nonce_hash text not null check(nonce_hash ~ '^[0-9a-f]{64}$'),
  expires_at timestamptz not null default (now()+interval '10 minutes'),
  consumed_at timestamptz,
  primary key(owner,nonce_hash)
);
alter table public.aa_oauth_states enable row level security;
revoke all on public.aa_oauth_states from anon,authenticated;
grant select,insert,update on public.aa_oauth_states to authenticated;
drop policy if exists owner_states on public.aa_oauth_states;
create policy owner_states on public.aa_oauth_states for all to authenticated
  using(auth.uid()=owner) with check(auth.uid()=owner);

create or replace function public.aa_claim_oauth_state(nonce text)
returns boolean language plpgsql security invoker set search_path='' as $$
declare claimed boolean;
begin
  update public.aa_oauth_states set consumed_at=now()
    where owner=auth.uid() and nonce_hash=nonce and consumed_at is null and expires_at>now()
    returning true into claimed;
  return coalesce(claimed,false);
end;
$$;
revoke all on function public.aa_claim_oauth_state(text) from public,anon;
grant execute on function public.aa_claim_oauth_state(text) to authenticated;
commit;
