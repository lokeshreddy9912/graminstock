# Database schema — policy

**Django's models and migrations are the single, authoritative source of
truth for this project's database schema.** Nothing else defines it.

## What's in this folder

| File | What it is | Authoritative? |
|---|---|---|
| [`erd.md`](./erd.md) | A hand-maintained Entity-Relationship Diagram (Mermaid), split by domain, for quickly understanding how the tables relate. | **No** — a visual aid only. |
| [`schema.sql`](./schema.sql) | A `pg_dump --schema-only` snapshot of the actual Postgres schema Django's migrations produce. | **No** — a point-in-time mechanical export, kept only for reference. |

Neither file is read, imported, or executed by the app, by deployment, or
by any test. Deleting both would not affect the app's behavior at all —
they exist purely so a human (or an AI assistant) can understand the
schema without spinning up the app or reading every `models.py`.

## Why this policy, not "keep raw SQL and Django models in sync"

The alternative — hand-maintaining SQL migration scripts *and* Django
models, with a process to keep them identical — was considered and
rejected for this project. It doubles the surface area for every schema
change (every new field, constraint, or index has to be written and
reviewed twice, in two different languages, by whoever is making the
change), and the two are only ever *proven* consistent by that process
actually being followed every single time, with no automated check
enforcing it. On a small team (or a solo project), that's a standing
invitation for the two definitions to quietly drift apart the first time
someone's in a hurry — and a drifted pair is worse than only having one,
because now there's a real question of *which one is actually running in
the database*, answerable only by inspecting the database itself.

Django's migration framework already **is** a full, version-controlled,
diffable schema-history mechanism — reviewed in code review exactly like
any other code, applied atomically, and (via `makemigrations --check`)
mechanically verifiable that the models and the migration history agree
with each other. Adding a second, independently-maintained schema
definition on top of that doesn't add safety; it adds a second thing that
can be wrong.

## Where to actually look

- **To see or change the schema**: `apps/*/models.py` (the model
  definitions) and `apps/*/migrations/` (the applied history — this is
  what actually runs against the database, in order; the models describe
  the *current* shape, the migrations describe how it *got there* and are
  what `manage.py migrate` executes).
- **To check the models and migrations agree** (i.e. nothing was changed
  in `models.py` without a corresponding migration):
  ```bash
  python manage.py makemigrations --check --dry-run
  ```
- **To see the current schema without reading code**: `erd.md` for the
  relationships, `schema.sql` for exact column types/constraints/indexes
  — both below. Cross-check against a live `manage.py dbshell` /
  `\d <table>` (or `makemigrations --check`, above) if either looks stale.

## Keeping the reference documents from *actively misleading*

These files are allowed to go stale between updates — that's the deal
struck above, in exchange for not doubling every schema change. But a
stale reference file is only useful if a reader can tell it's stale, so:

- Regenerate `schema.sql` after any migration that changes the schema:
  ```bash
  pg_dump --host=<DB_HOST> --port=<DB_PORT> --username=<DB_USER> \
    --dbname=<DB_NAME> --schema-only --no-owner --no-privileges \
    --no-tablespaces --file=database_schema/schema.sql
  ```
  (connection details come from `.env` — see `config/settings/base.py`'s
  `DATABASES`). Never hand-edit the output; if it looks wrong, the fix is
  in a migration, then a regeneration.
- Update `erd.md` by hand when a change adds/removes a table, a foreign
  key, or a uniqueness constraint — small field-only changes (e.g. adding
  an optional column) aren't worth a diagram update every time.
- Both files carry a "reference only, not authoritative" banner at the
  top, and `schema.sql`'s header records what migration state it was
  generated from — if that no longer matches
  `python manage.py showmigrations`, the file is stale.
