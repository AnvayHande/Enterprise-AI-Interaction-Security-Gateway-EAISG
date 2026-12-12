"""Add DB indexes for performance

Revision ID: b054e7792468
Revises: 3647941091e9
Create Date: 2026-12-12 08:29:33.419976

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b054e7792468'
down_revision: Union[str, Sequence[str], None] = '3647941091e9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: add indexes for common query patterns."""
    # requests table indexes (all already exist: user_id_created_at, created_at, final_action, request_hash)
    # findings table indexes (request_id exists, add category and composite)
    op.create_index('ix_findings_category', 'findings', ['category'])
    op.create_index('ix_findings_request_id_category', 'findings', ['request_id', 'category'])
    
    # audit_logs table indexes (event_type exists, add created_at and actor_id)
    op.create_index('ix_audit_logs_created_at', 'audit_logs', ['created_at'])
    op.create_index('ix_audit_logs_actor_id', 'audit_logs', ['actor_id'])


def downgrade() -> None:
    """Downgrade schema: remove indexes."""
    op.drop_index('ix_audit_logs_actor_id', table_name='audit_logs')
    op.drop_index('ix_audit_logs_created_at', table_name='audit_logs')
    op.drop_index('ix_findings_request_id_category', table_name='findings')
    op.drop_index('ix_findings_category', table_name='findings')
