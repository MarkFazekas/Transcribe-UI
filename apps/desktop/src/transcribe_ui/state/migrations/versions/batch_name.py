"""A batch's own name.

The new nullable column `batches.name` holds the name the user gave a batch (`rename_batch`, or
`create_batch` with a name); every stored batch gets null, which shows its default name,
`YYYYMMDD_<folder>`: its creation date and the name of its scan folder (architecture §3.3, §3.8).

Revision ID: a3f9c2e17b64
Revises: 5e75515c0435
"""

import sqlalchemy as sa
from alembic import op

# Revision identifiers, used by Alembic.
revision = "a3f9c2e17b64"
down_revision = "5e75515c0435"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add `batches.name`, null for every stored batch (its default name)."""
    column = sa.Column("name", sa.String(length=80), nullable=True)
    with op.batch_alter_table("batches") as batch:
        batch.add_column(column)


def downgrade() -> None:
    """Drop `batches.name` (never run by the app: a newer database is refused instead)."""
    with op.batch_alter_table("batches") as batch:
        batch.drop_column("name")
