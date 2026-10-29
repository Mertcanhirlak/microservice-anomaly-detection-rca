BEGIN;
CREATE SCHEMA IF NOT EXISTS legacy_archive;
ALTER TABLE public.hesaplar DROP CONSTRAINT IF EXISTS fk_musteri;
DROP TRIGGER IF EXISTS trg_SupheliIslem ON public.islem_hareketleri;
DO $$ BEGIN
  IF to_regclass('public.musteriler') IS NOT NULL THEN ALTER TABLE public.musteriler SET SCHEMA legacy_archive; END IF;
  IF to_regclass('public.risk_masasi') IS NOT NULL THEN ALTER TABLE public.risk_masasi SET SCHEMA legacy_archive; END IF;
END $$;
\ir 06-risk-outbox.sql
DO $$ BEGIN IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='account_app') THEN
  CREATE ROLE account_app LOGIN PASSWORD 'account-app-local-only'; END IF; END $$;
GRANT CONNECT ON DATABASE bank_accounts TO account_app;
GRANT USAGE ON SCHEMA public TO account_app;
GRANT SELECT, INSERT, UPDATE ON hesaplar, islem_hareketleri, transfer_requests, risk_outbox TO account_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO account_app;
REVOKE ALL ON SCHEMA legacy_archive FROM PUBLIC;
CREATE TABLE IF NOT EXISTS service_split_migrations(version integer PRIMARY KEY,completed_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP);
INSERT INTO service_split_migrations(version) VALUES(2) ON CONFLICT DO NOTHING;
COMMIT;
