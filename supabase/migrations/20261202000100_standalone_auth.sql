-- Move to Firebase Auth + a self-hosted Postgres: user ids are derived from Firebase uids (uuid5), so the
-- foreign keys to auth.users (a Supabase-managed table) no longer apply. All other constraints stay.
do $$
declare r record;
begin
  if to_regclass('auth.users') is not null then
    for r in select conrelid::regclass as tbl, conname from pg_constraint
             where contype = 'f' and confrelid = 'auth.users'::regclass loop
      execute format('alter table %s drop constraint %I', r.tbl, r.conname);
    end loop;
  end if;
end $$;
