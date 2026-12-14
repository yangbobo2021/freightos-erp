-- SPDX-FileCopyrightText: 2026 yangbobo2021
-- Executed only by the PostgreSQL image's initial empty-volume setup.
\set ON_ERROR_STOP on
\set owner_pass `cat /run/secrets/owner_password`
\set app_pass `cat /run/secrets/app_password`
SET password_encryption = 'scram-sha-256';
CREATE ROLE portfold_owner LOGIN PASSWORD :'owner_pass' CREATEDB NOSUPERUSER NOCREATEROLE;
CREATE ROLE portfold_app LOGIN PASSWORD :'app_pass' NOCREATEDB NOSUPERUSER NOCREATEROLE;
CREATE DATABASE portfold WITH OWNER portfold_owner TEMPLATE template0 ENCODING 'UTF8';
REVOKE CONNECT ON DATABASE portfold FROM PUBLIC;
\connect portfold
ALTER SCHEMA public OWNER TO portfold_owner;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
