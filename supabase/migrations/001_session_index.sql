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
