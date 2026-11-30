"""Run payload keys of a multi-queue run (plans/secure-gpus.md A3b).

The run payload keeps whether its launch queued on several GPUs (`multi_queue`), its queued pods
(`queued_pods`), the pod its claim names (`claimed_pod_id`), the pods whose GPU failed before
any claim (`failed_pods`) and the GPU reports kept (`gpu_reports`). Rows stored before have none
of them: each key is added with the value the app reads for it (false, null or an empty list;
keys already there are kept), so every stored payload has the shape the app writes and an older
app refuses the database (`database_too_new`) instead of failing on an unknown key
(architecture §3.8).

Revision ID: a52c55c870cf
Revises: afec76dacd76
"""

from alembic import op

# Revision identifiers, used by Alembic.
revision = "a52c55c870cf"
down_revision = "afec76dacd76"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add the new run payload keys with the values the app reads for them (keys already there are kept)."""
    op.execute(
        "UPDATE runs SET payload = json_insert(payload, "
        "'$.multi_queue', json('false'), '$.queued_pods', json('[]'), '$.claimed_pod_id', NULL, "
        "'$.failed_pods', json('[]'), '$.gpu_reports', json('[]'))",
    )


def downgrade() -> None:
    """Remove the keys again (never run by the app: a newer database is refused instead)."""
    op.execute(
        "UPDATE runs SET payload = json_remove(payload, "
        "'$.multi_queue', '$.queued_pods', '$.claimed_pod_id', '$.failed_pods', '$.gpu_reports')",
    )
