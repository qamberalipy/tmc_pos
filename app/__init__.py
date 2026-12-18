from flask import Flask, session, request, jsonify, redirect, url_for, flash, render_template
from app.config import Config
from app.extensions import db, migrate, csrf
from app.blueprints.main import main_bp
from app.blueprints.admin import admin_bp
from app.blueprints.users import users_bp
from app.blueprints.booking import booking_bp
from app.blueprints.registrations import registrations_bp
from app.blueprints.transactions import transaction_bp
from app.blueprints.reports import reports_bp
from app.blueprints.uploads import uploads_bp
from app.blueprints.inventory import inventory_bp
from app.menu import MENU
def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)
    app.register_blueprint(main_bp)
    app.register_blueprint(admin_bp, url_prefix='/admin')
    app.register_blueprint(users_bp, url_prefix='/users')
    app.register_blueprint(registrations_bp, url_prefix='/registrations')
    app.register_blueprint(booking_bp, url_prefix='/booking')
    app.register_blueprint(transaction_bp, url_prefix='/transactions')
    app.register_blueprint(reports_bp, url_prefix='/reports')
    app.register_blueprint(uploads_bp, url_prefix='/uploads')
    app.register_blueprint(inventory_bp, url_prefix='/inventory')
    # Import all models so Flask-Migrate can detect them
    with app.app_context():
        from app import models
    @app.context_processor
    def inject_user_data():
        role = session.get('user_role')
        menu=MENU.get(role, MENU['default'])
        return {
            'session_user_id': session.get('user_id'),
            'session_user_email': session.get('user_email'),
            'session_user_role': session.get('user_role'),
            'session_role_id': session.get('role_id'),
            'session_user_name': session.get('user_name'),
            'session_doctor_signature': session.get('doctor_signature'),
            'session_nonce': session.get('session_nonce', ''),
            'session_just_logged_in': bool(session.pop('just_logged_in', False)),
            'menu': menu
        }

    @app.before_request
    def enforce_active_shift():
        if 'user_id' not in session:
            return
        EXEMPT = {'main.login', 'main.logout',
                  'users.api_start_shift', 'users.api_end_shift', 'users.api_shift_status'}
        if request.endpoint in {'main.login', 'main.logout'} or (request.endpoint and request.endpoint.endswith('.static')):
            return

        from app.utils.force_logout import is_session_invalidated
        is_api = (
            request.path.startswith('/api')
            or request.is_json
            or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
            or 'application/json' in request.headers.get('Accept', '')
        )
        invalidated, inv_msg = is_session_invalidated(session.get('user_id'), session.get('login_at'))
        if invalidated:
            saved_csrf = session.get('_csrf_token')
            session.clear()
            if saved_csrf:
                session['_csrf_token'] = saved_csrf
            if is_api:
                return jsonify({"error": "forced_logout", "message": inv_msg}), 401
            flash(inv_msg, 'error')
            return redirect(url_for('main.login'))

        if request.endpoint in EXEMPT:
            return
        # Role-based exclusion: fire for Staff and Technician portal roles
        if session.get('user_role') not in ('staff', 'techician'):
            return
        # Never serve the shift gate on admin-only routes; let admin_bp reject with 403.
        if request.blueprint == 'admin' and request.endpoint not in {
            'admin.view_staff_dashboard',
            'admin.staff_dashboard_summary',
            'admin.get_all_branches_list',
            'admin.get_all_roles',
            'admin.get_all_departments',
        }:
            return
        from app.shift_guard import get_active_shift
        from datetime import datetime, timezone
        shift = get_active_shift(session['user_id'])
        if shift:
            session['had_active_shift'] = True
            return

        # No active shift: force full re-login if this session already had a shift
        # (ended or 15h auto-closed) or if login_at is missing / older than 10 minutes.
        is_stale = bool(session.get('had_active_shift'))
        if not is_stale:
            login_at_raw = session.get('login_at')
            if not login_at_raw:
                is_stale = True
            else:
                try:
                    login_dt = datetime.fromisoformat(str(login_at_raw))
                    if login_dt.tzinfo is None:
                        login_dt = login_dt.replace(tzinfo=timezone.utc)
                    if (datetime.now(timezone.utc) - login_dt).total_seconds() > 600:
                        is_stale = True
                except Exception:
                    is_stale = True

        is_api = (
            request.path.startswith('/api')
            or request.is_json
            or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
            or 'application/json' in request.headers.get('Accept', '')
        )
        if is_stale:
            saved_csrf = session.get('_csrf_token')
            session.clear()
            if saved_csrf:
                session['_csrf_token'] = saved_csrf
            if is_api:
                return jsonify({"error": "session_expired", "message": "Session expired. Please sign in again."}), 401
            return redirect(url_for('main.login'))

        if is_api:
            return jsonify({"error": "shift_required", "message": "Please start your shift"}), 403
        return render_template('shift_gate.html'), 200

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
        response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
        response.headers.setdefault('Permissions-Policy', 'geolocation=(), microphone=()')
        if request.is_secure:
            response.headers.setdefault(
                'Strict-Transport-Security',
                'max-age=31536000; includeSubDomains',
            )
        return response

    try:
        from app.utils.scheduled_emails import start_email_scheduler
        start_email_scheduler(app)
    except Exception as sched_err:
        print("Email scheduler startup skipped:", sched_err)

    return app
