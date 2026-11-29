"""Careful mode by the user's choice (M8.9).

The job payload keeps what the worker's checks found in the transcript (`result_checks`, from a
1.2 result), so the backend can advise a careful retry; every stored job gets the key as null
(nothing reported: never advised). A batch's stored selection keeps whether every file, or which
single files, are transcribed carefully (`careful`, `careful_paths`); every stored selection gets
`false` and an empty list, the mode its jobs were created with (architecture §3.3, §3.8).

Revision ID: 5e75515c0435
Revises: 8e5b2d7c1f40
"""

from alembic import op

# Revision identifiers, used by Alembic.
revision = "5e75515c0435"
down_revision = "8e5b2d7c1f40"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add the new keys to every stored job and stored selection (keys already there are kept)."""
    op.execute("UPDATE jobs SET payload = json_insert(payload, '$.result_checks', NULL)")
    op.execute(
        "UPDATE batches SET payload = json_insert(payload, '$.composition.careful', json('false'), "
        "'$.composition.careful_paths', json('[]')) "
        "WHERE json_type(payload, '$.composition') = 'object'",
    )


def downgrade() -> None:
    """Remove the keys again (never run by the app: a newer database is refused instead)."""
    op.execute("UPDATE jobs SET payload = json_remove(payload, '$.result_checks')")
    op.execute(
        "UPDATE batches SET payload = json_remove(payload, '$.composition.careful', '$.composition.careful_paths') "
        "WHERE json_type(payload, '$.composition') = 'object'",
    )
