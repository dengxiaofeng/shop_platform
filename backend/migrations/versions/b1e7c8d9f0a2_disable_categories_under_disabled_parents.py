"""Disable categories below disabled parents.

Revision ID: b1e7c8d9f0a2
Revises: a0d6e7f8b9c1
"""

from alembic import op
import sqlalchemy as sa


revision = "b1e7c8d9f0a2"
down_revision = "a0d6e7f8b9c1"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, parent_id, status FROM product_categories")).all()
    children = {}
    for row in rows:
        children.setdefault(row.parent_id, []).append(row.id)

    disabled = {row.id for row in rows if row.status == "disabled"}
    frontier = list(disabled)
    while frontier:
        parent_id = frontier.pop()
        for child_id in children.get(parent_id, []):
            if child_id not in disabled:
                disabled.add(child_id)
                frontier.append(child_id)

    if disabled:
        bind.execute(
            sa.text("UPDATE product_categories SET status = 'disabled' WHERE id IN :ids")
            .bindparams(sa.bindparam("ids", expanding=True)),
            {"ids": list(disabled)},
        )


def downgrade():
    # The previous enabled state of descendants cannot be recovered safely.
    pass
