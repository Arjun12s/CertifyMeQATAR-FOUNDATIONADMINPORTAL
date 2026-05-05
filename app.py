from flask import Flask, request, jsonify, session, render_template, redirect, url_for
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, timedelta
import secrets
import re
import os

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'qatar-foundation-secret-2025')
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///qatar_foundation.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=30)

db = SQLAlchemy(app)

# ===================== MODELS =====================

class Admin(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(200), nullable=False)
    email = db.Column(db.String(200), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    opportunities = db.relationship('Opportunity', backref='admin', lazy=True, cascade='all, delete-orphan')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def to_dict(self):
        return {'id': self.id, 'full_name': self.full_name, 'email': self.email}


class PasswordResetToken(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey('admin.id'), nullable=False)
    token = db.Column(db.String(128), unique=True, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    used = db.Column(db.Boolean, default=False)

    @property
    def is_expired(self):
        return datetime.utcnow() > self.expires_at


class Opportunity(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey('admin.id'), nullable=False)
    name = db.Column(db.String(300), nullable=False)
    duration = db.Column(db.String(100), nullable=False)
    start_date = db.Column(db.String(50), nullable=False)
    description = db.Column(db.Text, nullable=False)
    skills = db.Column(db.Text, nullable=False)          # comma-separated
    category = db.Column(db.String(100), nullable=False)
    future_opportunities = db.Column(db.Text, nullable=False)
    max_applicants = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'duration': self.duration,
            'start_date': self.start_date,
            'description': self.description,
            'skills': [s.strip() for s in self.skills.split(',') if s.strip()],
            'category': self.category,
            'future_opportunities': self.future_opportunities,
            'max_applicants': self.max_applicants,
            'created_at': self.created_at.isoformat()
        }


# ===================== HELPERS =====================

def is_valid_email(email):
    return bool(re.match(r'^[^\s@]+@[^\s@]+\.[^\s@]+$', email))

def current_admin_id():
    return session.get('admin_id')

def login_required_api(f):
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_admin_id():
            return jsonify({'error': 'Unauthorized'}), 401
        return f(*args, **kwargs)
    return decorated


# ===================== ROUTES =====================
@app.route('/')
def index():
   return app.send_static_file('admin.html')


# ----- AUTH -----

@app.route('/api/signup', methods=['POST'])
def signup():
    data = request.get_json()
    full_name = (data.get('full_name') or '').strip()
    email = (data.get('email') or '').strip().lower()
    password = data.get('password') or ''
    confirm_password = data.get('confirm_password') or ''

    if not full_name:
        return jsonify({'error': 'Full name is required'}), 400
    if not email or not is_valid_email(email):
        return jsonify({'error': 'Valid email is required'}), 400
    if len(password) < 8:
        return jsonify({'error': 'Password must be at least 8 characters'}), 400
    if password != confirm_password:
        return jsonify({'error': 'Passwords do not match'}), 400

    if Admin.query.filter_by(email=email).first():
        return jsonify({'error': 'An account with this email already exists'}), 409

    admin = Admin(full_name=full_name, email=email)
    admin.set_password(password)
    db.session.add(admin)
    db.session.commit()

    return jsonify({'message': 'Account created successfully'}), 201


@app.route('/api/login', methods=['POST'])
def login():
    data = request.get_json()
    email = (data.get('email') or '').strip().lower()
    password = data.get('password') or ''
    remember_me = data.get('remember_me', False)

    if not email or not password:
        return jsonify({'error': 'Invalid email or password'}), 401

    admin = Admin.query.filter_by(email=email).first()
    if not admin or not admin.check_password(password):
        return jsonify({'error': 'Invalid email or password'}), 401

    session.permanent = bool(remember_me)
    session['admin_id'] = admin.id

    return jsonify({'message': 'Login successful', 'admin': admin.to_dict()}), 200


@app.route('/api/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({'message': 'Logged out successfully'}), 200


@app.route('/api/forgot-password', methods=['POST'])
def forgot_password():
    data = request.get_json()
    email = (data.get('email') or '').strip().lower()

    # Always return the same message to protect privacy
    response = jsonify({'message': 'If this email is registered, a reset link has been sent.'})

    if not email or not is_valid_email(email):
        return response, 200

    admin = Admin.query.filter_by(email=email).first()
    if admin:
        # Invalidate old tokens
        PasswordResetToken.query.filter_by(admin_id=admin.id, used=False).delete()
        token = secrets.token_urlsafe(48)
        reset_token = PasswordResetToken(
            admin_id=admin.id,
            token=token,
            expires_at=datetime.utcnow() + timedelta(hours=1)
        )
        db.session.add(reset_token)
        db.session.commit()
        # Log the reset link internally (no actual email)
        reset_url = f"http://localhost:5000/reset-password/{token}"
        app.logger.info(f"[PASSWORD RESET] Email: {email} | Link: {reset_url}")
        print(f"\n[PASSWORD RESET LINK] {reset_url}\n")

    return response, 200


@app.route('/api/reset-password/<token>', methods=['GET'])
def verify_reset_token(token):
    reset = PasswordResetToken.query.filter_by(token=token, used=False).first()
    if not reset or reset.is_expired:
        return jsonify({'error': 'This reset link has expired or is invalid'}), 400
    return jsonify({'message': 'Token is valid'}), 200


@app.route('/api/reset-password/<token>', methods=['POST'])
def reset_password(token):
    reset = PasswordResetToken.query.filter_by(token=token, used=False).first()
    if not reset or reset.is_expired:
        return jsonify({'error': 'This reset link has expired or is invalid'}), 400

    data = request.get_json()
    password = data.get('password') or ''
    if len(password) < 8:
        return jsonify({'error': 'Password must be at least 8 characters'}), 400

    admin = Admin.query.get(reset.admin_id)
    admin.set_password(password)
    reset.used = True
    db.session.commit()

    return jsonify({'message': 'Password reset successfully'}), 200


@app.route('/api/me', methods=['GET'])
@login_required_api
def me():
    admin = Admin.query.get(current_admin_id())
    return jsonify(admin.to_dict()), 200


# ----- OPPORTUNITIES -----

@app.route('/api/opportunities', methods=['GET'])
@login_required_api
def get_opportunities():
    admin_id = current_admin_id()
    opps = Opportunity.query.filter_by(admin_id=admin_id).order_by(Opportunity.created_at.desc()).all()
    return jsonify([o.to_dict() for o in opps]), 200


@app.route('/api/opportunities', methods=['POST'])
@login_required_api
def create_opportunity():
    data = request.get_json()
    admin_id = current_admin_id()

    name = (data.get('name') or '').strip()
    duration = (data.get('duration') or '').strip()
    start_date = (data.get('start_date') or '').strip()
    description = (data.get('description') or '').strip()
    skills_raw = (data.get('skills') or '').strip()
    category = (data.get('category') or '').strip()
    future_opportunities = (data.get('future_opportunities') or '').strip()
    max_applicants = data.get('max_applicants')

    if not all([name, duration, start_date, description, skills_raw, category, future_opportunities]):
        return jsonify({'error': 'All required fields must be filled'}), 400

    opp = Opportunity(
        admin_id=admin_id,
        name=name,
        duration=duration,
        start_date=start_date,
        description=description,
        skills=skills_raw,
        category=category,
        future_opportunities=future_opportunities,
        max_applicants=int(max_applicants) if max_applicants else None
    )
    db.session.add(opp)
    db.session.commit()

    return jsonify(opp.to_dict()), 201


@app.route('/api/opportunities/<int:opp_id>', methods=['GET'])
@login_required_api
def get_opportunity(opp_id):
    opp = Opportunity.query.filter_by(id=opp_id, admin_id=current_admin_id()).first()
    if not opp:
        return jsonify({'error': 'Opportunity not found'}), 404
    return jsonify(opp.to_dict()), 200


@app.route('/api/opportunities/<int:opp_id>', methods=['PUT'])
@login_required_api
def update_opportunity(opp_id):
    opp = Opportunity.query.filter_by(id=opp_id, admin_id=current_admin_id()).first()
    if not opp:
        return jsonify({'error': 'Opportunity not found'}), 404

    data = request.get_json()
    name = (data.get('name') or '').strip()
    duration = (data.get('duration') or '').strip()
    start_date = (data.get('start_date') or '').strip()
    description = (data.get('description') or '').strip()
    skills_raw = (data.get('skills') or '').strip()
    category = (data.get('category') or '').strip()
    future_opportunities = (data.get('future_opportunities') or '').strip()
    max_applicants = data.get('max_applicants')

    if not all([name, duration, start_date, description, skills_raw, category, future_opportunities]):
        return jsonify({'error': 'All required fields must be filled'}), 400

    opp.name = name
    opp.duration = duration
    opp.start_date = start_date
    opp.description = description
    opp.skills = skills_raw
    opp.category = category
    opp.future_opportunities = future_opportunities
    opp.max_applicants = int(max_applicants) if max_applicants else None
    db.session.commit()

    return jsonify(opp.to_dict()), 200


@app.route('/api/opportunities/<int:opp_id>', methods=['DELETE'])
@login_required_api
def delete_opportunity(opp_id):
    opp = Opportunity.query.filter_by(id=opp_id, admin_id=current_admin_id()).first()
    if not opp:
        return jsonify({'error': 'Opportunity not found'}), 404

    db.session.delete(opp)
    db.session.commit()
    return jsonify({'message': 'Opportunity deleted successfully'}), 200


# ===================== INIT =====================

with app.app_context():
    db.create_all()

if __name__ == '__main__':
    app.run(debug=True, port=5000)