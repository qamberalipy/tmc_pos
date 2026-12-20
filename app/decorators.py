from functools import wraps
from flask import session, redirect, url_for, flash, request, jsonify
from app.security_audit import log_security_event


def _is_api_request():
    return (
        request.path.startswith('/api')
        or '/api/' in request.path
        or request.is_json
        or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        or 'application/json' in request.headers.get('Accept', '')
    )


def require_authenticated_blueprint():
    """Blueprint-level before_request guard: require an active session on all non-static routes."""
    if request.endpoint and request.endpoint.endswith('.static'):
        return None
    if 'user_id' not in session:
        if _is_api_request() or request.method != 'GET':
            return jsonify({"error": "authentication_required", "message": "Please sign in."}), 401
        flash('Please log in to access this page.', 'warning')
        return redirect(url_for('main.login'))
    return None


def login_required(f):
    """Require user to be logged in to access a route."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            if _is_api_request():
                return jsonify({"error": "authentication_required", "message": "Please sign in."}), 401
            flash('Please log in to access this page.', 'warning')
            return redirect(url_for('main.login'))
        return f(*args, **kwargs)
    return decorated_function


def role_required(*roles):
    """Require a specific role to access a route."""
    def wrapper(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if 'user_id' not in session:
                if _is_api_request():
                    return jsonify({"error": "authentication_required", "message": "Please sign in."}), 401
                flash('Please log in to access this page.', 'warning')
                return redirect(url_for('main.login'))

            if session.get('user_role') not in roles:
                log_security_event("role_denied", {"required_roles": list(roles), "endpoint": request.endpoint})
                if _is_api_request():
                    return jsonify({"error": "forbidden", "message": "You do not have permission to perform this action."}), 403
                flash('You do not have permission to access this page.', 'danger')
                return jsonify({"error": "forbidden", "message": "You do not have permission to access this page."}), 403
            return f(*args, **kwargs)
        return decorated_function
    return wrapper

