import json
import logging
import os
from datetime import datetime, timezone
from flask import has_request_context, request, session

_security_logger = logging.getLogger("tmc.security")


def _audit_log_path():
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    instance_dir = os.path.join(project_root, "instance")
    os.makedirs(instance_dir, exist_ok=True)
    return os.path.join(instance_dir, "security_audit.log")


def log_security_event(event_type, details=None):
    """Record a structured JSON security event to instance/security_audit.log."""
    try:
        record = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "event": str(event_type),
            "details": details or {},
        }
        if has_request_context():
            forwarded = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            record["ip"] = forwarded or request.remote_addr
            record["path"] = request.path
            record["method"] = request.method
            record["user_id"] = session.get("user_id")
            record["user_role"] = session.get("user_role")

        line = json.dumps(record, default=str)
        _security_logger.warning(line)
        with open(_audit_log_path(), "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        # Never allow audit logging I/O issues to break request handling.
        pass
