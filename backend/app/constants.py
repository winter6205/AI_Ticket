"""Shared domain constants, routing tables, and audit identifiers."""

TICKET_STATUSES = ("待处理", "处理中", "已解决")
AI_CATEGORIES = ("技术问题", "支付与退款", "其他")
AI_PRIORITIES = ("高", "中", "低")
ANALYSIS_STATUSES = ("PENDING", "SUCCEEDED", "FAILED")
NOTIFICATION_STATUSES = ("NONE", "SENDING", "SENT", "FAILED", "UNKNOWN")
ORDER_SOURCES = ("NONE", "FIELD", "BODY", "CONFIRMED", "AMBIGUOUS")

CATEGORY_TO_DEPARTMENT = {
    "技术问题": "tech",
    "支付与退款": "after_sales",
    "其他": "support",
}

DEPARTMENT_SEEDS = [
    ("tech", "技术组", "陈工", "技术问题"),
    ("after_sales", "售后组", "林悦", "支付与退款"),
    ("support", "客服组", "周明", "其他"),
]

PUBLIC_TICKET_FIELDS = (
    "ticket_no",
    "customer_name",
    "description",
    "order_id",
    "status",
    "public_reply",
    "created_at",
    "updated_at",
)

ACTOR_SYSTEM = "system"
ACTOR_ADMIN = "demo_admin"

TRIGGER_AUTO = "AUTO"
TRIGGER_MANUAL = "MANUAL"

EVENT_TICKET_CREATED = "TICKET_CREATED"
EVENT_ANALYSIS_SUCCEEDED = "ANALYSIS_SUCCEEDED"
EVENT_ANALYSIS_FAILED = "ANALYSIS_FAILED"
EVENT_STATUS_CHANGED = "STATUS_CHANGED"
EVENT_ASSIGNEE_CHANGED = "ASSIGNEE_CHANGED"
EVENT_PUBLIC_REPLY_UPDATED = "PUBLIC_REPLY_UPDATED"
EVENT_NOTIFICATION_SENT = "NOTIFICATION_SENT"
EVENT_NOTIFICATION_FAILED = "NOTIFICATION_FAILED"
EVENT_NOTIFICATION_UNKNOWN = "NOTIFICATION_UNKNOWN"
