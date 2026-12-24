"""Log detective: investigations and the pages of their logs, visible only to their organization."""

from alembic import op

revision = "log_detective_01"
down_revision = "0001"

TABLES = ("log_detective_investigations", "log_detective_pages")


def upgrade() -> None:
    op.execute("""
    CREATE TABLE log_detective_investigations (
        id uuid PRIMARY KEY DEFAULT uuidv7(),
        org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
        name text NOT NULL,
        status text NOT NULL DEFAULT 'analysing' CHECK (status IN ('analysing', 'ready', 'failed')),
        error text,
        lines int NOT NULL,
        characters bigint NOT NULL,
        redacted int NOT NULL,
        cut int NOT NULL,
        analysis jsonb,
        findings int NOT NULL DEFAULT 0,
        ai_status text NOT NULL DEFAULT 'none' CHECK (ai_status IN ('none', 'working', 'ready', 'failed')),
        ai_run int NOT NULL DEFAULT 0,
        hypotheses jsonb,
        ai_error text,
        notes text NOT NULL DEFAULT '',
        notes_by text,
        revision int NOT NULL DEFAULT 0,
        created_by text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX ON log_detective_investigations (org_id, id DESC);
    CREATE TABLE log_detective_pages (
        org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
        investigation_id uuid NOT NULL REFERENCES log_detective_investigations ON DELETE CASCADE,
        number int NOT NULL,
        lines text[] NOT NULL,
        PRIMARY KEY (investigation_id, number)
    );
    CREATE INDEX ON log_detective_pages (org_id);
    """)
    for table in TABLES:
        op.execute(f"""
        ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
        CREATE POLICY own_organization ON {table} TO app
            USING (org_id = nullif(current_setting('app.org_id', true), '')::uuid)
            WITH CHECK (org_id = nullif(current_setting('app.org_id', true), '')::uuid);
        """)


def downgrade() -> None:
    op.execute(f"DROP TABLE {', '.join(reversed(TABLES))}")
