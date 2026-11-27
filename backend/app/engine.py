"""Core TicketEngine domain module owning state transitions and SQLite invariants."""

from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any

from app.config import Settings, redact_json_value, redact_secrets
from app.constants import (
    ACTOR_ADMIN,
    ACTOR_CUSTOMER,
    ACTOR_SYSTEM,
    AI_CATEGORIES,
    AI_PRIORITIES,
    CATEGORY_TO_DEPARTMENT,
    EVENT_ANALYSIS_FAILED,
    EVENT_ANALYSIS_REQUESTED,
    EVENT_ANALYSIS_SUCCEEDED,
    EVENT_ASSIGNEE_CHANGED,
    EVENT_EMAIL_VERIFICATION_FAILED,
    EVENT_EMAIL_VERIFICATION_SENT,
    EVENT_EMAIL_VERIFIED,
    EVENT_NOTIFICATION_FAILED,
    EVENT_NOTIFICATION_RETRY_REQUESTED,
    EVENT_NOTIFICATION_SENT,
    EVENT_NOTIFICATION_UNKNOWN,
    EVENT_PUBLIC_REPLY_UPDATED,
    EVENT_STATUS_CHANGED,
    EVENT_TICKET_CREATED,
    TRIGGER_AUTO,
    TRIGGER_MANUAL,
    VERIFICATION_STATUS_ALREADY_VERIFIED,
    VERIFICATION_STATUS_SENT,
    VERIFICATION_STATUS_VERIFIED,
)
from app.db import ensure_deployment_profile, init_db, open_connection, write_transaction
from app.errors import BadRequestError, ConflictError, NotFoundError, ValidationError
from app.order_parser import resolve_order_id
from app.pricing import estimate_cost_usd
from app.schemas import (
    AdminKpi,
    AdminTicketDetail,
    AdminTicketListResponse,
    AdminTicketSummary,
    AnalysisRunView,
    DepartmentView,
    HealthResponse,
    NotificationAttemptView,
    PublicTicketView,
    TicketCreateRequest,
    TicketEventView,
    TicketPatchRequest,
    ToolCallView,
)
from app.seams import (
    AnalysisOutcome,
    AnalysisProgressEvent,
    AnalysisRequest,
    AnalyzerSeam,
    DeliveryOutcome,
    MailerSeam,
    NotifierSeam,
    ToolCallRecord,
)
from app.verification import (
    BINDING_MISMATCH_DETAIL,
    EXPIRED_TOKEN_DETAIL,
    INVALID_TOKEN_DETAIL,
    LOOKUP_NOT_FOUND_DETAIL,
    RESEND_COOLDOWN_DETAIL,
    ExpiredVerificationError,
    VerificationCooldownError,
    build_verification_mail,
    expiry_iso,
    hash_verification_token,
    is_expired,
    new_verification_token,
    resend_cooldown_elapsed,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _compute_submission_fingerprint(
    payload: TicketCreateRequest,
    submitted_order_id: str | None,
) -> str:
    confirmed = (
        payload.confirmed_order_id.strip().upper()
        if payload.confirmed_order_id and payload.confirmed_order_id.strip()
        else None
    )
    canonical = json.dumps(
        {
            "customer_name": payload.customer_name,
            "customer_email": str(payload.customer_email),
            "description": payload.description,
            "order_id": submitted_order_id,
            "confirmed_order_id": confirmed,
        },
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _format_notification_text(
    *,
    ticket_no: str,
    summary: str,
    priority: str,
    department_name: str,
    assignee_name: str,
) -> str:
    return (
        f"【紧急工单告警】\n"
        f"工单编号：{ticket_no}\n"
        f"优先级：{priority}\n"
        f"处理部门：{department_name}\n"
        f"负责人：{assignee_name}\n"
        f"问题摘要：{summary}"
    )


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _emit_progress(
    on_progress: Callable[[AnalysisProgressEvent], None] | None,
    event: str,
    data: dict[str, Any],
) -> None:
    if on_progress is None:
        return
    try:
        on_progress(AnalysisProgressEvent(event=event, data=data))
    except Exception:
        # EXIT: progress observer errors must never abort or fail persistence.
        return


def _format_tool_called_payload(
    record: ToolCallRecord, secrets: Iterable[str]
) -> dict[str, Any]:
    secret_tuple = tuple(secrets)
    safe_args = redact_json_value(record.arguments, secret_tuple)
    safe_result = redact_json_value(record.result, secret_tuple)
    if not isinstance(safe_args, dict):
        safe_args = {}
    if not isinstance(safe_result, dict):
        safe_result = {"value": safe_result}

    if safe_result.get("denied") is True:
        tool_status = "denied"
        summary = str(safe_result.get("reason") or "Order access denied")
    elif safe_result.get("exists") is False:
        tool_status = "not_found"
        order_id = str(safe_args.get("order_id") or "")
        if record.tool_name == "query_payment":
            summary = f"订单 {order_id} 无支付记录"
        else:
            summary = str(safe_result.get("message") or f"订单 {order_id} 不存在")
    else:
        tool_status = "ok"
        order_id = str(safe_args.get("order_id") or "")
        if record.tool_name == "query_order":
            summary = f"订单 {order_id} 状态：{safe_result.get('status', '未知')}"
        elif record.tool_name == "query_payment":
            count = int(safe_result.get("successful_payment_count", 0))
            cents = int(safe_result.get("total_success_amount_cents", 0))
            currency = str(safe_result.get("currency") or "CNY")
            summary = (
                f"订单 {order_id} 成功支付 {count} 笔，合计 {cents / 100:.2f} {currency}"
            )
        else:
            summary = json.dumps(safe_result, ensure_ascii=False)[:200]

    return {
        "seq_no": int(record.seq_no),
        "tool_name": str(record.tool_name),
        "arguments": safe_args,
        "status": tool_status,
        "latency_ms": int(record.latency_ms),
        "summary": redact_secrets(summary, secret_tuple),
        "result": safe_result,
    }


@dataclass(frozen=True)
class ReservedReanalysis:
    """Synchronous reservation handle created before starting reanalysis execution."""

    ticket_id: int
    ticket_no: str
    run_id: int
    run_no: int
    request: AnalysisRequest


@dataclass(frozen=True)
class _FinalizedRunResult:
    succeeded: bool
    error_message: str | None
    category: str | None = None
    priority: str | None = None
    summary: str | None = None
    department_id: str | None = None
    department_name: str | None = None
    assignee_name: str | None = None
    assignee_overridden: bool = False
    existing_notification_status: str = "NONE"
    claimed_attempt: tuple[int, str] | None = None
    unrecorded_calls: tuple[ToolCallRecord, ...] = ()


@dataclass(frozen=True)
class _DeliveryResult:
    status: str
    http_status: int | None
    error_message: str | None
    latency_ms: int


class TicketEngine:
    """Deep domain module encapsulating ticket persistence, analysis, and alerts."""

    def __init__(
        self,
        db_path: str | Path,
        analyzer: AnalyzerSeam,
        notifier: NotifierSeam,
        settings: Settings,
        mailer: MailerSeam | None = None,
    ) -> None:
        self._db_path = str(db_path)
        self._analyzer = analyzer
        self._notifier = notifier
        self._mailer = mailer
        self._settings = settings
        self._secrets = settings.known_secrets()
        init_db(self._db_path)
        if self._settings.auth_mode == "enterprise":
            # Lazy import keeps the app.ai package out of engine load time.
            from app.ai.sandbox_ownership import initialize as initialize_sandbox_ownership

            with closing(open_connection(self._db_path)) as conn:
                with write_transaction(conn):
                    initialize_sandbox_ownership(
                        conn, self._settings.sandbox_order_owners
                    )
        ensure_deployment_profile(self._db_path, self._settings.auth_mode)

    def recover_abandoned_work(self) -> dict[str, int]:
        """Mark interrupted analyses FAILED and in-flight claims UNKNOWN at startup."""
        now = _utc_now_iso()
        recovered_analyses = 0
        recovered_notifications = 0

        with closing(open_connection(self._db_path)) as conn:
            with write_transaction(conn):
                pending_runs = conn.execute(
                    "SELECT id, ticket_id FROM analysis_runs WHERE status = 'PENDING'"
                ).fetchall()
                for run in pending_runs:
                    conn.execute(
                        """
                        UPDATE analysis_runs
                        SET status = 'FAILED',
                            error_message = COALESCE(error_message, 'Analysis interrupted by service restart')
                        WHERE id = ? AND status = 'PENDING'
                        """,
                        (run["id"],),
                    )
                    conn.execute(
                        """
                        INSERT INTO ticket_events (ticket_id, event_type, actor, payload_json, created_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            run["ticket_id"],
                            EVENT_ANALYSIS_FAILED,
                            ACTOR_SYSTEM,
                            json.dumps({"reason": "startup_recovery", "run_id": run["id"]}),
                            now,
                        ),
                    )
                    recovered_analyses += 1

                conn.execute(
                    """
                    UPDATE tickets
                    SET analysis_status = 'FAILED',
                        analysis_error = COALESCE(analysis_error, 'Analysis interrupted by service restart'),
                        updated_at = ?
                    WHERE analysis_status = 'PENDING'
                    """,
                    (now,),
                )

                sending_attempts = conn.execute(
                    "SELECT id, ticket_id FROM notification_attempts WHERE status = 'SENDING'"
                ).fetchall()
                for attempt in sending_attempts:
                    conn.execute(
                        """
                        UPDATE notification_attempts
                        SET status = 'UNKNOWN',
                            error_message = COALESCE(error_message, 'Delivery interrupted by service restart; verify receiver before retrying')
                        WHERE id = ? AND status = 'SENDING'
                        """,
                        (attempt["id"],),
                    )
                    conn.execute(
                        """
                        INSERT INTO ticket_events (ticket_id, event_type, actor, payload_json, created_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            attempt["ticket_id"],
                            EVENT_NOTIFICATION_UNKNOWN,
                            ACTOR_SYSTEM,
                            json.dumps({"reason": "startup_recovery", "attempt_id": attempt["id"]}),
                            now,
                        ),
                    )
                    recovered_notifications += 1

                conn.execute(
                    """
                    UPDATE tickets
                    SET notification_status = 'UNKNOWN',
                        notification_error = COALESCE(notification_error, 'Delivery interrupted by service restart; verify receiver before retrying'),
                        updated_at = ?
                    WHERE notification_status = 'SENDING'
                    """,
                    (now,),
                )

        return {
            "recovered_analyses": recovered_analyses,
            "recovered_notifications": recovered_notifications,
        }

    def submit_ticket(
        self, payload: TicketCreateRequest
    ) -> tuple[PublicTicketView, bool]:
        """Create or idempotently replay a ticket submission, then analyze and notify."""
        resolution = resolve_order_id(
            payload.order_id, payload.description, payload.confirmed_order_id
        )
        submission_id = str(payload.submission_id)
        fingerprint = _compute_submission_fingerprint(
            payload, resolution.submitted_order_id
        )
        now = _utc_now_iso()
        verification_token: str | None = None

        with closing(open_connection(self._db_path)) as conn:
            with write_transaction(conn):
                existing = conn.execute(
                    """
                    SELECT submission_fingerprint, original_receipt_json
                    FROM tickets
                    WHERE submission_id = ?
                    """,
                    (submission_id,),
                ).fetchone()
                if existing is not None:
                    if existing["submission_fingerprint"] != fingerprint:
                        raise ConflictError(
                            "submission_id was already used with different ticket data"
                        )
                    receipt = PublicTicketView.model_validate_json(
                        existing["original_receipt_json"]
                    )
                    return receipt, False

                ticket_no = self._allocate_ticket_no(conn, now)
                original_receipt = PublicTicketView(
                    ticket_no=ticket_no,
                    customer_name=payload.customer_name,
                    description=payload.description,
                    order_id=resolution.submitted_order_id,
                    status="待处理",
                    public_reply=None,
                    created_at=now,
                    updated_at=now,
                )
                cursor = conn.execute(
                    """
                    INSERT INTO tickets (
                        ticket_no, submission_id, submission_fingerprint,
                        customer_name, customer_email,
                        submitted_order_id, effective_order_id, order_source,
                        order_candidates_json, original_receipt_json,
                        description, status,
                        analysis_status, notification_status,
                        assignee_overridden, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '待处理', 'PENDING', 'NONE', 0, ?, ?)
                    """,
                    (
                        ticket_no,
                        submission_id,
                        fingerprint,
                        payload.customer_name,
                        str(payload.customer_email),
                        resolution.submitted_order_id,
                        resolution.effective_order_id,
                        resolution.order_source,
                        json.dumps(resolution.candidates, ensure_ascii=False),
                        original_receipt.model_dump_json(),
                        payload.description,
                        now,
                        now,
                    ),
                )
                ticket_id = int(cursor.lastrowid)
                if self._settings.auth_mode == "enterprise":
                    verification_token = new_verification_token()
                    conn.execute(
                        """
                        INSERT INTO ticket_email_verifications (
                            ticket_id, email, token_hash, expires_at,
                            created_at, last_sent_at, consumed_at
                        ) VALUES (?, ?, ?, ?, ?, ?, NULL)
                        """,
                        (
                            ticket_id,
                            str(payload.customer_email),
                            hash_verification_token(verification_token),
                            expiry_iso(
                                datetime.now(timezone.utc),
                                self._settings.email_verification_ttl_seconds,
                            ),
                            now,
                            now,
                        ),
                    )
                run_cursor = conn.execute(
                    """
                    INSERT INTO analysis_runs (
                        ticket_id, run_no, trigger_type, status, model_name, created_at
                    ) VALUES (?, 1, ?, 'PENDING', ?, ?)
                    """,
                    (ticket_id, TRIGGER_AUTO, self._settings.model_name, now),
                )
                run_id = int(run_cursor.lastrowid)
                conn.execute(
                    "UPDATE tickets SET latest_run_id = ? WHERE id = ?",
                    (run_id, ticket_id),
                )
                conn.execute(
                    """
                    INSERT INTO ticket_events (ticket_id, event_type, actor, payload_json, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        ticket_id,
                        EVENT_TICKET_CREATED,
                        ACTOR_SYSTEM,
                        json.dumps(
                            {
                                "ticket_no": ticket_no,
                                "order_source": resolution.order_source,
                                "effective_order_id": resolution.effective_order_id,
                            },
                            ensure_ascii=False,
                        ),
                        now,
                    ),
                )

        if verification_token is not None:
            self._send_verification_email(
                ticket_id=ticket_id,
                ticket_no=ticket_no,
                recipient=str(payload.customer_email),
                raw_token=verification_token,
            )

        analysis_request = AnalysisRequest(
            ticket_id=ticket_id,
            ticket_no=ticket_no,
            customer_name=payload.customer_name,
            customer_email=str(payload.customer_email),
            description=payload.description,
            submitted_order_id=resolution.submitted_order_id,
            effective_order_id=resolution.effective_order_id,
            order_source=resolution.order_source,
            order_candidates=list(resolution.candidates),
            deadline_seconds=self._settings.analysis_deadline_seconds,
            enforce_order_ownership=self._settings.auth_mode == "enterprise",
            verified_owner_email=None,
        )
        self._execute_analysis_and_notify(
            request=analysis_request,
            run_id=run_id,
            trigger_type=TRIGGER_AUTO,
        )
        return original_receipt, True

    def reserve_reanalysis(
        self, ticket_no: str, *, actor: str = ACTOR_ADMIN
    ) -> ReservedReanalysis:
        """Reserve a single PENDING manual analysis run in a short write transaction."""
        normalized_no = ticket_no.strip()
        now = _utc_now_iso()

        with closing(open_connection(self._db_path)) as conn:
            with write_transaction(conn):
                ticket = conn.execute(
                    "SELECT * FROM tickets WHERE ticket_no = ?", (normalized_no,)
                ).fetchone()
                if ticket is None:
                    raise NotFoundError("Ticket not found")
                if ticket["analysis_status"] == "PENDING":
                    raise ConflictError("An analysis run is already in progress")

                next_run_no = int(
                    conn.execute(
                        "SELECT COALESCE(MAX(run_no), 0) + 1 FROM analysis_runs WHERE ticket_id = ?",
                        (ticket["id"],),
                    ).fetchone()[0]
                )
                run_cursor = conn.execute(
                    """
                    INSERT INTO analysis_runs (
                        ticket_id, run_no, trigger_type, status, model_name, created_at
                    ) VALUES (?, ?, ?, 'PENDING', ?, ?)
                    """,
                    (
                        ticket["id"],
                        next_run_no,
                        TRIGGER_MANUAL,
                        self._settings.model_name,
                        now,
                    ),
                )
                run_id = int(run_cursor.lastrowid)
                conn.execute(
                    """
                    UPDATE tickets
                    SET analysis_status = 'PENDING',
                        analysis_error = NULL,
                        latest_run_id = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (run_id, now, ticket["id"]),
                )
                conn.execute(
                    """
                    INSERT INTO ticket_events (
                        ticket_id, event_type, actor, payload_json, created_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        ticket["id"],
                        EVENT_ANALYSIS_REQUESTED,
                        actor,
                        json.dumps({"run_id": run_id}, ensure_ascii=False),
                        now,
                    ),
                )

                candidates = json.loads(ticket["order_candidates_json"])
                analysis_request = AnalysisRequest(
                    ticket_id=int(ticket["id"]),
                    ticket_no=ticket["ticket_no"],
                    customer_name=ticket["customer_name"],
                    customer_email=ticket["customer_email"],
                    description=ticket["description"],
                    submitted_order_id=ticket["submitted_order_id"],
                    effective_order_id=ticket["effective_order_id"],
                    order_source=ticket["order_source"],
                    order_candidates=candidates,
                    deadline_seconds=self._settings.analysis_deadline_seconds,
                    enforce_order_ownership=self._settings.auth_mode == "enterprise",
                    verified_owner_email=ticket["verified_email"],
                )
                return ReservedReanalysis(
                    ticket_id=int(ticket["id"]),
                    ticket_no=ticket["ticket_no"],
                    run_id=run_id,
                    run_no=next_run_no,
                    request=analysis_request,
                )

    def execute_reserved_reanalysis(
        self,
        reserved: ReservedReanalysis,
        *,
        on_progress: Callable[[AnalysisProgressEvent], None] | None = None,
    ) -> AdminTicketDetail:
        """Execute a reserved reanalysis run, emit progress events, and reconcile detail."""
        order_status = (
            "ambiguous"
            if reserved.request.order_source == "AMBIGUOUS"
            else ("resolved" if reserved.request.effective_order_id else "none")
        )
        _emit_progress(
            on_progress,
            "order_resolved",
            {
                "ticket_no": reserved.ticket_no,
                "run_id": reserved.run_id,
                "run_no": reserved.run_no,
                "submitted_order_id": reserved.request.submitted_order_id,
                "effective_order_id": reserved.request.effective_order_id,
                "order_source": reserved.request.order_source,
                "order_candidates": list(reserved.request.order_candidates),
                "status": order_status,
            },
        )

        try:
            finalized = self._execute_analysis_and_notify(
                request=reserved.request,
                run_id=reserved.run_id,
                trigger_type=TRIGGER_MANUAL,
                on_progress=on_progress,
            )
        except Exception as exc:
            # EXIT: finalize any still-pending reserved run before surfacing a terminal failure event.
            safe_error = redact_secrets(
                f"{type(exc).__name__}: {exc}", self._secrets
            )
            self._fail_pending_run_if_needed(
                ticket_id=reserved.ticket_id,
                run_id=reserved.run_id,
                safe_error=safe_error,
            )
            if on_progress is None:
                raise
            detail = self.get_admin_ticket(reserved.ticket_no)
            _emit_progress(
                on_progress,
                "failed",
                {
                    "error_message": safe_error,
                    "detail": detail.model_dump(),
                },
            )
            return detail

        detail = self.get_admin_ticket(reserved.ticket_no)
        if finalized is not None and finalized.succeeded:
            _emit_progress(on_progress, "completed", {"detail": detail.model_dump()})
        else:
            raw_error = (
                finalized.error_message
                if finalized is not None and finalized.error_message
                else detail.analysis_error or "Analysis failed"
            )
            safe_error = redact_secrets(raw_error, self._secrets)
            _emit_progress(
                on_progress,
                "failed",
                {
                    "error_message": safe_error,
                    "detail": detail.model_dump(),
                },
            )
        return detail

    def reanalyze_ticket(
        self, ticket_no: str, *, actor: str = ACTOR_ADMIN
    ) -> AdminTicketDetail:
        """Reserve a new analysis run, execute analysis, and return updated detail."""
        reserved = self.reserve_reanalysis(ticket_no, actor=actor)
        return self.execute_reserved_reanalysis(reserved)

    def retry_notification(
        self,
        ticket_no: str,
        *,
        confirm_unknown: bool = False,
        expected_attempt_id: int | None = None,
        actor: str = ACTOR_ADMIN,
    ) -> AdminTicketDetail:
        """Manually retry an urgent notification from FAILED or confirmed UNKNOWN."""
        normalized_no = ticket_no.strip()
        now = _utc_now_iso()

        with closing(open_connection(self._db_path)) as conn:
            with write_transaction(conn):
                ticket = conn.execute(
                    "SELECT * FROM tickets WHERE ticket_no = ?", (normalized_no,)
                ).fetchone()
                if ticket is None:
                    raise NotFoundError("Ticket not found")
                if ticket["ai_priority"] != "高":
                    raise BadRequestError(
                        "Only high-priority tickets can send urgent notifications"
                    )
                notif_status = ticket["notification_status"]
                if notif_status in ("NONE", "SENDING", "SENT"):
                    raise ConflictError(
                        f"Cannot retry notification while status is {notif_status}"
                    )

                latest_attempt = conn.execute(
                    """
                    SELECT id, status
                    FROM notification_attempts
                    WHERE ticket_id = ?
                    ORDER BY id DESC
                    LIMIT 1
                    """,
                    (ticket["id"],),
                ).fetchone()

                if notif_status == "UNKNOWN":
                    if not confirm_unknown or expected_attempt_id is None:
                        raise BadRequestError(
                            "Retrying an UNKNOWN notification requires confirm_unknown=true and expected_attempt_id"
                        )
                    if latest_attempt is None or expected_attempt_id != int(
                        latest_attempt["id"]
                    ):
                        raise ConflictError(
                            "expected_attempt_id does not match the current notification attempt"
                        )

                dept_name = self._lookup_department_name(conn, ticket["department_id"])
                payload_text = _format_notification_text(
                    ticket_no=ticket["ticket_no"],
                    summary=ticket["ai_summary"] or ticket["description"][:80],
                    priority=ticket["ai_priority"],
                    department_name=dept_name or "未分配",
                    assignee_name=ticket["assignee_name"] or "未分配",
                )
                conn.execute(
                    """
                    UPDATE tickets
                    SET notification_status = 'SENDING',
                        notification_error = NULL,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (now, ticket["id"]),
                )
                attempt_cursor = conn.execute(
                    """
                    INSERT INTO notification_attempts (
                        ticket_id, event_type, trigger_type, destination_id,
                        payload_text, status, created_at
                    ) VALUES (?, 'HIGH_PRIORITY_ALERT', ?, ?, ?, 'SENDING', ?)
                    """,
                    (
                        ticket["id"],
                        TRIGGER_MANUAL,
                        self._notifier.destination_id,
                        payload_text,
                        now,
                    ),
                )
                attempt_id = int(attempt_cursor.lastrowid)
                ticket_id = int(ticket["id"])
                conn.execute(
                    """
                    INSERT INTO ticket_events (
                        ticket_id, event_type, actor, payload_json, created_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        ticket_id,
                        EVENT_NOTIFICATION_RETRY_REQUESTED,
                        actor,
                        json.dumps({"attempt_id": attempt_id}, ensure_ascii=False),
                        now,
                    ),
                )

        self._deliver_attempt(ticket_id, attempt_id, payload_text)
        return self.get_admin_ticket(normalized_no)

    def update_ticket(
        self,
        ticket_no: str,
        payload: TicketPatchRequest,
        *,
        actor: str = ACTOR_ADMIN,
    ) -> AdminTicketDetail:
        """Apply partial admin updates while preserving AI category and notification lock."""
        normalized_no = ticket_no.strip()
        supplied = payload.model_fields_set
        now = _utc_now_iso()

        with closing(open_connection(self._db_path)) as conn:
            with write_transaction(conn):
                ticket = conn.execute(
                    "SELECT * FROM tickets WHERE ticket_no = ?", (normalized_no,)
                ).fetchone()
                if ticket is None:
                    raise NotFoundError("Ticket not found")

                events_to_add: list[tuple[str, dict[str, Any]]] = []
                new_status = self._resolve_status_patch(
                    ticket, payload, supplied, events_to_add
                )
                new_dept, new_assignee, new_overridden = self._resolve_routing_patch(
                    conn, ticket, payload, supplied, events_to_add
                )
                new_reply, new_reply_at = self._resolve_reply_patch(
                    ticket, payload, supplied, now, events_to_add
                )

                if events_to_add or new_overridden != int(ticket["assignee_overridden"]):
                    conn.execute(
                        """
                        UPDATE tickets
                        SET status = ?,
                            department_id = ?,
                            assignee_name = ?,
                            assignee_overridden = ?,
                            public_reply = ?,
                            public_reply_at = ?,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            new_status,
                            new_dept,
                            new_assignee,
                            new_overridden,
                            new_reply,
                            new_reply_at,
                            now,
                            ticket["id"],
                        ),
                    )
                    for event_type, event_payload in events_to_add:
                        conn.execute(
                            """
                            INSERT INTO ticket_events (
                                ticket_id, event_type, actor, payload_json, created_at
                            ) VALUES (?, ?, ?, ?, ?)
                            """,
                            (
                                ticket["id"],
                                event_type,
                                actor,
                                json.dumps(event_payload, ensure_ascii=False),
                                now,
                            ),
                        )

        return self.get_admin_ticket(normalized_no)

    def _resolve_status_patch(
        self,
        ticket: sqlite3.Row,
        payload: TicketPatchRequest,
        supplied: set[str],
        events_to_add: list[tuple[str, dict[str, Any]]],
    ) -> str:
        if "status" not in supplied:
            return ticket["status"]
        if payload.status is None:
            raise ValidationError("status cannot be null")
        if payload.status != ticket["status"]:
            events_to_add.append(
                (EVENT_STATUS_CHANGED, {"from": ticket["status"], "to": payload.status})
            )
        return payload.status

    def _resolve_routing_patch(
        self,
        conn: sqlite3.Connection,
        ticket: sqlite3.Row,
        payload: TicketPatchRequest,
        supplied: set[str],
        events_to_add: list[tuple[str, dict[str, Any]]],
    ) -> tuple[str | None, str | None, int]:
        new_dept = ticket["department_id"]
        new_assignee = ticket["assignee_name"]
        new_overridden = int(ticket["assignee_overridden"])

        if "department_id" in supplied:
            if payload.department_id is None:
                raise ValidationError("department_id cannot be null")
            dept = conn.execute(
                "SELECT id FROM departments WHERE id = ?",
                (payload.department_id,),
            ).fetchone()
            if dept is None:
                raise ValidationError(f"Unknown department_id: {payload.department_id}")
            new_dept = payload.department_id
            new_overridden = 1

        if "assignee_name" in supplied:
            if payload.assignee_name is None:
                raise ValidationError("assignee_name cannot be null")
            new_assignee = payload.assignee_name
            new_overridden = 1

        if new_dept != ticket["department_id"] or new_assignee != ticket["assignee_name"]:
            events_to_add.append(
                (
                    EVENT_ASSIGNEE_CHANGED,
                    {
                        "from_department_id": ticket["department_id"],
                        "to_department_id": new_dept,
                        "from_assignee": ticket["assignee_name"],
                        "to_assignee": new_assignee,
                    },
                )
            )
        return new_dept, new_assignee, new_overridden

    def _resolve_reply_patch(
        self,
        ticket: sqlite3.Row,
        payload: TicketPatchRequest,
        supplied: set[str],
        now: str,
        events_to_add: list[tuple[str, dict[str, Any]]],
    ) -> tuple[str | None, str | None]:
        if "public_reply" not in supplied or payload.public_reply == ticket["public_reply"]:
            return ticket["public_reply"], ticket["public_reply_at"]
        events_to_add.append(
            (EVENT_PUBLIC_REPLY_UPDATED, {"public_reply": payload.public_reply})
        )
        reply_at = now if payload.public_reply is not None else None
        return payload.public_reply, reply_at

    def lookup_public_ticket(self, ticket_no: str, email: str) -> PublicTicketView:
        """Return strictly the 8-field PublicTicketView when ticket_no and email match."""
        normalized_no = ticket_no.strip().upper()
        normalized_email = email.strip().lower()
        with closing(open_connection(self._db_path)) as conn:
            row = conn.execute(
                """
                SELECT ticket_no, customer_name, description, submitted_order_id,
                       status, public_reply, created_at, updated_at
                FROM tickets
                WHERE ticket_no = ? AND customer_email = ?
                """,
                (normalized_no, normalized_email),
            ).fetchone()
        if row is None:
            raise NotFoundError(LOOKUP_NOT_FOUND_DETAIL)
        return PublicTicketView(
            ticket_no=row["ticket_no"],
            customer_name=row["customer_name"],
            description=row["description"],
            order_id=row["submitted_order_id"],
            status=row["status"],
            public_reply=row["public_reply"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def verify_email(self, token: str) -> str:
        """Bind the submitted mailbox on first confirmation; never starts an analysis run."""
        token_hash = hash_verification_token(token)
        now_dt = datetime.now(timezone.utc)
        now = _utc_now_iso()

        with closing(open_connection(self._db_path)) as conn:
            with write_transaction(conn):
                row = conn.execute(
                    """
                    SELECT v.ticket_id, v.email, v.expires_at, v.consumed_at,
                           t.verified_email
                    FROM ticket_email_verifications v
                    JOIN tickets t ON t.id = v.ticket_id
                    WHERE v.token_hash = ?
                    """,
                    (token_hash,),
                ).fetchone()
                if row is None:
                    raise NotFoundError(INVALID_TOKEN_DETAIL)
                if row["consumed_at"] is not None or row["verified_email"] is not None:
                    if row["verified_email"] == row["email"]:
                        return VERIFICATION_STATUS_ALREADY_VERIFIED
                    raise ConflictError(BINDING_MISMATCH_DETAIL)
                if is_expired(row["expires_at"], now_dt):
                    raise ExpiredVerificationError(EXPIRED_TOKEN_DETAIL)

                conn.execute(
                    """
                    UPDATE tickets
                    SET verified_email = ?, email_verified_at = ?, updated_at = ?
                    WHERE id = ? AND verified_email IS NULL
                    """,
                    (row["email"], now, now, row["ticket_id"]),
                )
                conn.execute(
                    """
                    UPDATE ticket_email_verifications
                    SET consumed_at = ?
                    WHERE ticket_id = ? AND consumed_at IS NULL
                    """,
                    (now, row["ticket_id"]),
                )
                conn.execute(
                    """
                    INSERT INTO ticket_events (
                        ticket_id, event_type, actor, payload_json, created_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        row["ticket_id"],
                        EVENT_EMAIL_VERIFIED,
                        ACTOR_CUSTOMER,
                        json.dumps({"email": row["email"]}, ensure_ascii=False),
                        now,
                    ),
                )
        return VERIFICATION_STATUS_VERIFIED

    def resend_verification(self, ticket_no: str, email: str) -> str:
        """Rotate a ticket's verification token under the cooldown and mail the new link."""
        normalized_no = ticket_no.strip().upper()
        normalized_email = email.strip().lower()
        now_dt = datetime.now(timezone.utc)
        now = _utc_now_iso()
        raw_token = new_verification_token()
        token_hash = hash_verification_token(raw_token)

        with closing(open_connection(self._db_path)) as conn:
            with write_transaction(conn):
                ticket = conn.execute(
                    """
                    SELECT id, ticket_no, customer_email, verified_email
                    FROM tickets
                    WHERE ticket_no = ? AND customer_email = ?
                    """,
                    (normalized_no, normalized_email),
                ).fetchone()
                if ticket is None:
                    raise NotFoundError(LOOKUP_NOT_FOUND_DETAIL)
                if ticket["verified_email"] is not None:
                    return VERIFICATION_STATUS_ALREADY_VERIFIED

                existing = conn.execute(
                    """
                    SELECT last_sent_at FROM ticket_email_verifications
                    WHERE ticket_id = ?
                    """,
                    (ticket["id"],),
                ).fetchone()
                if existing is not None and not resend_cooldown_elapsed(
                    existing["last_sent_at"],
                    now_dt,
                    self._settings.email_verification_resend_seconds,
                ):
                    raise VerificationCooldownError(RESEND_COOLDOWN_DETAIL)

                expires_at = expiry_iso(
                    now_dt, self._settings.email_verification_ttl_seconds
                )
                if existing is None:
                    conn.execute(
                        """
                        INSERT INTO ticket_email_verifications (
                            ticket_id, email, token_hash, expires_at,
                            created_at, last_sent_at, consumed_at
                        ) VALUES (?, ?, ?, ?, ?, ?, NULL)
                        """,
                        (
                            ticket["id"],
                            ticket["customer_email"],
                            token_hash,
                            expires_at,
                            now,
                            now,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE ticket_email_verifications
                        SET email = ?, token_hash = ?, expires_at = ?,
                            last_sent_at = ?, consumed_at = NULL
                        WHERE ticket_id = ?
                        """,
                        (
                            ticket["customer_email"],
                            token_hash,
                            expires_at,
                            now,
                            ticket["id"],
                        ),
                    )

        self._send_verification_email(
            ticket_id=int(ticket["id"]),
            ticket_no=ticket["ticket_no"],
            recipient=ticket["customer_email"],
            raw_token=raw_token,
        )
        return VERIFICATION_STATUS_SENT

    def _send_verification_email(
        self,
        *,
        ticket_id: int,
        ticket_no: str,
        recipient: str,
        raw_token: str,
    ) -> None:
        if self._mailer is None:
            # EXIT: without a mailer the link cannot be delivered; record a safe failure for resend.
            self._record_verification_event(
                ticket_id,
                EVENT_EMAIL_VERIFICATION_FAILED,
                {"reason": "mailer_unconfigured"},
            )
            return
        public_origin = self._settings.public_origin
        if public_origin is None:
            # EXIT: a missing origin cannot build the link; record a failure instead of failing the ticket.
            self._record_verification_event(
                ticket_id,
                EVENT_EMAIL_VERIFICATION_FAILED,
                {"reason": "public_origin_unconfigured"},
            )
            return

        message = build_verification_mail(
            recipient=recipient,
            ticket_no=ticket_no,
            raw_token=raw_token,
            public_origin=public_origin,
            ttl_seconds=self._settings.email_verification_ttl_seconds,
        )
        try:
            outcome = self._mailer.send(message)
        except Exception as exc:
            # EXIT: an unexpected mailer exception becomes a recorded failure, never a failed submission.
            outcome = DeliveryOutcome(
                status="FAILED",
                error_message=f"{type(exc).__name__}: {exc}",
            )
        if outcome.status == "SENT":
            self._record_verification_event(
                ticket_id,
                EVENT_EMAIL_VERIFICATION_SENT,
                {"mode": self._settings.verification_mail_mode},
            )
            return

        safe_error = redact_secrets(
            outcome.error_message or "Verification mail delivery failed",
            self._secrets,
        ).replace(raw_token, "[REDACTED]")
        self._record_verification_event(
            ticket_id,
            EVENT_EMAIL_VERIFICATION_FAILED,
            {"error_message": safe_error},
        )

    def _record_verification_event(
        self, ticket_id: int, event_type: str, payload: dict[str, Any]
    ) -> None:
        now = _utc_now_iso()
        with closing(open_connection(self._db_path)) as conn:
            with write_transaction(conn):
                conn.execute(
                    """
                    INSERT INTO ticket_events (
                        ticket_id, event_type, actor, payload_json, created_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        ticket_id,
                        event_type,
                        ACTOR_SYSTEM,
                        json.dumps(payload, ensure_ascii=False),
                        now,
                    ),
                )

    def _build_admin_ticket_filter(
        self,
        *,
        status: str | None,
        priority: str | None,
        department_id: str | None,
        analysis_status: str | None,
        q: str | None,
    ) -> tuple[str, list[Any]]:
        conditions: list[str] = []
        params: list[Any] = []
        exact_filters = (
            ("t.status = ?", status.strip() if status else None),
            ("t.ai_priority = ?", priority.strip() if priority else None),
            ("t.department_id = ?", department_id.strip() if department_id else None),
            (
                "t.analysis_status = ?",
                analysis_status.strip().upper() if analysis_status else None,
            ),
        )
        for clause, value in exact_filters:
            if value:
                conditions.append(clause)
                params.append(value)

        if q and q.strip():
            like_term = f"%{_escape_like(q.strip())}%"
            conditions.append(
                "(t.ticket_no LIKE ? ESCAPE '\\' "
                "OR t.customer_name LIKE ? ESCAPE '\\' "
                "OR t.customer_email LIKE ? ESCAPE '\\' "
                "OR t.description LIKE ? ESCAPE '\\')"
            )
            params.extend([like_term, like_term, like_term, like_term])

        where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        return where_sql, params

    def _row_to_admin_summary(self, row: sqlite3.Row) -> AdminTicketSummary:
        return AdminTicketSummary(
            ticket_no=row["ticket_no"],
            customer_name=row["customer_name"],
            customer_email=row["customer_email"],
            description=row["description"],
            submitted_order_id=row["submitted_order_id"],
            effective_order_id=row["effective_order_id"],
            order_source=row["order_source"],
            status=row["status"],
            ai_category=row["ai_category"],
            ai_priority=row["ai_priority"],
            ai_summary=row["ai_summary"],
            analysis_status=row["analysis_status"],
            department_id=row["department_id"],
            department_name=row["department_name"],
            assignee_name=row["assignee_name"],
            notification_status=row["notification_status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_admin_tickets(
        self,
        *,
        status: str | None = None,
        priority: str | None = None,
        department_id: str | None = None,
        analysis_status: str | None = None,
        q: str | None = None,
    ) -> AdminTicketListResponse:
        """Return filtered ticket summaries (newest first) alongside global KPIs."""
        where_sql, params = self._build_admin_ticket_filter(
            status=status,
            priority=priority,
            department_id=department_id,
            analysis_status=analysis_status,
            q=q,
        )

        with closing(open_connection(self._db_path)) as conn:
            kpi_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN status = '待处理' THEN 1 ELSE 0 END) AS pending,
                    SUM(CASE WHEN ai_priority = '高' THEN 1 ELSE 0 END) AS high_priority
                FROM tickets
                """
            ).fetchone()
            runs_kpi_row = conn.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN total_tokens IS NOT NULL THEN total_tokens ELSE 0 END), 0) AS total_tokens,
                    COALESCE(SUM(CASE WHEN estimated_cost_usd IS NOT NULL THEN estimated_cost_usd ELSE 0.0 END), 0.0) AS estimated_cost,
                    SUM(CASE WHEN status != 'PENDING' AND (prompt_tokens IS NULL OR completion_tokens IS NULL OR total_tokens IS NULL) THEN 1 ELSE 0 END) AS unknown_usage_runs,
                    SUM(CASE WHEN status != 'PENDING' AND estimated_cost_usd IS NULL THEN 1 ELSE 0 END) AS unknown_cost_runs
                FROM analysis_runs
                """
            ).fetchone()
            rows = conn.execute(
                f"""
                SELECT t.*, d.name AS department_name
                FROM tickets t
                LEFT JOIN departments d ON d.id = t.department_id
                {where_sql}
                ORDER BY t.created_at DESC, t.id DESC
                """,
                params,
            ).fetchall()

        kpi = AdminKpi(
            total=int(kpi_row["total"] or 0),
            pending=int(kpi_row["pending"] or 0),
            high_priority=int(kpi_row["high_priority"] or 0),
            total_tokens=int(runs_kpi_row["total_tokens"] or 0),
            estimated_cost=round(float(runs_kpi_row["estimated_cost"] or 0.0), 8),
            unknown_usage_runs=int(runs_kpi_row["unknown_usage_runs"] or 0),
            unknown_cost_runs=int(runs_kpi_row["unknown_cost_runs"] or 0),
        )
        items = [self._row_to_admin_summary(row) for row in rows]
        return AdminTicketListResponse(kpi=kpi, items=items)

    def get_admin_ticket(self, ticket_no: str) -> AdminTicketDetail:
        """Return full admin detail including runs, tool calls, attempts, and events."""
        normalized_no = ticket_no.strip()
        with closing(open_connection(self._db_path)) as conn:
            ticket = conn.execute(
                """
                SELECT t.*, d.name AS department_name
                FROM tickets t
                LEFT JOIN departments d ON d.id = t.department_id
                WHERE t.ticket_no = ?
                """,
                (normalized_no,),
            ).fetchone()
            if ticket is None:
                raise NotFoundError("Ticket not found")

            runs_rows = conn.execute(
                """
                SELECT * FROM analysis_runs
                WHERE ticket_id = ?
                ORDER BY run_no ASC
                """,
                (ticket["id"],),
            ).fetchall()

            tool_rows = conn.execute(
                """
                SELECT * FROM tool_calls
                WHERE ticket_id = ?
                ORDER BY run_id ASC, seq_no ASC
                """,
                (ticket["id"],),
            ).fetchall()

            attempts_rows = conn.execute(
                """
                SELECT * FROM notification_attempts
                WHERE ticket_id = ?
                ORDER BY id ASC
                """,
                (ticket["id"],),
            ).fetchall()

            events_rows = conn.execute(
                """
                SELECT * FROM ticket_events
                WHERE ticket_id = ?
                ORDER BY id ASC
                """,
                (ticket["id"],),
            ).fetchall()

        tools_by_run: dict[int, list[ToolCallView]] = {}
        for tr in tool_rows:
            tools_by_run.setdefault(int(tr["run_id"]), []).append(
                ToolCallView(
                    id=int(tr["id"]),
                    seq_no=int(tr["seq_no"]),
                    tool_name=tr["tool_name"],
                    arguments=json.loads(tr["arguments_json"]),
                    result=json.loads(tr["result_json"]),
                    latency_ms=int(tr["latency_ms"]),
                    created_at=tr["created_at"],
                )
            )

        analysis_runs = [
            AnalysisRunView(
                id=int(rr["id"]),
                run_no=int(rr["run_no"]),
                trigger_type=rr["trigger_type"],
                status=rr["status"],
                model_name=rr["model_name"],
                category=rr["category"],
                priority=rr["priority"],
                summary=rr["summary"],
                suggestion=rr["suggestion"],
                error_message=rr["error_message"],
                prompt_tokens=rr["prompt_tokens"],
                completion_tokens=rr["completion_tokens"],
                total_tokens=rr["total_tokens"],
                estimated_cost_usd=rr["estimated_cost_usd"],
                latency_ms=rr["latency_ms"],
                created_at=rr["created_at"],
                tool_calls=tools_by_run.get(int(rr["id"]), []),
            )
            for rr in runs_rows
        ]

        attempts = [
            NotificationAttemptView(
                id=int(ar["id"]),
                event_type=ar["event_type"],
                trigger_type=ar["trigger_type"],
                destination_id=ar["destination_id"],
                payload_text=ar["payload_text"],
                status=ar["status"],
                http_status=ar["http_status"],
                error_message=ar["error_message"],
                latency_ms=int(ar["latency_ms"]),
                created_at=ar["created_at"],
            )
            for ar in attempts_rows
        ]

        events = [
            TicketEventView(
                id=int(er["id"]),
                event_type=er["event_type"],
                actor=er["actor"],
                payload=json.loads(er["payload_json"]),
                created_at=er["created_at"],
            )
            for er in events_rows
        ]

        return AdminTicketDetail(
            ticket_no=ticket["ticket_no"],
            submission_id=ticket["submission_id"],
            customer_name=ticket["customer_name"],
            customer_email=ticket["customer_email"],
            verified_email=ticket["verified_email"],
            email_verified_at=ticket["email_verified_at"],
            description=ticket["description"],
            submitted_order_id=ticket["submitted_order_id"],
            effective_order_id=ticket["effective_order_id"],
            order_source=ticket["order_source"],
            order_candidates=json.loads(ticket["order_candidates_json"]),
            status=ticket["status"],
            ai_category=ticket["ai_category"],
            ai_priority=ticket["ai_priority"],
            ai_summary=ticket["ai_summary"],
            ai_suggestion=ticket["ai_suggestion"],
            analysis_status=ticket["analysis_status"],
            analysis_error=ticket["analysis_error"],
            latest_run_id=ticket["latest_run_id"],
            department_id=ticket["department_id"],
            department_name=ticket["department_name"],
            assignee_name=ticket["assignee_name"],
            assignee_overridden=bool(ticket["assignee_overridden"]),
            notification_status=ticket["notification_status"],
            notification_error=ticket["notification_error"],
            current_notification_attempt_id=attempts[-1].id if attempts else None,
            public_reply=ticket["public_reply"],
            public_reply_at=ticket["public_reply_at"],
            created_at=ticket["created_at"],
            updated_at=ticket["updated_at"],
            analysis_runs=analysis_runs,
            notification_attempts=attempts,
            ticket_events=events,
        )

    def list_departments(self) -> list[DepartmentView]:
        """Return seeded departments and default assignees."""
        with closing(open_connection(self._db_path)) as conn:
            rows = conn.execute(
                "SELECT id, name, default_assignee, ai_category_key FROM departments ORDER BY id ASC"
            ).fetchall()
        return [
            DepartmentView(
                id=row["id"],
                name=row["name"],
                default_assignee=row["default_assignee"],
                ai_category_key=row["ai_category_key"],
            )
            for row in rows
        ]

    def health_check(self) -> HealthResponse:
        """Verify SQLite connectivity and return configured model name without secrets."""
        try:
            with closing(open_connection(self._db_path)) as conn:
                conn.execute("SELECT 1").fetchone()
            return HealthResponse(
                status="ok",
                database="ok",
                model_name=self._settings.model_name,
            )
        except Exception:
            # EXIT: report degraded database health without exposing internal paths or errors.
            return HealthResponse(
                status="degraded",
                database="error",
                model_name=self._settings.model_name,
            )

    def _allocate_ticket_no(self, conn: sqlite3.Connection, now_iso: str) -> str:
        date_part = now_iso[:10].replace("-", "")
        prefix = f"TKT-{date_part}-"
        row = conn.execute(
            "SELECT MAX(ticket_no) AS max_no FROM tickets WHERE ticket_no LIKE ?",
            (f"{prefix}%",),
        ).fetchone()
        max_no = row["max_no"] if row is not None else None
        if max_no is None:
            seq = 1
        else:
            seq = int(str(max_no).rsplit("-", maxsplit=1)[1]) + 1
        return f"{prefix}{seq:04d}"

    def _lookup_department_name(
        self, conn: sqlite3.Connection, department_id: str | None
    ) -> str | None:
        if not department_id:
            return None
        row = conn.execute(
            "SELECT name FROM departments WHERE id = ?", (department_id,)
        ).fetchone()
        return row["name"] if row is not None else None

    def _fail_pending_run_if_needed(
        self, *, ticket_id: int, run_id: int, safe_error: str
    ) -> None:
        now = _utc_now_iso()
        with closing(open_connection(self._db_path)) as conn:
            with write_transaction(conn):
                run_row = conn.execute(
                    "SELECT status FROM analysis_runs WHERE id = ?", (run_id,)
                ).fetchone()
                if run_row is None or run_row["status"] != "PENDING":
                    return
                conn.execute(
                    """
                    UPDATE analysis_runs
                    SET status = 'FAILED', error_message = ?
                    WHERE id = ? AND status = 'PENDING'
                    """,
                    (safe_error, run_id),
                )
                conn.execute(
                    """
                    UPDATE tickets
                    SET analysis_status = 'FAILED',
                        analysis_error = ?,
                        latest_run_id = ?,
                        updated_at = ?
                    WHERE id = ? AND analysis_status = 'PENDING'
                    """,
                    (safe_error, run_id, now, ticket_id),
                )
                conn.execute(
                    """
                    INSERT INTO ticket_events (
                        ticket_id, event_type, actor, payload_json, created_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        ticket_id,
                        EVENT_ANALYSIS_FAILED,
                        ACTOR_SYSTEM,
                        json.dumps(
                            {"run_id": run_id, "error_message": safe_error},
                            ensure_ascii=False,
                        ),
                        now,
                    ),
                )

    def _persist_live_tool_call(
        self,
        *,
        ticket_id: int,
        run_id: int,
        record: ToolCallRecord,
        persisted_seq_nos: set[int],
    ) -> bool:
        if record.seq_no in persisted_seq_nos:
            return False
        now_call = _utc_now_iso()
        with closing(open_connection(self._db_path)) as conn:
            with write_transaction(conn):
                run_row = conn.execute(
                    "SELECT status FROM analysis_runs WHERE id = ?", (run_id,)
                ).fetchone()
                if run_row is None or run_row["status"] != "PENDING":
                    return False
                conn.execute(
                    """
                    INSERT INTO tool_calls (
                        run_id, ticket_id, seq_no, tool_name,
                        arguments_json, result_json, latency_ms, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        ticket_id,
                        record.seq_no,
                        record.tool_name,
                        json.dumps(record.arguments, ensure_ascii=False),
                        json.dumps(record.result, ensure_ascii=False),
                        int(record.latency_ms),
                        now_call,
                    ),
                )
                persisted_seq_nos.add(record.seq_no)
                return True

    def _run_analyzer_with_deadline(
        self, request: AnalysisRequest, timed_out: threading.Event
    ) -> AnalysisOutcome:
        started = time.monotonic()
        executor = ThreadPoolExecutor(max_workers=1)
        try:
            future = executor.submit(self._analyzer.analyze, request)
            try:
                return future.result(timeout=request.deadline_seconds + 1.0)
            except FuturesTimeoutError:
                timed_out.set()
                elapsed_ms = int((time.monotonic() - started) * 1000)
                return AnalysisOutcome(
                    succeeded=False,
                    model_name=self._settings.model_name,
                    error_message=f"Analysis exceeded deadline of {request.deadline_seconds}s",
                    latency_ms=elapsed_ms,
                )
            except Exception as exc:
                # EXIT: unexpected analyzer exceptions become FAILED runs while keeping the ticket.
                elapsed_ms = int((time.monotonic() - started) * 1000)
                return AnalysisOutcome(
                    succeeded=False,
                    model_name=self._settings.model_name,
                    error_message=redact_secrets(str(exc), self._secrets),
                    latency_ms=elapsed_ms,
                )
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

    def _evaluate_and_emit_notification(
        self,
        *,
        ticket_id: int,
        finalized: _FinalizedRunResult,
        on_progress: Callable[[AnalysisProgressEvent], None] | None,
    ) -> None:
        if finalized.claimed_attempt is not None:
            attempt_id, payload_text = finalized.claimed_attempt
            delivery = self._deliver_attempt(ticket_id, attempt_id, payload_text)
            _emit_progress(
                on_progress,
                "notification_evaluated",
                {
                    "notification_status": delivery.status,
                    "attempt_id": attempt_id,
                    "attempted": True,
                    "reason": "high_priority_alert",
                    "http_status": delivery.http_status,
                    "error_message": delivery.error_message,
                    "latency_ms": delivery.latency_ms,
                },
            )
            return

        reason = (
            "priority_not_high"
            if finalized.priority != "高"
            else f"preserved_{finalized.existing_notification_status.lower()}"
        )
        _emit_progress(
            on_progress,
            "notification_evaluated",
            {
                "notification_status": finalized.existing_notification_status,
                "attempt_id": None,
                "attempted": False,
                "reason": reason,
                "http_status": None,
                "error_message": None,
                "latency_ms": None,
            },
        )

    def _emit_post_finalization_events(
        self,
        *,
        ticket_id: int,
        outcome: AnalysisOutcome,
        finalized: _FinalizedRunResult,
        validation_already_emitted: bool,
        on_progress: Callable[[AnalysisProgressEvent], None] | None,
    ) -> None:
        for record in finalized.unrecorded_calls:
            _emit_progress(
                on_progress,
                "tool_called",
                _format_tool_called_payload(record, self._secrets),
            )

        if not finalized.succeeded:
            if not validation_already_emitted and outcome.succeeded:
                safe_issue = finalized.error_message or "Analysis validation failed"
                _emit_progress(
                    on_progress,
                    "validation_completed",
                    {
                        "valid": False,
                        "issues": [safe_issue],
                        "summary": f"校验未通过：{safe_issue}",
                    },
                )
            return

        if not validation_already_emitted:
            _emit_progress(
                on_progress,
                "validation_completed",
                {
                    "valid": True,
                    "issues": [],
                    "category": finalized.category,
                    "priority": finalized.priority,
                    "summary": redact_secrets(finalized.summary or "", self._secrets),
                },
            )
        _emit_progress(
            on_progress,
            "routing_applied",
            {
                "priority": finalized.priority,
                "category": finalized.category,
                "department_id": finalized.department_id,
                "assigned_department": finalized.department_name or "未分配",
                "assigned_owner": finalized.assignee_name or "未分配",
                "assignee_overridden": finalized.assignee_overridden,
            },
        )
        self._evaluate_and_emit_notification(
            ticket_id=ticket_id,
            finalized=finalized,
            on_progress=on_progress,
        )

    def _execute_analysis_and_notify(
        self,
        *,
        request: AnalysisRequest,
        run_id: int,
        trigger_type: str,
        on_progress: Callable[[AnalysisProgressEvent], None] | None = None,
    ) -> _FinalizedRunResult | None:
        persisted_seq_nos: set[int] = set()
        seq_lock = threading.Lock()
        timed_out = threading.Event()
        emitted_validation = False

        def handle_analyzer_progress(progress: AnalysisProgressEvent) -> None:
            nonlocal emitted_validation
            if progress.event == "validation_completed":
                with seq_lock:
                    emitted_validation = True
            _emit_progress(on_progress, progress.event, progress.data)

        def on_tool_call(record: ToolCallRecord) -> None:
            if timed_out.is_set():
                return
            with seq_lock:
                persisted = self._persist_live_tool_call(
                    ticket_id=request.ticket_id,
                    run_id=run_id,
                    record=record,
                    persisted_seq_nos=persisted_seq_nos,
                )
            if persisted:
                payload = _format_tool_called_payload(record, self._secrets)
                _emit_progress(on_progress, "tool_called", payload)

        if on_progress is not None:
            request.on_progress = handle_analyzer_progress
        request.on_tool_call = on_tool_call

        outcome = self._run_analyzer_with_deadline(request, timed_out)
        finalized = self._finalize_analysis_run(
            ticket_id=request.ticket_id,
            run_id=run_id,
            trigger_type=trigger_type,
            outcome=outcome,
            persisted_seq_nos=persisted_seq_nos,
        )
        if finalized is None:
            return None

        with seq_lock:
            validation_already_emitted = emitted_validation
        self._emit_post_finalization_events(
            ticket_id=request.ticket_id,
            outcome=outcome,
            finalized=finalized,
            validation_already_emitted=validation_already_emitted,
            on_progress=on_progress,
        )
        return finalized

    def _persist_unrecorded_tool_calls(
        self,
        conn: sqlite3.Connection,
        *,
        ticket_id: int,
        run_id: int,
        tool_calls: list[ToolCallRecord],
        persisted_seq_nos: set[int],
        now: str,
    ) -> list[ToolCallRecord]:
        newly_persisted: list[ToolCallRecord] = []
        for record in tool_calls:
            if record.seq_no in persisted_seq_nos:
                continue
            conn.execute(
                """
                INSERT INTO tool_calls (
                    run_id, ticket_id, seq_no, tool_name,
                    arguments_json, result_json, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    ticket_id,
                    record.seq_no,
                    record.tool_name,
                    json.dumps(record.arguments, ensure_ascii=False),
                    json.dumps(record.result, ensure_ascii=False),
                    int(record.latency_ms),
                    now,
                ),
            )
            persisted_seq_nos.add(record.seq_no)
            newly_persisted.append(record)
        return newly_persisted

    def _apply_analysis_success(
        self,
        conn: sqlite3.Connection,
        *,
        ticket: sqlite3.Row,
        run_id: int,
        outcome: AnalysisOutcome,
        cost_usd: float | None,
        now: str,
    ) -> tuple[str | None, str | None, str | None, str]:
        summary = (outcome.summary or "").strip()
        suggestion = (outcome.suggestion or "").strip()
        category = str(outcome.category)
        priority = str(outcome.priority)

        conn.execute(
            """
            UPDATE analysis_runs
            SET status = 'SUCCEEDED',
                model_name = ?,
                category = ?,
                priority = ?,
                summary = ?,
                suggestion = ?,
                error_message = NULL,
                prompt_tokens = ?,
                completion_tokens = ?,
                total_tokens = ?,
                estimated_cost_usd = ?,
                latency_ms = ?
            WHERE id = ?
            """,
            (
                outcome.model_name,
                category,
                priority,
                summary,
                suggestion,
                outcome.usage.prompt_tokens,
                outcome.usage.completion_tokens,
                outcome.usage.total_tokens,
                cost_usd,
                outcome.latency_ms,
                run_id,
            ),
        )

        routed_dept_id = CATEGORY_TO_DEPARTMENT[category]
        routed_dept = conn.execute(
            "SELECT id, name, default_assignee FROM departments WHERE id = ?",
            (routed_dept_id,),
        ).fetchone()
        if int(ticket["assignee_overridden"]) == 0 and routed_dept is not None:
            effective_dept_id = routed_dept["id"]
            effective_dept_name = routed_dept["name"]
            effective_assignee = routed_dept["default_assignee"]
        else:
            effective_dept_id = ticket["department_id"]
            effective_dept_name = self._lookup_department_name(conn, effective_dept_id)
            effective_assignee = ticket["assignee_name"]

        conn.execute(
            """
            UPDATE tickets
            SET ai_category = ?,
                ai_priority = ?,
                ai_summary = ?,
                ai_suggestion = ?,
                analysis_status = 'SUCCEEDED',
                analysis_error = NULL,
                latest_run_id = ?,
                department_id = ?,
                assignee_name = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                category,
                priority,
                summary,
                suggestion,
                run_id,
                effective_dept_id,
                effective_assignee,
                now,
                ticket["id"],
            ),
        )
        conn.execute(
            """
            INSERT INTO ticket_events (
                ticket_id, event_type, actor, payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                ticket["id"],
                EVENT_ANALYSIS_SUCCEEDED,
                ACTOR_SYSTEM,
                json.dumps(
                    {
                        "run_id": run_id,
                        "category": category,
                        "priority": priority,
                        "department_id": effective_dept_id,
                    },
                    ensure_ascii=False,
                ),
                now,
            ),
        )
        return effective_dept_id, effective_dept_name, effective_assignee, summary

    def _apply_analysis_failure(
        self,
        conn: sqlite3.Connection,
        *,
        ticket_id: int,
        run_id: int,
        outcome: AnalysisOutcome,
        safe_error: str,
        cost_usd: float | None,
        now: str,
    ) -> None:
        conn.execute(
            """
            UPDATE analysis_runs
            SET status = 'FAILED',
                model_name = ?,
                error_message = ?,
                prompt_tokens = ?,
                completion_tokens = ?,
                total_tokens = ?,
                estimated_cost_usd = ?,
                latency_ms = ?
            WHERE id = ?
            """,
            (
                outcome.model_name,
                safe_error,
                outcome.usage.prompt_tokens,
                outcome.usage.completion_tokens,
                outcome.usage.total_tokens,
                cost_usd,
                outcome.latency_ms,
                run_id,
            ),
        )
        conn.execute(
            """
            UPDATE tickets
            SET analysis_status = 'FAILED',
                analysis_error = ?,
                latest_run_id = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (safe_error, run_id, now, ticket_id),
        )
        conn.execute(
            """
            INSERT INTO ticket_events (
                ticket_id, event_type, actor, payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                ticket_id,
                EVENT_ANALYSIS_FAILED,
                ACTOR_SYSTEM,
                json.dumps(
                    {"run_id": run_id, "error_message": safe_error},
                    ensure_ascii=False,
                ),
                now,
            ),
        )

    def _claim_notification_attempt(
        self,
        conn: sqlite3.Connection,
        *,
        ticket: sqlite3.Row,
        summary: str,
        priority: str,
        department_id: str | None,
        assignee_name: str | None,
        trigger_type: str,
        now: str,
    ) -> tuple[int, str]:
        dept_name = self._lookup_department_name(conn, department_id) or "未分配"
        payload_text = _format_notification_text(
            ticket_no=ticket["ticket_no"],
            summary=summary,
            priority=priority,
            department_name=dept_name,
            assignee_name=assignee_name or "未分配",
        )
        conn.execute(
            """
            UPDATE tickets
            SET notification_status = 'SENDING',
                notification_error = NULL,
                updated_at = ?
            WHERE id = ?
            """,
            (now, ticket["id"]),
        )
        attempt_cursor = conn.execute(
            """
            INSERT INTO notification_attempts (
                ticket_id, event_type, trigger_type, destination_id,
                payload_text, status, created_at
            ) VALUES (?, 'HIGH_PRIORITY_ALERT', ?, ?, ?, 'SENDING', ?)
            """,
            (
                ticket["id"],
                trigger_type,
                self._notifier.destination_id,
                payload_text,
                now,
            ),
        )
        return int(attempt_cursor.lastrowid), payload_text

    def _is_valid_success_outcome(self, outcome: AnalysisOutcome) -> bool:
        if not outcome.succeeded:
            return False
        if outcome.category not in AI_CATEGORIES or outcome.priority not in AI_PRIORITIES:
            return False
        return bool(outcome.summary and outcome.summary.strip()) and bool(
            outcome.suggestion and outcome.suggestion.strip()
        )

    def _finalize_analysis_run(
        self,
        *,
        ticket_id: int,
        run_id: int,
        trigger_type: str,
        outcome: AnalysisOutcome,
        persisted_seq_nos: set[int],
    ) -> _FinalizedRunResult | None:
        now = _utc_now_iso()
        validated_success = self._is_valid_success_outcome(outcome)
        error_msg = (
            "Analyzer returned incomplete or invalid classification output"
            if outcome.succeeded and not validated_success
            else outcome.error_message
        )
        safe_error = redact_secrets(error_msg, self._secrets) if error_msg else None
        cost_usd = estimate_cost_usd(
            outcome.model_name,
            outcome.usage.prompt_tokens,
            outcome.usage.completion_tokens,
        )

        with closing(open_connection(self._db_path)) as conn:
            with write_transaction(conn):
                run_row = conn.execute(
                    "SELECT status FROM analysis_runs WHERE id = ?", (run_id,)
                ).fetchone()
                ticket = conn.execute(
                    "SELECT * FROM tickets WHERE id = ?", (ticket_id,)
                ).fetchone()
                if run_row is None or ticket is None or run_row["status"] != "PENDING":
                    return None

                unrecorded_calls = self._persist_unrecorded_tool_calls(
                    conn,
                    ticket_id=ticket_id,
                    run_id=run_id,
                    tool_calls=outcome.tool_calls,
                    persisted_seq_nos=persisted_seq_nos,
                    now=now,
                )
                if not validated_success:
                    resolved_error = safe_error or "Analysis failed"
                    self._apply_analysis_failure(
                        conn,
                        ticket_id=ticket_id,
                        run_id=run_id,
                        outcome=outcome,
                        safe_error=resolved_error,
                        cost_usd=cost_usd,
                        now=now,
                    )
                    return _FinalizedRunResult(
                        succeeded=False,
                        error_message=resolved_error,
                        unrecorded_calls=tuple(unrecorded_calls),
                    )

                (
                    effective_dept_id,
                    effective_dept_name,
                    effective_assignee,
                    summary,
                ) = self._apply_analysis_success(
                    conn,
                    ticket=ticket,
                    run_id=run_id,
                    outcome=outcome,
                    cost_usd=cost_usd,
                    now=now,
                )
                claimed_attempt: tuple[int, str] | None = None
                if outcome.priority == "高" and ticket["notification_status"] == "NONE":
                    claimed_attempt = self._claim_notification_attempt(
                        conn,
                        ticket=ticket,
                        summary=summary,
                        priority=str(outcome.priority),
                        department_id=effective_dept_id,
                        assignee_name=effective_assignee,
                        trigger_type=trigger_type,
                        now=now,
                    )
                return _FinalizedRunResult(
                    succeeded=True,
                    error_message=None,
                    category=str(outcome.category),
                    priority=str(outcome.priority),
                    summary=summary,
                    department_id=effective_dept_id,
                    department_name=effective_dept_name,
                    assignee_name=effective_assignee,
                    assignee_overridden=bool(ticket["assignee_overridden"]),
                    existing_notification_status=ticket["notification_status"],
                    claimed_attempt=claimed_attempt,
                    unrecorded_calls=tuple(unrecorded_calls),
                )

    def _deliver_attempt(
        self, ticket_id: int, attempt_id: int, payload_text: str
    ) -> _DeliveryResult:
        try:
            delivery = self._notifier.send_text(payload_text)
            if delivery.status not in ("SENT", "FAILED", "UNKNOWN"):
                delivery = DeliveryOutcome(
                    status="UNKNOWN",
                    http_status=delivery.http_status,
                    error_message=f"Unsupported delivery status: {delivery.status}",
                    latency_ms=delivery.latency_ms,
                )
        except Exception as exc:
            # EXIT: unexpected notifier exception marks attempt UNKNOWN without crashing.
            delivery = DeliveryOutcome(
                status="UNKNOWN",
                http_status=None,
                error_message=redact_secrets(str(exc), self._secrets),
                latency_ms=0,
            )

        safe_error = (
            redact_secrets(delivery.error_message, self._secrets)
            if delivery.error_message
            else None
        )
        now = _utc_now_iso()
        event_type = {
            "SENT": EVENT_NOTIFICATION_SENT,
            "FAILED": EVENT_NOTIFICATION_FAILED,
            "UNKNOWN": EVENT_NOTIFICATION_UNKNOWN,
        }[delivery.status]

        with closing(open_connection(self._db_path)) as conn:
            with write_transaction(conn):
                attempt = conn.execute(
                    "SELECT status, destination_id FROM notification_attempts WHERE id = ? AND ticket_id = ?",
                    (attempt_id, ticket_id),
                ).fetchone()
                if attempt is None or attempt["status"] != "SENDING":
                    return _DeliveryResult(
                        status=attempt["status"] if attempt is not None else delivery.status,
                        http_status=delivery.http_status,
                        error_message=safe_error,
                        latency_ms=int(delivery.latency_ms),
                    )

                conn.execute(
                    """
                    UPDATE notification_attempts
                    SET status = ?,
                        http_status = ?,
                        error_message = ?,
                        latency_ms = ?
                    WHERE id = ? AND status = 'SENDING'
                    """,
                    (
                        delivery.status,
                        delivery.http_status,
                        safe_error,
                        int(delivery.latency_ms),
                        attempt_id,
                    ),
                )
                conn.execute(
                    """
                    UPDATE tickets
                    SET notification_status = ?,
                        notification_error = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (delivery.status, safe_error, now, ticket_id),
                )
                conn.execute(
                    """
                    INSERT INTO ticket_events (
                        ticket_id, event_type, actor, payload_json, created_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        ticket_id,
                        event_type,
                        ACTOR_SYSTEM,
                        json.dumps(
                            {
                                "attempt_id": attempt_id,
                                "status": delivery.status,
                                "http_status": delivery.http_status,
                                "destination_id": attempt["destination_id"],
                            },
                            ensure_ascii=False,
                        ),
                        now,
                    ),
                )
        return _DeliveryResult(
            status=delivery.status,
            http_status=delivery.http_status,
            error_message=safe_error,
            latency_ms=int(delivery.latency_ms),
        )
