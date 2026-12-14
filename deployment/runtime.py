# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Entrypoints for a single Portfold server, with separate owner and web accounts."""

import argparse
import os
from http.client import HTTPConnection


def probe():
    http = HTTPConnection("127.0.0.1", 8000, timeout=4)
    try:
        http.request(
            "GET",
            "/api/health/",
            headers={"Host": os.environ["PORTFOLD_HOSTS"], "X-Forwarded-Proto": "https"},
        )
        response = http.getresponse()
        if response.status != 200:
            raise SystemExit(f"Service unavailable ({response.status})")
        response.read()
    finally:
        http.close()


def configure():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "portfold.settings")
    import django

    django.setup()
    from django.conf import settings

    if not settings.PRODUCTION or settings.DEBUG or settings.ALLOW_SETUP:
        raise SystemExit("Expected the server profile.")


def authority():
    from django.db import connection

    with connection.cursor() as cur:
        cur.execute("""
            SELECT current_user,current_database(),rolsuper,rolcreatedb,rolcreaterole,
                has_database_privilege(current_database(), 'CREATE'),
                has_schema_privilege('public','CREATE')
            FROM pg_roles WHERE rolname=current_user
        """)
        return cur.fetchone()


def grant():
    from django.db import connection, transaction
    from psycopg import sql

    owner, name, superuser, _, roles, *_ = authority()
    if owner != "portfold_owner" or superuser or roles:
        raise SystemExit("Use the maintenance role on its own database.")
    with transaction.atomic(), connection.cursor() as cur:
        cur.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database()"
        )
        if cur.fetchone()[0] != owner:
            raise SystemExit("Only grant access on the deployment's own database.")
        identifier = sql.Identifier(name)
        cur.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(identifier))
        cur.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO portfold_app").format(identifier))
        cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        cur.execute("GRANT USAGE ON SCHEMA public TO portfold_app")
        cur.execute(
            "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO portfold_app"
        )
        cur.execute("GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO portfold_app")
        cur.execute("REVOKE INSERT,UPDATE,DELETE ON django_migrations FROM portfold_app")
    print("Runtime access applied on", name)


def serve(check_only=False):
    from django.conf import settings
    from django.core.management import call_command
    from django.db import connections

    role, db, *privileges = authority()
    if role != "portfold_app" or any(privileges):
        raise SystemExit("Use a restricted application role.")
    call_command("migrate", check_unapplied=True, interactive=False, verbosity=0)
    call_command("departure", "ready")
    if not (
        settings.STATIC_ROOT.is_dir() and (settings.BASE_DIR / "web/dist/index.html").is_file()
    ):
        raise SystemExit("Rebuild the server image including the browser assets.")
    connections.close_all()
    if check_only:
        print("Ready", db)
        return
    os.execvp(
        "gunicorn",
        [
            "gunicorn",
            "portfold.wsgi:application",
            "--bind",
            "0.0.0.0:8000",
            "--workers",
            "2",
            "--threads",
            "4",
            "--timeout",
            "120",
            "--graceful-timeout",
            "120",
            "--worker-tmp-dir",
            "/tmp",
            "--error-logfile",
            "-",
        ],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("serve", "check", "probe", "grant"))
    action = parser.parse_args().action
    if action == "probe":
        return probe()
    configure()
    if action == "grant":
        return grant()
    serve(check_only=action == "check")


if __name__ == "__main__":
    main()
