"""Initial Flare schema: incidents, call sessions, relations, review audit.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-29
"""
import geoalchemy2
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.execute("CREATE SEQUENCE IF NOT EXISTS incident_reference_seq")

    op.create_table(
        "incidents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("reference", sa.String(32), nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("location_text", sa.Text(), nullable=False),
        sa.Column(
            "location",
            geoalchemy2.types.Geography(geometry_type="POINT", srid=4326),
            nullable=True,
        ),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("impact_observed", sa.Text(), nullable=True),
        sa.Column("ongoing_status", sa.String(32), nullable=False, server_default="unknown"),
        sa.Column("evidence_available", sa.Boolean(), nullable=True),
        sa.Column("follow_up_preference", sa.Boolean(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="PENDING_REVIEW"),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column(
            "missing_fields",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("embedding", postgresql.ARRAY(sa.Float()), nullable=True),
        sa.Column("embedding_model", sa.String(64), nullable=True),
        sa.Column("idempotency_key", sa.String(160), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.Column("reviewed_by", sa.String(320), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.UniqueConstraint("reference", name="incidents_reference_key"),
        sa.UniqueConstraint("idempotency_key", name="incidents_idempotency_key_key"),
    )
    op.create_index("ix_incidents_reference", "incidents", ["reference"], unique=True)
    op.create_index("ix_incidents_status", "incidents", ["status"])
    # GeoAlchemy2 creates the GiST spatial index (idx_incidents_location) with the table.

    op.create_table(
        "call_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("twilio_call_sid", sa.String(64), nullable=False),
        sa.Column("relay_session_id", sa.String(64), nullable=True),
        sa.Column("caller_hash", sa.String(64), nullable=True),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.Column("state", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column(
            "transcript", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column(
            "incident_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("incidents.id"),
            nullable=True,
        ),
        sa.UniqueConstraint("twilio_call_sid", name="call_sessions_twilio_call_sid_key"),
    )
    op.create_index(
        "ix_call_sessions_twilio_call_sid", "call_sessions", ["twilio_call_sid"], unique=True
    )

    op.create_table(
        "incident_relations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "incident_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("incidents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "related_incident_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("incidents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("similarity", sa.Float(), nullable=False, server_default="0"),
        sa.Column("relation_type", sa.String(32), nullable=False),
        sa.Column("reviewed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.UniqueConstraint(
            "incident_id", "related_incident_id", "relation_type", name="uq_incident_relation"
        ),
    )
    op.create_index("ix_incident_relations_incident_id", "incident_relations", ["incident_id"])
    op.create_index(
        "ix_incident_relations_related_incident_id", "incident_relations", ["related_incident_id"]
    )

    op.create_table(
        "review_actions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "incident_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("incidents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("reviewer", sa.String(320), nullable=False),
        sa.Column("decision", sa.String(32), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
    )
    op.create_index("ix_review_actions_incident_id", "review_actions", ["incident_id"])


def downgrade() -> None:
    op.drop_table("review_actions")
    op.drop_table("incident_relations")
    op.drop_table("call_sessions")
    op.drop_table("incidents")
    op.execute("DROP SEQUENCE IF EXISTS incident_reference_seq")
