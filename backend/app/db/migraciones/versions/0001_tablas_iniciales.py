"""tablas iniciales

Revision ID: 0001
Revises: 
Create Date: 2026-12-03 16:13:21.544371
"""
from alembic import op
import sqlalchemy as sa
import sqlmodel


revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('posicion_cartera',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('simbolo', sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
    sa.Column('con_id', sa.Integer(), nullable=False),
    sa.Column('cantidad', sa.Float(), nullable=False),
    sa.Column('exportada_en', sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('posicion_cartera', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_posicion_cartera_con_id'), ['con_id'], unique=False)

    op.create_table('precio_diario',
    sa.Column('simbolo', sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
    sa.Column('fecha', sa.Date(), nullable=False),
    sa.Column('cierre', sa.Float(), nullable=False),
    sa.PrimaryKeyConstraint('simbolo', 'fecha')
    )
    op.create_table('propuesta',
    sa.Column('id', sqlmodel.sql.sqltypes.AutoString(length=36), nullable=False),
    sa.Column('tipo', sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
    sa.Column('estado', sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
    sa.Column('cuenta', sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
    sa.Column('creada_en', sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
    sa.Column('vence_en', sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
    sa.Column('ordenes', sa.JSON(), nullable=False),
    sa.Column('parametros', sa.JSON(), nullable=False),
    sa.Column('avisos', sa.JSON(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('serie_descargada',
    sa.Column('simbolo', sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
    sa.Column('con_id', sa.Integer(), nullable=True),
    sa.Column('desde', sa.Date(), nullable=False),
    sa.Column('hasta', sa.Date(), nullable=False),
    sa.Column('dias', sa.Integer(), nullable=False),
    sa.Column('actualizado_en', sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
    sa.PrimaryKeyConstraint('simbolo')
    )
    op.create_table('orden_registrada',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('propuesta_id', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
    sa.Column('fecha', sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
    sa.Column('cuenta', sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
    sa.Column('accion', sqlmodel.sql.sqltypes.AutoString(length=4), nullable=False),
    sa.Column('simbolo', sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
    sa.Column('con_id', sa.Integer(), nullable=True),
    sa.Column('cantidad', sa.Float(), nullable=False),
    sa.Column('limite', sa.Float(), nullable=False),
    sa.Column('estado', sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
    sa.Column('ejecutadas', sa.Float(), nullable=False),
    sa.Column('precio_medio', sa.Float(), nullable=False),
    sa.ForeignKeyConstraint(['propuesta_id'], ['propuesta.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('orden_registrada', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_orden_registrada_fecha'), ['fecha'], unique=False)
        batch_op.create_index(batch_op.f('ix_orden_registrada_propuesta_id'), ['propuesta_id'], unique=False)



def downgrade() -> None:
    with op.batch_alter_table('orden_registrada', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_orden_registrada_propuesta_id'))
        batch_op.drop_index(batch_op.f('ix_orden_registrada_fecha'))

    op.drop_table('orden_registrada')
    op.drop_table('serie_descargada')
    op.drop_table('propuesta')
    op.drop_table('precio_diario')
    with op.batch_alter_table('posicion_cartera', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_posicion_cartera_con_id'))

    op.drop_table('posicion_cartera')
