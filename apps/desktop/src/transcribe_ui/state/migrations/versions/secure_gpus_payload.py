"""Run payload keys of the Secure GPUs pricing log and launch (plans/secure-gpus.md A2, A3).

The run payload keeps the machine's facts and the pricing log's state (`gpu_type_id`,
`cuda_version`, `data_center_id`, `pod_price_per_hour_usd`, `pod_fact_reads`,
`refreshed_before_running_at`, `pricing_logged`, `launch_attempts`; A2) and the checked GPUs
(`gpu_candidates`; A3). Rows stored before have none of them: each key is added with the value
the app reads for it (null, 0, false or an empty list; keys already there are kept), so every
stored payload has the shape the app writes and an older app refuses the database
(`database_too_new`) instead of failing on an unknown key (architecture §3.8).

Revision ID: afec76dacd76
Revises: a3f9c2e17b64
"""

from alembic import op

# Revision identifiers, used by Alembic.
revision = "afec76dacd76"
down_revision = "a3f9c2e17b64"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add the new run payload keys with the values the app reads for them (keys already there are kept)."""
    op.execute(
        "UPDATE runs SET payload = json_insert(payload, "
        "'$.gpu_type_id', NULL, '$.cuda_version', NULL, '$.data_center_id', NULL, "
        "'$.pod_price_per_hour_usd', NULL, '$.pod_fact_reads', 0, '$.refreshed_before_running_at', NULL, "
        "'$.pricing_logged', json('false'), '$.launch_attempts', json('[]'), '$.gpu_candidates', json('[]'))",
    )


def downgrade() -> None:
    """Remove the keys again (never run by the app: a newer database is refused instead)."""
    op.execute(
        "UPDATE runs SET payload = json_remove(payload, "
        "'$.gpu_type_id', '$.cuda_version', '$.data_center_id', '$.pod_price_per_hour_usd', "
        "'$.pod_fact_reads', '$.refreshed_before_running_at', '$.pricing_logged', '$.launch_attempts', "
        "'$.gpu_candidates')",
    )
