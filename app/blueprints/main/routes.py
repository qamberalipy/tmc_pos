from flask import flash, redirect, render_template, jsonify, request, session, url_for
from datetime import datetime, timezone
from collections import defaultdict
import time
from app.blueprints.main import main_bp
from app.blueprints.main.services import create_user, get_user_by_email
from werkzeug.security import check_password_hash
from app.decorators import login_required
from app.security_audit import log_security_event
import git
import secrets

_LOGIN_FAILURES = defaultdict(list)
_LOGIN_WINDOW_SEC = 60
_LOGIN_MAX_FAILURES = 5


def _client_ip():
    forwarded = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    return forwarded or request.remote_addr or "unknown"


def _is_login_rate_limited(ip):
    now = time.time()
    recent = [ts for ts in _LOGIN_FAILURES[ip] if now - ts < _LOGIN_WINDOW_SEC]
    _LOGIN_FAILURES[ip] = recent
    return len(recent) >= _LOGIN_MAX_FAILURES


def _record_login_failure(ip):
    now = time.time()
    _LOGIN_FAILURES[ip] = [ts for ts in _LOGIN_FAILURES[ip] if now - ts < _LOGIN_WINDOW_SEC]
    _LOGIN_FAILURES[ip].append(now)

@main_bp.route('/')
def home():
    return render_template('login.html')

@main_bp.route('/dashboard')
@login_required
def dashboard():
    try:
        return render_template('base.html')
    except Exception as e:
        return redirect(url_for('main.error_page'))

@main_bp.route('/error', methods=['GET'])
def error_page():
    return render_template('error_page.html')

@main_bp.route('/create_user', methods=['POST'])
def create_user_route():
    data = request.get_json()

    name = data.get('name')
    email = data.get('email')
    password = data.get('password')

    if not name or not email or not password:
        return jsonify({'error': 'Missing required fields'}), 400

    result = create_user(name, email, password)

    if 'error' in result:
        return jsonify(result), 400

    return jsonify(result), 201

@main_bp.route('/login', methods=['GET', 'POST'])
def login():
    try:
        if request.method == 'POST':
            ip = _client_ip()
            if _is_login_rate_limited(ip):
                log_security_event("login_rate_limited", {"ip": ip})
                flash('Too many login attempts. Please wait a minute and try again.', 'error')
                return render_template('login.html'), 429

            email = request.form.get('email')
            password = request.form.get('password')

            if not email or not password:
                flash('Email and password are required.', 'error')
                return redirect(url_for('main.login'))

            user = get_user_by_email(email=email)

            if not user or not user.get('is_active', False):
                _record_login_failure(ip)
                log_security_event("login_failed", {"email": email, "reason": "invalid_or_inactive"})
                flash('Invalid email or password.', 'error')
                return redirect(url_for('main.login'))

            # Check password
            if check_password_hash(user.get('password'), password):
                _LOGIN_FAILURES.pop(ip, None)
                # Set Session
                session.permanent = False
                session['user_id'] = user.get('id')
                session['user_name'] = user.get('name')
                session['user_email'] = user.get('email')
                session['user_role'] = user.get('role')
                session['role_id'] = user.get('role_id')
                session['branch_id'] = user.get('branch_id')
                session['doctor_signature'] = user.get('doctor_signature')
                session['login_at'] = datetime.now(timezone.utc).isoformat()
                session['had_active_shift'] = False
                session['session_nonce'] = secrets.token_hex(16)
                session['just_logged_in'] = True
                print("User Signature:", session['doctor_signature'])
                
                # --- NEW LOGIC: Check Doctor Signature ---
                if user.get('role') == 'doctor' and not user.get('has_signature'):
                    flash('Please complete your profile by adding your digital signature.', 'warning')
                    return redirect(url_for('users.profile'))
                # -----------------------------------------

                flash('Login successful!', 'success')
                
                # ==========================================
                # NEW SAFE ROLE-BASED REDIRECTION
                # ==========================================
                role = user.get('role')
                
                # Map roles to their specific starting pages
                role_landing_pages = {
                    'admin': 'admin.view_admin_dashboard',
                    'staff': 'admin.view_staff_dashboard',
                    'doctor': 'reports.view_doctor_portal',
                    'techician': 'booking.view_technician_drive' # Matched your spelling from menu.py
                }
                
                # Get the target route. If the role somehow isn't in the list, 
                # fallback safely to the main dashboard.
                target_endpoint = role_landing_pages.get(role, 'main.dashboard')
                
                return redirect(url_for(target_endpoint))
                # ==========================================

            else:
                _record_login_failure(ip)
                log_security_event("login_failed", {"email": email, "reason": "bad_password"})
                flash('Invalid email or password.', 'error')
                return redirect(url_for('main.login'))

        return render_template('login.html')
    except Exception as e:
        print(f"Error in login: {str(e)}")
        # In production, log this properly
        flash('An error occurred during login.', 'error')
        return redirect(url_for('main.login'))

@main_bp.route('/logout')
def logout():
    try:
        session.clear()
        flash('You have been logged out successfully.', 'success')
        return redirect(url_for('main.login'))  # redirect to login page
    except Exception as e:
        print(f"Error in logout: {str(e)}")
        return redirect(url_for('main.error_page'))