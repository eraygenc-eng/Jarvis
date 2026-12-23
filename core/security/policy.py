"""One implementation of the existing permission policy for all workflows."""
from core.flight.policy import (
    SENSITIVE_ACTION_KEYWORDS,
    TOOL_PERMISSIONS,
    SecurityAction,
    SecurityDecision,
    ToolPermission,
    check_browser_evaluate_safety,
    check_desktop_action_safety,
    check_url_safety,
    contains_sensitive_action,
    evaluate_tool_call,
)

__all__ = [
    "SENSITIVE_ACTION_KEYWORDS", "TOOL_PERMISSIONS", "SecurityAction",
    "SecurityDecision", "ToolPermission", "check_browser_evaluate_safety",
    "check_desktop_action_safety", "check_url_safety", "contains_sensitive_action",
    "evaluate_tool_call",
]
