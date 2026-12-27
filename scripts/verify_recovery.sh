#!/usr/bin/env bash
# Proves that a backup can be restored: backs up the running Compose installation, restores into a second, temporary one
# and compares them. The running installation is only read.
#   scripts/verify_recovery.sh             content, schema, files and tenant isolation
#   scripts/verify_recovery.sh --sample    first adds two sample organizations through the API, and compares reports and
#                                          downloads as a user. For test installations only.
# Nobody should be working meanwhile, or the two sides differ.
set -euo pipefail
cd "$(dirname "$0")/.."
work="$(mktemp -d)"; second=wanger-recovery-check
port="$(docker compose port web 8080 | sed 's/.*://')"
if [ -n "$(docker volume ls -q --filter "name=^${second}_")" ]; then echo "$second already exists. Remove it first: docker compose -p $second down -v" >&2; exit 1; fi
there() { COMPOSE_PROJECT_NAME=$second WEB_PORT=${RECOVERY_PORT:-8089} "$@"; }
trap 'there docker compose down -v --timeout 2 >/dev/null 2>&1; rm -rf "$work"' EXIT

if [ "${1:-}" = --sample ]; then
  for n in 1 2; do uv run --project apps/api python scripts/seed_demo.py --url "http://localhost:$port" --email "recovery-$n-$(date +%s)@example.com"; done > "$work/sample"
fi

describe() { # DIRECTORY: everything a restore has to bring back, as text files
  mkdir "$1"
  local db="docker compose exec -T postgres"
  # Tables, columns, defaults, checks, foreign keys, indexes, triggers, functions, policies, forced RLS, owners, grants
  $db pg_dump -U postgres --schema-only wanger | grep -v '^\\' |
    # PostgreSQL writes "status in (…)" differently once it has been restored; compare what it says, not the casts.
    sed -E '/ ANY \(/ s/::(character varying|text)(\[\])?|[()]//g' > "$1/schema"
  $db psql -U postgres -tA -c "select rolname, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole from pg_roles where rolname = 'wanger'" > "$1/role"
  # Every row of every table, as a count and a checksum that does not depend on the order
  $db psql -U postgres -d wanger -tA -c "select format('select %L, count(*), md5(coalesce(string_agg(md5(t::text), '''' order by md5(t::text)), '''')) from %I t;', tablename, tablename) from pg_tables where schemaname = 'public' order by 1" > "$work/queries"
  $db psql -U postgres -d wanger -tA < "$work/queries" > "$1/rows"
  docker compose run --rm --no-deps -T --entrypoint sh api -c 'cd /data/files && find . -type f -exec sha256sum {} +' | sort > "$1/files"
}
started=$SECONDS
backup="$(scripts/backup.sh "$work/backups")"
echo "Backup: $((SECONDS - started)) s, $(du -sh "$backup" | cut -f1)"
describe "$work/before"
started=$SECONDS
there docker compose up -d --wait postgres >/dev/null 2>&1
there scripts/restore.sh "$backup"
there describe "$work/after"
there docker compose up -d --wait api web >/dev/null 2>&1 # only now, because the application writes its own records
echo "Restore, comparison and start: $((SECONDS - started)) s"
diff -r "$work/before" "$work/after"
echo "Identical: $(wc -l < "$work/before/rows") tables, $(awk -F'|' '{n+=$2} END {print n}' "$work/before/rows") rows, $(grep -c 'CREATE POLICY' "$work/before/schema") policies, $(grep -c 'FOREIGN KEY' "$work/before/schema") foreign keys, $(grep -cE 'CREATE (UNIQUE )?INDEX' "$work/before/schema") indexes, $(grep -c 'CREATE TRIGGER' "$work/before/schema") triggers, $(wc -l < "$work/before/files") files"

# Isolation, asked of the restored database as the application's own role
there docker compose exec -T postgres psql -U postgres -d wanger -v ON_ERROR_STOP=1 -tA <<'SQL'
do $$
declare t text; org uuid; n bigint; seen bigint := 0; tables int := 0; orgs uuid[] := array(select id from organizations order by created_at desc limit 20);
begin
  set local role wanger;
  for t in select c.table_name from information_schema.columns c join pg_class k on k.relname = c.table_name and k.relforcerowsecurity
           where c.table_schema = 'public' and c.column_name = 'organization_id' and c.is_nullable = 'NO' loop
    tables := tables + 1;
    perform set_config('app.org_id', '', true);
    execute format('select count(*) from %I', t) into n;
    if n > 0 then raise exception '% shows % rows without an organization', t, n; end if;
    foreach org in array orgs loop
      perform set_config('app.org_id', org::text, true);
      execute format('select count(*) from %I where organization_id <> $1', t) into n using org;
      if n > 0 then raise exception '% shows rows of another organization', t; end if;
      execute format('select count(*) from %I', t) into n;
      seen := seen + n;
    end loop;
  end loop;
  if cardinality(orgs) > 0 and seen = 0 then raise exception 'no rows were visible at all'; end if;
  raise notice 'Isolation: % tables asked for % organizations, % own rows seen, none of others', tables, cardinality(orgs), seen;
end $$;
SQL

if [ -s "$work/sample" ]; then
  python3 - "$work/sample" "http://localhost:$port" "http://localhost:${RECOVERY_PORT:-8089}" <<'PY'
import http.cookiejar, json, re, sys, urllib.error, urllib.request
sample = open(sys.argv[1]).read()
people = re.findall(r"Sign in as (\S+)", sample)
places = re.findall(r"/o/(\S+)/p/(\S+)", sample)
def session(base, email):
    http_ = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def call(path, body=None):
        r = urllib.request.Request(base + "/api/v1" + path, json.dumps(body).encode() if body else None,
                                   {"X-Wanger-Client": "web", "Content-Type": "application/json"})
        return http_.open(r, timeout=60).read()
    call("/auth/login", {"email": email, "password": "demo-password-only"})
    return call
for n, (org, project) in enumerate(places):
    old, new = (session(base, people[n]) for base in sys.argv[2:])
    home = f"/orgs/{org}/projects/{project}"
    pages = [home + p for p in ("/cost-report", "/cash-flow", "/invoices", "/payments", "/purchase_orders", "/contracts", "/activities",
                                "/documents", "/history")]
    for p in pages:
        a, b = json.loads(old(p)), json.loads(new(p))
        assert a == b, f"{p} differs after the restore"
    doc = json.loads(new(home + "/documents"))["items"][0]
    revision = json.loads(new(f"{home}/document_revisions?document_id={doc['id']}"))["items"][0]
    file = new(f"{home}/document_revisions/{revision['id']}/file")
    assert file.startswith(b"%PDF") and file == old(f"{home}/document_revisions/{revision['id']}/file")
    other = "/orgs/%s/projects/%s" % places[1 - n]
    try:
        new(other + "/invoices")
        raise SystemExit("the other organization can be read")
    except urllib.error.HTTPError as e:
        assert e.code == 404
    print(f"Organization {n + 1}: {len(pages)} reports and lists identical, a document opens, the other organization stays closed")
PY
fi
echo "The backup can be restored."
