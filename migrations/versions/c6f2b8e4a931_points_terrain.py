"""points géométriques collectés sur le terrain pour compléter les anciens dossiers

Revision ID: c6f2b8e4a931
Revises: b5e9a1d3c824
"""
from alembic import op
import sqlalchemy as sa

revision = 'c6f2b8e4a931'
down_revision = 'b5e9a1d3c824'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('dossiers') as b:
        b.add_column(sa.Column('points_requis', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        'points_terrain',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('dossier_id', sa.Integer(), sa.ForeignKey('dossiers.id'), nullable=False),
        sa.Column('nom', sa.String(80), nullable=False),
        sa.Column('latitude', sa.Float(), nullable=False),
        sa.Column('longitude', sa.Float(), nullable=False),
        sa.Column('precision_m', sa.Float()),
        sa.Column('releve_le', sa.Date()),
        sa.Column('note', sa.String(300)),
        sa.Column('cree_par_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('retire_at', sa.DateTime()),
        sa.Column('retire_par_id', sa.Integer(), sa.ForeignKey('users.id')),
        sa.Column('retire_motif', sa.Text()),
    )
    op.create_index('ix_points_terrain_dossier_id', 'points_terrain', ['dossier_id'])
    op.create_index('ix_points_terrain_retire_at', 'points_terrain', ['retire_at'])


def downgrade():
    op.drop_index('ix_points_terrain_retire_at', table_name='points_terrain')
    op.drop_index('ix_points_terrain_dossier_id', table_name='points_terrain')
    op.drop_table('points_terrain')
    with op.batch_alter_table('dossiers') as b:
        b.drop_column('points_requis')
