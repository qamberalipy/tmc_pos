import hmac
import secrets
from flask import abort, jsonify, request, session
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from app.security_audit import log_security_event


class CSRFProtect:
    """Lightweight session-bound CSRF protection compatible with Flask 3.1+."""

    @staticmethod
    def generate_csrf():
        token = session.get("_csrf_token")
        if not token:
            token = secrets.token_hex(32)
            session["_csrf_token"] = token
        return token

    def init_app(self, app):
        app.jinja_env.globals["csrf_token"] = self.generate_csrf

        @app.before_request
        def _verify_csrf():
            if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
                return
            if request.path == "/admin/api/attendance/device-push":
                return
            expected = session.get("_csrf_token")
            submitted = (
                request.headers.get("X-CSRFToken")
                or request.headers.get("X-CSRF-Token")
                or request.form.get("csrf_token")
            )
            if not expected or not submitted or not hmac.compare_digest(str(expected), str(submitted)):
                log_security_event("csrf_failed")
                is_api = (
                    request.path.startswith("/api")
                    or "/api/" in request.path
                    or request.is_json
                    or request.headers.get("X-Requested-With") == "XMLHttpRequest"
                    or "application/json" in request.headers.get("Accept", "")
                )
                if is_api:
                    return jsonify({"error": "csrf_failed", "message": "Invalid or missing CSRF token."}), 400
                abort(400, description="Invalid or missing CSRF token.")


# Initialize extension instances (but not bind to app yet)
db = SQLAlchemy()
migrate = Migrate()
csrf = CSRFProtect()
