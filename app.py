# app.py
import os, time
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, login_user, logout_user, login_required, current_user, UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from sqlalchemy import or_, func
from flask import jsonify

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__)
import os
# ...
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-change')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///' + os.path.join(BASE_DIR, 'app.db'))

# existing upload folder
app.config['UPLOAD_FOLDER'] = os.path.join(BASE_DIR, 'uploads')

# NEW: profile picture folder
app.config['PROFILE_PICS'] = os.path.join(BASE_DIR, 'profile_pics')

# make sure folders exist
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
os.makedirs(app.config['PROFILE_PICS'], exist_ok=True)

db = SQLAlchemy(app)
login = LoginManager(app)
login.login_view = 'login'

# ----- Models -----
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120))
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(200))
    role = db.Column(db.String(20))  # 'patient' or 'doctor'

    # NEW profile fields
    phone = db.Column(db.String(30), nullable=True)
    gender = db.Column(db.String(20), nullable=True)
    dob = db.Column(db.String(20), nullable=True)        # store as string for simplicity (YYYY-MM-DD)
    address = db.Column(db.Text, nullable=True)
    profile_pic = db.Column(db.String(300), nullable=True)

    records = db.relationship('Record', backref='patient', lazy=True)

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)
    def check_password(self, pw):
        return check_password_hash(self.password_hash, pw)

class Record(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    title = db.Column(db.String(200))
    filename = db.Column(db.String(300))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class AccessRequest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    patient_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    status = db.Column(db.String(20), default='pending')  # pending / approved / denied

@login.user_loader
def load_user(id):
    return User.query.get(int(id))

# ----- Routes -----
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/register', methods=['GET','POST'])
def register():
    if request.method == 'POST':
        name = request.form.get('name','').strip()
        email = request.form.get('email','').strip().lower()
        pw = request.form.get('password','')
        role = request.form.get('role','patient')
        if not email or not pw:
            flash('Email and password required')
            return redirect(url_for('register'))
        if User.query.filter_by(email=email).first():
            flash('Email already registered')
            return redirect(url_for('register'))
        u = User(name=name, email=email, role=role)
        u.set_password(pw)
        db.session.add(u)
        db.session.commit()
        flash('Registered. Please login.')
        return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/login', methods=['GET','POST'])
def login():
    if request.method=='POST':
        email = request.form.get('email','').strip().lower()
        pw = request.form.get('password','')
        u = User.query.filter_by(email=email).first()
        if u and u.check_password(pw):
            login_user(u)
            return redirect(url_for('dashboard'))
        flash('Invalid credentials')
        return redirect(url_for('login'))
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))

@app.route('/dashboard')
@login_required
def dashboard():
    if current_user.role == 'patient':
        records = Record.query.filter_by(patient_id=current_user.id).order_by(Record.created_at.desc()).all()
        requests = AccessRequest.query.filter_by(patient_id=current_user.id).all()
        return render_template('patient_dashboard.html', records=records, requests=requests)
    else:
        pending = AccessRequest.query.filter_by(doctor_id=current_user.id, status='pending').all()
        approved = AccessRequest.query.filter_by(doctor_id=current_user.id, status='approved').all()
        return render_template('doctor_dashboard.html', pending=pending, approved=approved)

@app.route('/profile', methods=['GET','POST'])
@login_required
def profile():
    # Only patients should edit patient profile here — doctors can have a separate profile page if you want
    if request.method == 'POST':
        # Update profile fields
        current_user.name = request.form.get('name','').strip()
        current_user.phone = request.form.get('phone','').strip()
        current_user.gender = request.form.get('gender','').strip()
        current_user.dob = request.form.get('dob','').strip()
        current_user.address = request.form.get('address','').strip()

        # Handle profile picture upload
        f = request.files.get('profile_pic')
        if f and f.filename:
            safe = secure_filename(f.filename)
            saved_name = f"user_{current_user.id}_{int(time.time())}_{safe}"
            dest = os.path.join(app.config['PROFILE_PICS'], saved_name)
            f.save(dest)
            current_user.profile_pic = saved_name

        db.session.commit()
        flash('Profile updated.')
        return redirect(url_for('profile'))

    return render_template('profile.html')

@app.route('/profile_pics/<filename>')
@login_required
def profile_pic(filename):
    return send_from_directory(app.config['PROFILE_PICS'], filename)

# Upload (patient only)
@app.route('/upload', methods=['GET','POST'])
@login_required
def upload():
    if current_user.role != 'patient':
        flash('Only patients can upload records.')
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        title = request.form.get('title','').strip() or 'Untitled'
        f = request.files.get('file')
        if not f or f.filename == '':
            flash('Please select a file to upload.')
            return redirect(url_for('upload'))
        safe = secure_filename(f.filename)
        saved_name = f"{current_user.id}_{int(time.time())}_{safe}"
        os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
        f.save(os.path.join(app.config['UPLOAD_FOLDER'], saved_name))
        r = Record(patient_id=current_user.id, title=title, filename=saved_name)
        db.session.add(r)
        db.session.commit()
        flash('File uploaded.')
        return redirect(url_for('dashboard'))
    return render_template('upload.html')

# Serve uploaded files (patient owner or approved doctor)
@app.route('/uploads/<filename>')
@login_required
def uploaded_file(filename):
    rec = Record.query.filter_by(filename=filename).first()
    if not rec:
        flash('File not found.')
        return redirect(url_for('dashboard'))
    if current_user.role == 'patient' and rec.patient_id != current_user.id:
        flash('Not allowed.')
        return redirect(url_for('dashboard'))
    if current_user.role == 'doctor':
        ar = AccessRequest.query.filter_by(doctor_id=current_user.id, patient_id=rec.patient_id, status='approved').first()
        if not ar:
            flash('Access not approved by patient.')
            return redirect(url_for('dashboard'))
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename, as_attachment=True)

@app.route('/delete_record/<int:rec_id>', methods=['POST'])
@login_required
def delete_record(rec_id):
    # find record
    rec = Record.query.get(rec_id)
    if not rec:
        flash('Record not found.')
        return redirect(url_for('dashboard'))

    # only the owning patient can delete
    if current_user.role != 'patient' or rec.patient_id != current_user.id:
        flash('Not allowed.')
        return redirect(url_for('dashboard'))

    # delete file from disk (ignore errors)
    try:
        path = os.path.join(app.config['UPLOAD_FOLDER'], rec.filename)
        if os.path.exists(path):
            os.remove(path)
    except Exception:
        pass

    # delete DB row
    db.session.delete(rec)
    db.session.commit()
    flash('Record deleted.')
    return redirect(url_for('dashboard'))

# Doctor requests access
@app.route('/request_access/<int:patient_id>', methods=['POST'])
@login_required
def request_access(patient_id):
    if current_user.role != 'doctor':
        flash('Only doctors can request access.')
        return redirect(url_for('dashboard'))

    existing = AccessRequest.query.filter_by(doctor_id=current_user.id, patient_id=patient_id).first()

    if not existing:
        # no previous request - create new pending request
        ar = AccessRequest(doctor_id=current_user.id, patient_id=patient_id, status='pending')
        db.session.add(ar)
        db.session.commit()
        flash('Access requested.')
        return redirect(url_for('dashboard'))

    # If previously denied, allow re-request by setting it to pending again
    if existing.status == 'denied':
        existing.status = 'pending'
        db.session.commit()
        flash('Access request re-sent.')
        return redirect(url_for('dashboard'))

    # If already pending or approved, inform the doctor
    if existing.status == 'pending':
        flash('Request already pending.')
    elif existing.status == 'approved':
        flash('Access already approved.')
    else:
        flash('Request exists with status: ' + (existing.status or 'unknown'))
    return redirect(url_for('dashboard'))

# Patient approves or denies
@app.route('/access_decide/<int:req_id>/<action>', methods=['POST'])
@login_required
def access_decide(req_id, action):
    if current_user.role != 'patient':
        flash('Only patients can approve/deny.')
        return redirect(url_for('dashboard'))
    req = AccessRequest.query.get(req_id)
    if req and req.patient_id == current_user.id:
        if action == 'approve':
            req.status = 'approved'
        else:
            req.status = 'denied'
        db.session.commit()
        flash('Decision saved.')
    return redirect(url_for('dashboard'))

# View records (patient or approved doctor)
@app.route('/records/<int:patient_id>')
@login_required
def view_records(patient_id):
    if current_user.role == 'patient' and current_user.id != patient_id:
        flash('You can only view your records.')
        return redirect(url_for('dashboard'))
    if current_user.role == 'doctor':
        ar = AccessRequest.query.filter_by(doctor_id=current_user.id, patient_id=patient_id, status='approved').first()
        if not ar:
            flash('Access not approved by patient.')
            return redirect(url_for('dashboard'))
    records = Record.query.filter_by(patient_id=patient_id).order_by(Record.created_at.desc()).all()
    return render_template('records.html', records=records, patient_id=patient_id)

from flask import jsonify  # add at top with other imports if not present

@app.route('/search_patients')
@login_required
def search_patients():
    # only doctors can search
    if current_user.role != 'doctor':
        return jsonify([])

    q = (request.args.get('q') or '').strip()
    if not q:
        return jsonify([])

    q_lower = f"%{q.lower()}%"

    # Use func.lower to make the query case-insensitive and SQLite-friendly
    matched = User.query.filter(
        User.role == 'patient',
        or_(
            func.lower(User.name).like(q_lower),
            func.lower(User.email).like(q_lower)
        )
    ).limit(20).all()

    results = [{"id": u.id, "name": u.name, "email": u.email} for u in matched]
    return jsonify(results)

# CLI helper
@app.cli.command('initdb')
def initdb():
    db.create_all()
    print('DB created.')

if __name__ == "__main__":
    app.run(debug=True)
