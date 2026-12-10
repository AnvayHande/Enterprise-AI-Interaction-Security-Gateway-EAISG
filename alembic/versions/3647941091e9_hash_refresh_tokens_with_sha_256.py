"""Hash refresh tokens with SHA-256

Revision ID: 3647941091e9
Revises: 1ad055ac23e7
Create Date: 2026-12-10 17:53:44.473492

"""
import hashlib
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3647941091e9'
down_revision: Union[str, Sequence[str], None] = '1ad055ac23e7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: hash existing refresh tokens with SHA-256."""
    conn = op.get_bind()
    result = conn.execute(sa.text("SELECT id, refresh_token FROM sessions"))
    for row in result:
        token = row.refresh_token
        # Only hash if not already hashed (SHA-256 hex is 64 chars)
        if len(token) != 64:
            hashed = hashlib.sha256(token.encode("utf-8")).hexdigest()
            conn.execute(
                sa.text("UPDATE sessions SET refresh_token = :hashed WHERE id = :id"),
                {"hashed": hashed, "id": row.id}
            )


def downgrade() -> None:
    """Downgrade schema: cannot reverse hashing."""
    pass
