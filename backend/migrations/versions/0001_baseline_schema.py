"""Baseline schema

Revision ID: 0001
Revises: 
Create Date: 2026-12-12 12:46:37.925919
"""
from alembic import op
import sqlalchemy as sa


revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Schema as created by the proof of concept (create_all). Existing databases are stamped at this revision.
    op.create_table('agents',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('provider', sa.String(length=30), nullable=False),
    sa.Column('model', sa.String(length=100), nullable=True),
    sa.Column('system_prompt', sa.Text(), nullable=False),
    sa.Column('tools', sa.JSON(), nullable=False),
    sa.Column('mcp_servers', sa.JSON(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('name')
    )
    op.create_table('alarm_events',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('event_time', sa.DateTime(timezone=True), nullable=True),
    sa.Column('source', sa.String(length=50), nullable=True),
    sa.Column('alarm_name', sa.String(length=300), nullable=True),
    sa.Column('event_key', sa.String(length=200), nullable=True),
    sa.Column('severity', sa.String(length=30), nullable=True),
    sa.Column('device_mac', sa.String(length=50), nullable=True),
    sa.Column('device_name', sa.String(length=200), nullable=True),
    sa.Column('site_id', sa.String(length=420), nullable=True),
    sa.Column('host_id', sa.String(length=200), nullable=True),
    sa.Column('message', sa.Text(), nullable=True),
    sa.Column('link', sa.Text(), nullable=True),
    sa.Column('payload_hash', sa.String(length=64), nullable=False),
    sa.Column('raw', sa.JSON(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('payload_hash')
    )
    with op.batch_alter_table('alarm_events', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_alarm_events_alarm_name'), ['alarm_name'], unique=False)
        batch_op.create_index(batch_op.f('ix_alarm_events_device_mac'), ['device_mac'], unique=False)
        batch_op.create_index(batch_op.f('ix_alarm_events_event_key'), ['event_key'], unique=False)
        batch_op.create_index(batch_op.f('ix_alarm_events_event_time'), ['event_time'], unique=False)
        batch_op.create_index(batch_op.f('ix_alarm_events_received_at'), ['received_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_alarm_events_site_id'), ['site_id'], unique=False)

    op.create_table('connections',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('api_key_encrypted', sa.Text(), nullable=False),
    sa.Column('base_url', sa.String(length=300), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_sync_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('devices',
    sa.Column('id', sa.String(length=200), nullable=False),
    sa.Column('host_id', sa.String(length=200), nullable=False),
    sa.Column('site_id', sa.String(length=420), nullable=True),
    sa.Column('mac', sa.String(length=50), nullable=True),
    sa.Column('name', sa.String(length=200), nullable=True),
    sa.Column('model', sa.String(length=100), nullable=True),
    sa.Column('product_line', sa.String(length=100), nullable=True),
    sa.Column('ip', sa.String(length=100), nullable=True),
    sa.Column('status', sa.String(length=50), nullable=True),
    sa.Column('version', sa.String(length=100), nullable=True),
    sa.Column('firmware_status', sa.String(length=100), nullable=True),
    sa.Column('update_available', sa.String(length=100), nullable=True),
    sa.Column('is_console', sa.Boolean(), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('raw', sa.JSON(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('devices', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_devices_host_id'), ['host_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_devices_mac'), ['mac'], unique=False)
        batch_op.create_index(batch_op.f('ix_devices_site_id'), ['site_id'], unique=False)

    op.create_table('isp_metrics',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('site_id', sa.String(length=420), nullable=False),
    sa.Column('host_id', sa.String(length=200), nullable=True),
    sa.Column('ts', sa.DateTime(timezone=True), nullable=False),
    sa.Column('interval', sa.String(length=10), nullable=False),
    sa.Column('avg_latency_ms', sa.Float(), nullable=True),
    sa.Column('max_latency_ms', sa.Float(), nullable=True),
    sa.Column('packet_loss_pct', sa.Float(), nullable=True),
    sa.Column('download_kbps', sa.Float(), nullable=True),
    sa.Column('upload_kbps', sa.Float(), nullable=True),
    sa.Column('uptime_pct', sa.Float(), nullable=True),
    sa.Column('downtime_s', sa.Float(), nullable=True),
    sa.Column('isp_name', sa.String(length=200), nullable=True),
    sa.Column('raw', sa.JSON(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('site_id', 'ts', 'interval', name='uq_isp_metric')
    )
    with op.batch_alter_table('isp_metrics', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_isp_metrics_site_id'), ['site_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_isp_metrics_ts'), ['ts'], unique=False)

    op.create_table('site_snapshots',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('site_id', sa.String(length=420), nullable=False),
    sa.Column('host_id', sa.String(length=200), nullable=True),
    sa.Column('ts', sa.DateTime(timezone=True), nullable=False),
    sa.Column('total_devices', sa.Integer(), nullable=True),
    sa.Column('offline_devices', sa.Integer(), nullable=True),
    sa.Column('pending_update_devices', sa.Integer(), nullable=True),
    sa.Column('wifi_clients', sa.Integer(), nullable=True),
    sa.Column('wired_clients', sa.Integer(), nullable=True),
    sa.Column('guest_clients', sa.Integer(), nullable=True),
    sa.Column('critical_notifications', sa.Integer(), nullable=True),
    sa.Column('wan_uptime_pct', sa.Float(), nullable=True),
    sa.Column('tx_retry_pct', sa.Float(), nullable=True),
    sa.Column('isp_name', sa.String(length=200), nullable=True),
    sa.Column('raw', sa.JSON(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('site_snapshots', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_site_snapshots_site_id'), ['site_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_site_snapshots_ts'), ['ts'], unique=False)

    op.create_table('agent_runs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('agent_id', sa.Integer(), nullable=False),
    sa.Column('provider', sa.String(length=30), nullable=False),
    sa.Column('model', sa.String(length=100), nullable=True),
    sa.Column('site_id', sa.String(length=420), nullable=True),
    sa.Column('window_start', sa.DateTime(timezone=True), nullable=True),
    sa.Column('window_end', sa.DateTime(timezone=True), nullable=True),
    sa.Column('prompt', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('output', sa.Text(), nullable=True),
    sa.Column('tool_calls', sa.JSON(), nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('agent_runs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_agent_runs_agent_id'), ['agent_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_agent_runs_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_agent_runs_site_id'), ['site_id'], unique=False)

    op.create_table('hosts',
    sa.Column('id', sa.String(length=200), nullable=False),
    sa.Column('connection_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=True),
    sa.Column('hardware_id', sa.String(length=200), nullable=True),
    sa.Column('type', sa.String(length=100), nullable=True),
    sa.Column('ip_address', sa.String(length=100), nullable=True),
    sa.Column('firmware_version', sa.String(length=100), nullable=True),
    sa.Column('is_online', sa.Boolean(), nullable=True),
    sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('raw', sa.JSON(), nullable=False),
    sa.ForeignKeyConstraint(['connection_id'], ['connections.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('hosts', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_hosts_connection_id'), ['connection_id'], unique=False)

    op.create_table('sites',
    sa.Column('id', sa.String(length=420), nullable=False),
    sa.Column('unifi_site_id', sa.String(length=420), nullable=False),
    sa.Column('host_id', sa.String(length=200), nullable=True),
    sa.Column('connection_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=True),
    sa.Column('description', sa.String(length=300), nullable=True),
    sa.Column('timezone', sa.String(length=100), nullable=True),
    sa.Column('monitored', sa.Boolean(), nullable=False),
    sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('raw', sa.JSON(), nullable=False),
    sa.ForeignKeyConstraint(['connection_id'], ['connections.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('sites', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_sites_connection_id'), ['connection_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_sites_host_id'), ['host_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_sites_unifi_site_id'), ['unifi_site_id'], unique=False)



def downgrade() -> None:
    # Schema as created by the proof of concept (create_all). Existing databases are stamped at this revision.
    with op.batch_alter_table('sites', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_sites_unifi_site_id'))
        batch_op.drop_index(batch_op.f('ix_sites_host_id'))
        batch_op.drop_index(batch_op.f('ix_sites_connection_id'))

    op.drop_table('sites')
    with op.batch_alter_table('hosts', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_hosts_connection_id'))

    op.drop_table('hosts')
    with op.batch_alter_table('agent_runs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_agent_runs_site_id'))
        batch_op.drop_index(batch_op.f('ix_agent_runs_created_at'))
        batch_op.drop_index(batch_op.f('ix_agent_runs_agent_id'))

    op.drop_table('agent_runs')
    with op.batch_alter_table('site_snapshots', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_site_snapshots_ts'))
        batch_op.drop_index(batch_op.f('ix_site_snapshots_site_id'))

    op.drop_table('site_snapshots')
    with op.batch_alter_table('isp_metrics', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_isp_metrics_ts'))
        batch_op.drop_index(batch_op.f('ix_isp_metrics_site_id'))

    op.drop_table('isp_metrics')
    with op.batch_alter_table('devices', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_devices_site_id'))
        batch_op.drop_index(batch_op.f('ix_devices_mac'))
        batch_op.drop_index(batch_op.f('ix_devices_host_id'))

    op.drop_table('devices')
    op.drop_table('connections')
    with op.batch_alter_table('alarm_events', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_alarm_events_site_id'))
        batch_op.drop_index(batch_op.f('ix_alarm_events_received_at'))
        batch_op.drop_index(batch_op.f('ix_alarm_events_event_time'))
        batch_op.drop_index(batch_op.f('ix_alarm_events_event_key'))
        batch_op.drop_index(batch_op.f('ix_alarm_events_device_mac'))
        batch_op.drop_index(batch_op.f('ix_alarm_events_alarm_name'))

    op.drop_table('alarm_events')
    op.drop_table('agents')
