"""initial schema

revision = '001'
down_revision = None
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa

def upgrade():
    op.create_table('sources',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('name', sa.String(50), unique=True, nullable=False),
        sa.Column('base_url', sa.String(256)),
        sa.Column('type', sa.String(20)),
        sa.Column('last_checked', sa.DateTime, nullable=True)
    )
    op.create_table('announcements',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('source_id', sa.Integer, sa.ForeignKey('sources.id')),
        sa.Column('external_id', sa.String(64), nullable=False),
        sa.Column('title', sa.Text),
        sa.Column('url', sa.String(512)),
        sa.Column('published_at', sa.DateTime),
        sa.Column('raw_html', sa.Text),
        sa.Column('processed_at', sa.DateTime),
        sa.Column('is_relevant', sa.Boolean, default=False),
        sa.UniqueConstraint('source_id', 'external_id', name='uq_source_ext')
    )
    op.create_table('event_types',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('code', sa.String(20), unique=True),
        sa.Column('description', sa.Text)
    )
    op.create_table('railway_events',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('announcement_id', sa.Integer, sa.ForeignKey('announcements.id')),
        sa.Column('train_number', sa.Integer, nullable=True),
        sa.Column('event_type_id', sa.Integer, sa.ForeignKey('event_types.id')),
        sa.Column('journey_date', sa.Date),
        sa.Column('affected_stations', sa.Text),
        sa.Column('details', sa.Text),
        sa.Column('confidence', sa.Float, default=1.0),
        sa.Column('processed_at', sa.DateTime)
    )
    op.create_table('stations',
        sa.Column('code', sa.String(5), primary_key=True),
        sa.Column('name', sa.String(100)),
        sa.Column('state', sa.String(50)),
        sa.Column('aliases', sa.Text),
        sa.Column('lat', sa.Float),
        sa.Column('lon', sa.Float)
    )
    op.create_table('saved_routes',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('user_id', sa.Integer),
        sa.Column('origin_station', sa.String(5), sa.ForeignKey('stations.code')),
        sa.Column('dest_station', sa.String(5), sa.ForeignKey('stations.code')),
        sa.Column('journey_date', sa.Date)
    )

def downgrade():
    op.drop_table('saved_routes')
    op.drop_table('stations')
    op.drop_table('railway_events')
    op.drop_table('announcements')
    op.drop_table('sources')
    op.drop_table('event_types')