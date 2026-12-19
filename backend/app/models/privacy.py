from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, Text, func

from ..database import Base


class ConsentEvent(Base):
    """Append-only record of privacy notice acknowledgements and optional choices."""

    __tablename__ = "consent_events"
    __table_args__ = (
        CheckConstraint(
            "purpose IN ('service_notice', 'optional_analytics')",
            name="consent_events_purpose_check",
        ),
        CheckConstraint(
            "action IN ('notice_acknowledged', 'granted', 'withdrawn')",
            name="consent_events_action_check",
        ),
        Index("consent_events_user_purpose_time_idx", "user_id", "purpose", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    purpose = Column(String(40), nullable=False)
    action = Column(String(32), nullable=False)
    consent_version = Column(String(40), nullable=False)
    notice_version = Column(String(40), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PrivacyRequest(Base):
    """User-submitted privacy requests; request text is user-owned personal data."""

    __tablename__ = "privacy_requests"
    __table_args__ = (
        CheckConstraint(
            "request_type IN ('access', 'correction', 'erasure', 'consent_withdrawal', 'grievance', 'other')",
            name="privacy_requests_type_check",
        ),
        CheckConstraint(
            "status IN ('submitted', 'acknowledged', 'under_review', 'additional_information_required', 'approved', 'rejected', 'completed', 'cancelled')",
            name="privacy_requests_status_check",
        ),
        Index("privacy_requests_user_created_idx", "user_id", "created_at"),
    )

    id = Column(String(36), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    request_type = Column(String(24), nullable=False)
    status = Column(String(40), nullable=False, default="submitted", server_default="submitted")
    message = Column(Text)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    completed_at = Column(DateTime(timezone=True))


class PrivacyRequestHistory(Base):
    __tablename__ = "privacy_request_history"
    __table_args__ = (
        CheckConstraint("actor_type IN ('user', 'staff', 'system')", name="privacy_request_history_actor_check"),
        Index("privacy_request_history_request_time_idx", "request_id", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    request_id = Column(String(36), ForeignKey("privacy_requests.id", ondelete="CASCADE"), nullable=False)
    actor_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    actor_type = Column(String(16), nullable=False)
    old_status = Column(String(40))
    new_status = Column(String(40), nullable=False)
    public_message = Column(Text)
    staff_note = Column(Text)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class OneTimeToken(Base):
    __tablename__ = "one_time_tokens"
    __table_args__ = (
        CheckConstraint("purpose IN ('password_reset', 'email_verification', 'email_change')", name="one_time_tokens_purpose_check"),
        Index("one_time_tokens_user_purpose_expiry_idx", "user_id", "purpose", "expires_at"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    purpose = Column(String(32), nullable=False)
    token_hash = Column(String(64), nullable=False, unique=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    consumed_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class NotificationOutbox(Base):
    __tablename__ = "notification_outbox"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'sending', 'delivered', 'failed', 'blocked_configuration')", name="notification_outbox_status_check"),
        Index("notification_outbox_status_due_idx", "status", "next_attempt_at"),
    )

    id = Column(Integer, primary_key=True)
    event_type = Column(String(48), nullable=False)
    recipient = Column(String(254), nullable=False)
    encrypted_payload = Column(Text)
    idempotency_key = Column(String(180), nullable=False, unique=True)
    status = Column(String(32), nullable=False, default="pending", server_default="pending")
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    next_attempt_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    locked_at = Column(DateTime(timezone=True))
    delivered_at = Column(DateTime(timezone=True))
    last_error_code = Column(String(80))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class MfaRecoveryCode(Base):
    __tablename__ = "mfa_recovery_codes"
    __table_args__ = (
        Index("mfa_recovery_codes_user_idx", "user_id"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    code_hash = Column(String(64), nullable=False)
    used_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class SecurityAuditLog(Base):
    __tablename__ = "security_audit_logs"
    __table_args__ = (
        Index("security_audit_logs_event_time_idx", "event_type", "created_at"),
        Index("security_audit_logs_user_time_idx", "user_id", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    event_type = Column(String(64), nullable=False)
    outcome = Column(String(24), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    ip_hash = Column(String(16), nullable=True)
    resource = Column(String(120), nullable=True)
    metadata_json = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
