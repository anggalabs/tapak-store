"""Data pelanggan: nama lengkap (users.full_name, FR-001) dan data pengiriman checkout
(orders.ship_name, ship_phone, ship_address, ship_note, FR-006). Idempoten: kolom yang sudah ada dilewati.

Semua kolom boleh kosong: akun dan pesanan lama tetap sah, dan pesanan lewat API tidak wajib mengisi data pengiriman.
Catatan MySQL: butuh hak ALTER sementara untuk user aplikasi, sama seperti 0002 dan 0003 (lihat README).

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

COLUMNS = {
    "users": [sa.Column("full_name", sa.String(100), nullable=True)],
    "orders": [
        sa.Column("ship_name", sa.String(100), nullable=True),
        sa.Column("ship_phone", sa.String(20), nullable=True),
        sa.Column("ship_address", sa.String(255), nullable=True),
        sa.Column("ship_note", sa.String(255), nullable=True)],
}


def upgrade():
    insp = sa.inspect(op.get_bind())
    for table, cols in COLUMNS.items():
        have = {c["name"] for c in insp.get_columns(table)}
        for col in cols:
            if col.name not in have:
                op.add_column(table, sa.Column(col.name, col.type, nullable=True))


def downgrade():
    for table, cols in COLUMNS.items():
        with op.batch_alter_table(table) as b:
            for col in cols:
                b.drop_column(col.name)
