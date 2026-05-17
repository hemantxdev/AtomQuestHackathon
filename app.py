import sqlite3
from datetime import date, datetime
from pathlib import Path
from flask import Flask, g, redirect, render_template, request, session, url_for, flash, send_file
from werkzeug.security import check_password_hash, generate_password_hash
import csv
import io

BASE_DIR = Path(__file__).parent
DATABASE = BASE_DIR / 'portal.db'

app = Flask(__name__)
app.config['SECRET_KEY'] = 'atomquest-secret-key-change-me'
app.config['DATABASE'] = str(DATABASE)

QUARTER_WINDOWS = [
    ('Phase 1', date(date.today().year, 5, 1), date(date.today().year, 6, 30)),
    ('Q1', date(date.today().year, 7, 1), date(date.today().year, 9, 30)),
    ('Q2', date(date.today().year, 10, 1), date(date.today().year, 12, 31)),
    ('Q3', date(date.today().year + 1 if date.today().month < 4 else date.today().year, 1, 1), date(date.today().year + 1 if date.today().month < 4 else date.today().year, 3, 31)),
    ('Q4 / Annual', date(date.today().year + 1 if date.today().month < 4 else date.today().year, 4, 1), date(date.today().year + 1 if date.today().month < 4 else date.today().year, 4, 30)),
]

THRUST_AREAS = [
    'Revenue Growth',
    'Customer Experience',
    'Operational Excellence',
    'Innovation',
    'People & Culture',
]

UOM_OPTIONS = ['Numeric', '%', 'Timeline', 'Zero-based']

ROLE_EMPLOYEE = 'Employee'
ROLE_MANAGER = 'Manager'
ROLE_ADMIN = 'Admin'


def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(app.config['DATABASE'])
        db.row_factory = sqlite3.Row
    return db


def query_db(query, args=(), one=False):
    cur = get_db().execute(query, args)
    rv = cur.fetchall()
    cur.close()
    return (rv[0] if rv else None) if one else rv


def init_db():
    schema = [
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            full_name TEXT NOT NULL,
            role TEXT NOT NULL,
            manager_id INTEGER,
            department TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS goals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            description TEXT,
            thrust_area TEXT NOT NULL,
            uom TEXT NOT NULL,
            target_value REAL NOT NULL,
            weight REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'Draft',
            locked INTEGER NOT NULL DEFAULT 0,
            shared_group INTEGER,
            primary_owner INTEGER,
            created_at TEXT NOT NULL,
            submitted_at TEXT,
            approved_at TEXT,
            approved_by INTEGER,
            returned_reason TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS achievements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            goal_id INTEGER NOT NULL,
            quarter TEXT NOT NULL,
            actual_value REAL,
            status TEXT,
            progress_score REAL,
            updated_at TEXT,
            comment TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS checkins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            manager_id INTEGER NOT NULL,
            employee_id INTEGER NOT NULL,
            quarter TEXT NOT NULL,
            comment TEXT,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS audits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            object_type TEXT NOT NULL,
            object_id INTEGER,
            action TEXT NOT NULL,
            actor_id INTEGER NOT NULL,
            message TEXT,
            timestamp TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key TEXT UNIQUE NOT NULL,
            value TEXT
        )
        """,
    ]
    db = get_db()
    for sql in schema:
        db.execute(sql)
    db.commit()

    admin = query_db('SELECT * FROM users WHERE username = ?', ['admin'], one=True)
    if not admin:
        users = [
            ('admin', 'admin123', 'Alice Admin', ROLE_ADMIN, None, 'HR'),
            ('manager1', 'manager123', 'Maya Manager', ROLE_MANAGER, None, 'Sales'),
            ('employee1', 'employee123', 'Ethan Employee', ROLE_EMPLOYEE, 2, 'Sales'),
            ('employee2', 'employee123', 'Nina Employee', ROLE_EMPLOYEE, 2, 'Sales'),
        ]
        for username, password, name, role, manager_id, dept in users:
            db.execute(
                'INSERT INTO users (username, password, full_name, role, manager_id, department) VALUES (?, ?, ?, ?, ?, ?)',
                (username, generate_password_hash(password), name, role, manager_id, dept)
            )
        db.commit()


def record_audit(object_type, object_id, action, actor_id, message=''):
    db = get_db()
    db.execute(
        'INSERT INTO audits (object_type, object_id, action, actor_id, message, timestamp) VALUES (?, ?, ?, ?, ?, ?)',
        (object_type, object_id, action, actor_id, message, datetime.utcnow().isoformat())
    )
    db.commit()


def get_user():
    user_id = session.get('user_id')
    if not user_id:
        return None
    return query_db('SELECT * FROM users WHERE id = ?', [user_id], one=True)


def login_required(role=None):
    def decorator(func):
        def wrapper(*args, **kwargs):
            user = get_user()
            if user is None:
                return redirect(url_for('login'))
            if role and user['role'] != role:
                flash('Access denied for your role.', 'warning')
                return redirect(url_for('dashboard'))
            return func(*args, **kwargs)
        wrapper.__name__ = func.__name__
        return wrapper
    return decorator


def current_period():
    today = date.today()
    for label, start, end in QUARTER_WINDOWS:
        if start <= today <= end:
            return label
    return 'Closed'


def compute_progress(uom, actual, target):
    if actual is None or target is None or target == 0:
        return None
    if uom in ('Numeric', '%'):
        if actual >= target:
            return round(actual / target, 4)
        return round(actual / target, 4)
    if uom == 'Timeline':
        return round(target / actual, 4) if actual else None
    if uom == 'Zero-based':
        return 1.0 if actual == 0 else 0.0
    return None


def employee_goal_summary(user_id):
    goals = query_db('SELECT * FROM goals WHERE owner_id = ?', [user_id])
    total = sum(goal['weight'] for goal in goals)
    return len(goals), total


def get_team_members(manager_id):
    return query_db('SELECT * FROM users WHERE manager_id = ?', [manager_id])


def get_manager_for_employee(emp):
    if not emp['manager_id']:
        return None
    return query_db('SELECT * FROM users WHERE id = ?', [emp['manager_id']], one=True)


def validate_goal_submission(owner_id):
    goals = query_db('SELECT * FROM goals WHERE owner_id = ? AND status != ?', [owner_id, 'Returned'])
    if not goals:
        return False, 'Please create at least one goal before submission.'
    if len(goals) > 8:
        return False, 'Maximum 8 goals are allowed per employee.'
    total_weight = sum(goal['weight'] for goal in goals)
    if total_weight != 100:
        return False, f'Total weightage must equal 100%. Current total: {total_weight}%.'.replace('.0', '')
    for goal in goals:
        if goal['weight'] < 10:
            return False, 'Each goal must have a minimum weightage of 10%.'
    return True, ''


def get_setting(key, default=None):
    row = query_db('SELECT value FROM settings WHERE key = ?', [key], one=True)
    return row['value'] if row else default


def set_setting(key, value):
    db = get_db()
    existing = query_db('SELECT * FROM settings WHERE key = ?', [key], one=True)
    if existing:
        db.execute('UPDATE settings SET value = ? WHERE key = ?', (value, key))
    else:
        db.execute('INSERT INTO settings (key, value) VALUES (?, ?)', (key, value))
    db.commit()


def current_period_default():
    today = date.today()
    for label, start, end in QUARTER_WINDOWS:
        if start <= today <= end:
            return label
    return 'Closed'


def current_period():
    override = get_setting('active_period')
    if override:
        return override
    return current_period_default()


def get_quarter_windows():
    return QUARTER_WINDOWS


def get_completion_stats():
    total_employees = query_db('SELECT COUNT(*) as count FROM users WHERE role = ?', [ROLE_EMPLOYEE], one=True)['count']
    employees_with_goals = query_db('SELECT COUNT(DISTINCT owner_id) as count FROM goals WHERE status = ?', ['Approved'], one=True)['count']
    approved_goals = query_db('SELECT COUNT(*) as count FROM goals WHERE status = ?', ['Approved'], one=True)['count']
    checkins = query_db('SELECT COUNT(DISTINCT employee_id) as count FROM checkins WHERE quarter = ?', [current_period()], one=True)['count']
    return {
        'total_employees': total_employees,
        'employees_with_goals': employees_with_goals,
        'approved_goals': approved_goals,
        'checkins': checkins,
        'completion_rate': round((checkins / total_employees * 100) if total_employees else 0, 1)
    }


def get_goal_distribution():
    rows = query_db('SELECT thrust_area, status, COUNT(*) as count FROM goals GROUP BY thrust_area, status')
    distribution = {}
    for row in rows:
        distribution.setdefault(row['thrust_area'], {})[row['status']] = row['count']
    return distribution


def get_manager_activity(manager_id):
    total_team_members = query_db('SELECT COUNT(*) as count FROM users WHERE manager_id = ?', [manager_id], one=True)['count']
    pending_goals = query_db('SELECT COUNT(*) as count FROM goals WHERE owner_id IN (SELECT id FROM users WHERE manager_id = ?) AND status = ?', [manager_id, 'Submitted'], one=True)['count']
    approved_goals = query_db('SELECT COUNT(*) as count FROM goals WHERE owner_id IN (SELECT id FROM users WHERE manager_id = ?) AND status = ?', [manager_id, 'Approved'], one=True)['count']
    recent_comments = query_db('SELECT COUNT(*) as count FROM checkins WHERE manager_id = ?', [manager_id], one=True)['count']
    return {
        'team_members': total_team_members,
        'pending_goals': pending_goals,
        'approved_goals': approved_goals,
        'recent_comments': recent_comments,
    }


def sync_shared_achievements(group_id, quarter, actual_value, status, progress_score, comment):
    if not group_id:
        return
    goals = query_db('SELECT * FROM goals WHERE shared_group = ?', [group_id])
    db = get_db()
    for goal in goals:
        existing = query_db('SELECT * FROM achievements WHERE goal_id = ? AND quarter = ?', [goal['id'], quarter], one=True)
        if existing:
            db.execute(
                'UPDATE achievements SET actual_value = ?, status = ?, progress_score = ?, comment = ?, updated_at = ? WHERE id = ?',
                (actual_value, status, progress_score, comment, datetime.utcnow().isoformat(), existing['id'])
            )
        else:
            db.execute(
                'INSERT INTO achievements (goal_id, quarter, actual_value, status, progress_score, updated_at, comment) VALUES (?, ?, ?, ?, ?, ?, ?)',
                (goal['id'], quarter, actual_value, status, progress_score, datetime.utcnow().isoformat(), comment)
            )
    db.commit()


@app.before_request
def before_request():
    get_db()


@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()


@app.route('/')
def home():
    if get_user():
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user = query_db('SELECT * FROM users WHERE username = ?', [username], one=True)
        if user and check_password_hash(user['password'], password):
            session.clear()
            session['user_id'] = user['id']
            flash('Login successful.', 'success')
            return redirect(url_for('dashboard'))
        flash('Invalid username or password.', 'danger')
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out successfully.', 'info')
    return redirect(url_for('login'))


@app.route('/dashboard')
@login_required()
def dashboard():
    user = get_user()
    period = current_period()
    if user['role'] == ROLE_EMPLOYEE:
        goals = query_db('SELECT * FROM goals WHERE owner_id = ?', [user['id']])
        count, total = employee_goal_summary(user['id'])
        manager = get_manager_for_employee(user)
        return render_template('dashboard.html', user=user, period=period, goals=goals, count=count, total=total, manager=manager)
    if user['role'] == ROLE_MANAGER:
        members = get_team_members(user['id'])
        goals = []
        for member in members:
            member_goals = query_db('SELECT g.*, u.full_name as employee_name FROM goals g JOIN users u ON u.id = g.owner_id WHERE owner_id = ?', [member['id']])
            goals.extend(member_goals)
        pending = query_db('SELECT COUNT(*) as count FROM goals WHERE owner_id IN (SELECT id FROM users WHERE manager_id = ?) AND status = ?', [user['id'], 'Submitted'], one=True)['count']
        approved = query_db('SELECT COUNT(*) as count FROM goals WHERE owner_id IN (SELECT id FROM users WHERE manager_id = ?) AND status = ?', [user['id'], 'Approved'], one=True)['count']
        return render_template('dashboard.html', user=user, period=period, goals=goals, members=members, pending=pending, approved=approved)
    if user['role'] == ROLE_ADMIN:
        total_goals = query_db('SELECT COUNT(*) as count FROM goals', one=True)['count']
        pending = query_db("SELECT COUNT(*) as count FROM goals WHERE status = 'Submitted'", one=True)['count']
        audits = query_db('SELECT COUNT(*) as count FROM audits', one=True)['count']
        return render_template('dashboard.html', user=user, period=period, total_goals=total_goals, pending=pending, audits=audits)
    return redirect(url_for('login'))


@app.route('/employee/goals', methods=['GET', 'POST'])
@login_required(ROLE_EMPLOYEE)
def employee_goals():
    user = get_user()
    if request.method == 'POST':
        title = request.form['title'].strip()
        description = request.form['description'].strip()
        thrust_area = request.form['thrust_area']
        uom = request.form['uom']
        target_value = float(request.form['target_value'])
        weight = float(request.form['weight'])
        if weight < 10:
            flash('Each goal must have at least 10% weightage.', 'danger')
        elif len(query_db('SELECT * FROM goals WHERE owner_id = ? AND status != ?', [user['id'], 'Returned'])) >= 8:
            flash('You cannot add more than 8 goals.', 'danger')
        else:
            db = get_db()
            db.execute(
                'INSERT INTO goals (owner_id, title, description, thrust_area, uom, target_value, weight, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (user['id'], title, description, thrust_area, uom, target_value, weight, datetime.utcnow().isoformat())
            )
            db.commit()
            flash('Goal created. Submit once all goals are ready.', 'success')
            record_audit('Goal', db.execute('SELECT last_insert_rowid()').fetchone()[0], 'Create', user['id'], f'Created goal "{title}"')
        return redirect(url_for('employee_goals'))
    goals = query_db('SELECT * FROM goals WHERE owner_id = ? ORDER BY id DESC', [user['id']])
    return render_template('employee_goals.html', user=user, goals=goals, thrust_areas=THRUST_AREAS, uom_options=UOM_OPTIONS)


@app.route('/employee/goal/<int:goal_id>/edit', methods=['GET', 'POST'])
@login_required(ROLE_EMPLOYEE)
def edit_goal(goal_id):
    user = get_user()
    goal = query_db('SELECT * FROM goals WHERE id = ? AND owner_id = ?', [goal_id, user['id']], one=True)
    if not goal:
        flash('Goal not found.', 'danger')
        return redirect(url_for('employee_goals'))
    if goal['locked'] or goal['status'] == 'Submitted' or goal['status'] == 'Approved':
        flash('This goal cannot be edited once submitted or approved.', 'warning')
        return redirect(url_for('employee_goals'))
    if request.method == 'POST':
        weight = float(request.form['weight'])
        if weight < 10:
            flash('Each goal must have at least 10% weightage.', 'danger')
        else:
            db = get_db()
            db.execute('UPDATE goals SET weight = ?, title = ?, description = ?, thrust_area = ?, uom = ?, target_value = ? WHERE id = ?',
                       (weight, request.form['title'], request.form['description'], request.form['thrust_area'], request.form['uom'], float(request.form['target_value']), goal_id))
            db.commit()
            flash('Goal updated.', 'success')
            record_audit('Goal', goal_id, 'Edit', user['id'], 'Edited goal details')
            return redirect(url_for('employee_goals'))
    return render_template('goal_form.html', user=user, goal=goal, thrust_areas=THRUST_AREAS, uom_options=UOM_OPTIONS)


@app.route('/employee/goal/<int:goal_id>/adjust', methods=['GET', 'POST'])
@login_required(ROLE_EMPLOYEE)
def adjust_shared_goal(goal_id):
    user = get_user()
    goal = query_db('SELECT * FROM goals WHERE id = ? AND owner_id = ?', [goal_id, user['id']], one=True)
    if not goal or not goal['shared_group']:
        flash('Shared goal not found.', 'danger')
        return redirect(url_for('employee_goals'))
    if request.method == 'POST':
        weight = float(request.form['weight'])
        if weight < 10:
            flash('Weight must be at least 10%.', 'danger')
        else:
            db = get_db()
            db.execute('UPDATE goals SET weight = ? WHERE id = ?', (weight, goal_id))
            db.commit()
            flash('Shared goal weight updated.', 'success')
            record_audit('Goal', goal_id, 'AdjustWeight', user['id'], 'Adjusted shared goal weightonly')
            return redirect(url_for('employee_goals'))
    return render_template('adjust_shared_goal.html', user=user, goal=goal)


@app.route('/employee/submit', methods=['POST'])
@login_required(ROLE_EMPLOYEE)
def submit_goals():
    user = get_user()
    valid, message = validate_goal_submission(user['id'])
    if not valid:
        flash(message, 'danger')
        return redirect(url_for('employee_goals'))
    db = get_db()
    db.execute('UPDATE goals SET status = ?, submitted_at = ? WHERE owner_id = ? AND status IN (?, ?)',
               ('Submitted', datetime.utcnow().isoformat(), user['id'], 'Draft', 'Returned'))
    db.commit()
    flash('Goals submitted for manager review.', 'success')
    record_audit('GoalSheet', user['id'], 'Submit', user['id'], 'Submitted goal sheet for approval')
    return redirect(url_for('employee_goals'))


@app.route('/manager/review')
@login_required(ROLE_MANAGER)
def manager_review():
    user = get_user()
    members = get_team_members(user['id'])
    goals = []
    for member in members:
        goals.extend(query_db('SELECT g.*, u.full_name as owner_name FROM goals g JOIN users u ON u.id = g.owner_id WHERE g.owner_id = ? AND g.status IN (?, ?) ORDER BY g.id DESC', [member['id'], 'Submitted', 'Returned']))
    return render_template('manager_review.html', user=user, goals=goals)


@app.route('/manager/share-goal', methods=['GET', 'POST'])
@login_required(ROLE_MANAGER)
def manager_share_goal():
    user = get_user()
    members = get_team_members(user['id'])
    if request.method == 'POST':
        title = request.form['title'].strip()
        description = request.form['description'].strip()
        thrust_area = request.form['thrust_area']
        uom = request.form['uom']
        target_value = float(request.form['target_value'])
        weight = float(request.form['weight'])
        recipient_ids = request.form.getlist('recipients')
        if weight < 10:
            flash('Shared goal weightage must be at least 10%.', 'danger')
            return redirect(url_for('manager_share_goal'))
        if not recipient_ids:
            flash('Select at least one recipient for the shared goal.', 'danger')
            return redirect(url_for('manager_share_goal'))
        db = get_db()
        shared_group = int(datetime.utcnow().timestamp())
        primary_owner = int(recipient_ids[0])
        for rid in recipient_ids:
            db.execute('INSERT INTO goals (owner_id, title, description, thrust_area, uom, target_value, weight, status, locked, shared_group, primary_owner, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                       (rid, title, description, thrust_area, uom, target_value, weight, 'Approved', 0, shared_group, primary_owner, datetime.utcnow().isoformat()))
        db.commit()
        record_audit('Goal', None, 'ManagerShare', user['id'], f'Shared goal to team members: {recipient_ids}')
        flash('Shared goal created for selected team members.', 'success')
        return redirect(url_for('manager_review'))
    return render_template('manager_share_goal.html', user=user, members=members, thrust_areas=THRUST_AREAS, uom_options=UOM_OPTIONS)


@app.route('/manager/goal/<int:goal_id>/action', methods=['POST'])
@login_required(ROLE_MANAGER)
def manager_action(goal_id):
    user = get_user()
    action = request.form['action']
    goal = query_db('SELECT * FROM goals WHERE id = ?', [goal_id], one=True)
    if not goal:
        flash('Goal not found.', 'danger')
        return redirect(url_for('manager_review'))
    employee = query_db('SELECT * FROM users WHERE id = ?', [goal['owner_id']], one=True)
    if employee['manager_id'] != user['id']:
        flash('You are not authorized to act on this goal.', 'danger')
        return redirect(url_for('manager_review'))
    db = get_db()
    if action == 'approve':
        db.execute('UPDATE goals SET status = ?, locked = 1, approved_at = ?, approved_by = ? WHERE id = ?',
                   ('Approved', datetime.utcnow().isoformat(), user['id'], goal_id))
        record_audit('Goal', goal_id, 'Approve', user['id'], 'Approved goal')
        flash('Goal approved and locked.', 'success')
    elif action == 'return':
        reason = request.form.get('returned_reason', '').strip()
        if not reason:
            flash('Please provide a reason for return.', 'danger')
            return redirect(url_for('manager_review'))
        db.execute('UPDATE goals SET status = ?, returned_reason = ?, locked = 0 WHERE id = ?',
                   ('Returned', reason, goal_id))
        record_audit('Goal', goal_id, 'Return', user['id'], f'Returned goal: {reason}')
        flash('Goal returned for rework.', 'warning')
    elif action == 'edit':
        weight = float(request.form['weight'])
        target = float(request.form['target_value'])
        if weight < 10:
            flash('Weightage must be at least 10%.', 'danger')
            return redirect(url_for('manager_review'))
        db.execute('UPDATE goals SET weight = ?, target_value = ? WHERE id = ?', (weight, target, goal_id))
        record_audit('Goal', goal_id, 'Edit', user['id'], 'Edited goal during approval')
        flash('Goal updated in review.', 'success')
    db.commit()
    return redirect(url_for('manager_review'))


@app.route('/employee/checkins')
@login_required(ROLE_EMPLOYEE)
def employee_checkins():
    user = get_user()
    period = current_period()
    achievements = query_db('SELECT a.*, g.title, g.uom, g.target_value, g.shared_group FROM achievements a JOIN goals g ON g.id = a.goal_id WHERE g.owner_id = ? ORDER BY a.quarter DESC', [user['id']])
    goals = query_db('SELECT * FROM goals WHERE owner_id = ? AND status = ?', [user['id'], 'Approved'])
    return render_template('checkin.html', user=user, goals=goals, achievements=achievements, period=period)


@app.route('/employee/checkin/<int:goal_id>', methods=['GET', 'POST'])
@login_required(ROLE_EMPLOYEE)
def submit_checkin(goal_id):
    user = get_user()
    goal = query_db('SELECT * FROM goals WHERE id = ? AND owner_id = ?', [goal_id, user['id']], one=True)
    if not goal or goal['status'] != 'Approved':
        flash('Goal not available for check-in.', 'danger')
        return redirect(url_for('employee_checkins'))
    if goal['shared_group'] and goal['primary_owner'] != user['id']:
        flash('This shared goal may only be updated by the primary owner.', 'warning')
        return redirect(url_for('employee_checkins'))
    period = current_period()
    if period == 'Closed':
        flash('No active check-in window today.', 'warning')
        return redirect(url_for('employee_checkins'))
    if request.method == 'POST':
        actual_value = float(request.form['actual_value'])
        status = request.form['status']
        comment = request.form.get('comment', '').strip()
        progress_score = compute_progress(goal['uom'], actual_value, goal['target_value'])
        db = get_db()
        existing = query_db('SELECT * FROM achievements WHERE goal_id = ? AND quarter = ?', [goal_id, period], one=True)
        if existing:
            db.execute('UPDATE achievements SET actual_value = ?, status = ?, progress_score = ?, comment = ?, updated_at = ? WHERE id = ?',
                       (actual_value, status, progress_score, comment, datetime.utcnow().isoformat(), existing['id']))
            record_audit('Achievement', existing['id'], 'Update', user['id'], f'Updated achievement for {period}')
        else:
            db.execute('INSERT INTO achievements (goal_id, quarter, actual_value, status, progress_score, updated_at, comment) VALUES (?, ?, ?, ?, ?, ?, ?)',
                       (goal_id, period, actual_value, status, progress_score, datetime.utcnow().isoformat(), comment))
            record_audit('Achievement', goal_id, 'Create', user['id'], f'Created achievement for {period}')
        db.commit()
        if goal['shared_group']:
            sync_shared_achievements(goal['shared_group'], period, actual_value, status, progress_score, comment)
        flash('Quarterly achievement updated.', 'success')
        return redirect(url_for('employee_checkins'))
    return render_template('goal_checkin_form.html', user=user, goal=goal, period=period)


@app.route('/manager/checkins', methods=['GET', 'POST'])
@login_required(ROLE_MANAGER)
def manager_checkins():
    user = get_user()
    members = get_team_members(user['id'])
    quarter = request.args.get('quarter', current_period())
    goals = query_db('SELECT g.*, u.full_name as employee_name FROM goals g JOIN users u ON u.id = g.owner_id WHERE g.owner_id IN (SELECT id FROM users WHERE manager_id = ?) AND g.status = ?', [user['id'], 'Approved'])
    achievements = query_db('SELECT * FROM achievements WHERE quarter = ? AND goal_id IN (SELECT id FROM goals WHERE owner_id IN (SELECT id FROM users WHERE manager_id = ?))', [quarter, user['id']])
    achievement_map = {a['goal_id']: a for a in achievements}
    checkins = []
    for member in members:
        comments = query_db('SELECT c.*, u.full_name as employee_name FROM checkins c JOIN users u ON u.id = c.employee_id WHERE c.employee_id = ? ORDER BY c.created_at DESC', [member['id']])
        checkins.extend(comments)
    if request.method == 'POST':
        employee_id = int(request.form['employee_id'])
        quarter_post = request.form['quarter']
        comment = request.form['comment'].strip()
        db = get_db()
        db.execute('INSERT INTO checkins (manager_id, employee_id, quarter, comment, created_at) VALUES (?, ?, ?, ?, ?)',
                   (user['id'], employee_id, quarter_post, comment, datetime.utcnow().isoformat()))
        db.commit()
        flash('Check-in comment logged.', 'success')
        record_audit('Checkin', employee_id, 'Comment', user['id'], f'Added manager comment for {quarter_post}')
        return redirect(url_for('manager_checkins', quarter=quarter_post))
    return render_template('manager_checkins.html', user=user, goals=goals, checkins=checkins, members=members, period=current_period(), quarter=quarter, achievements=achievement_map)


@app.route('/admin', methods=['GET', 'POST'])
@login_required(ROLE_ADMIN)
def admin_panel():
    user = get_user()
    employees = query_db('SELECT * FROM users WHERE role = ?', [ROLE_EMPLOYEE])
    managers = query_db('SELECT * FROM users WHERE role = ?', [ROLE_MANAGER])
    goals = query_db('SELECT g.*, u.full_name as owner_name FROM goals g JOIN users u ON u.id = g.owner_id ORDER BY g.id DESC')
    audits = query_db('SELECT a.*, u.full_name as actor_name FROM audits a JOIN users u ON u.id = a.actor_id ORDER BY a.timestamp DESC LIMIT 50')
    analytics = get_goal_distribution()
    completion = get_completion_stats()
    active_period = get_setting('active_period', current_period_default())
    return render_template('admin_panel.html', user=user, employees=employees, managers=managers, goals=goals, audits=audits, period=current_period(), analytics=analytics, completion=completion, active_period=active_period, quarter_windows=get_quarter_windows())


@app.route('/admin/user/<int:user_id>/update', methods=['POST'])
@login_required(ROLE_ADMIN)
def admin_update_user(user_id):
    manager_id = request.form.get('manager_id')
    department = request.form.get('department', '').strip()
    db = get_db()
    manager_id_val = int(manager_id) if manager_id and manager_id.isdigit() else None
    db.execute('UPDATE users SET manager_id = ?, department = ? WHERE id = ?', (manager_id_val, department, user_id))
    db.commit()
    record_audit('User', user_id, 'Update', get_user()['id'], f'Updated manager or department to {manager_id_val}/{department}')
    flash('User organization details updated.', 'success')
    return redirect(url_for('admin_panel'))


@app.route('/admin/set-period', methods=['POST'])
@login_required(ROLE_ADMIN)
def set_active_period():
    active_period = request.form.get('active_period')
    valid_periods = [label for label, _, _ in QUARTER_WINDOWS] + ['Closed']
    if active_period not in valid_periods:
        flash('Invalid active period selection.', 'danger')
        return redirect(url_for('admin_panel'))
    set_setting('active_period', active_period)
    flash(f'Active period set to {active_period}.', 'success')
    record_audit('System', None, 'SetPeriod', get_user()['id'], f'Set active period to {active_period}')
    return redirect(url_for('admin_panel'))


@app.route('/admin/unlock/<int:goal_id>', methods=['POST'])
@login_required(ROLE_ADMIN)
def unlock_goal(goal_id):
    user = get_user()
    db = get_db()
    db.execute('UPDATE goals SET locked = 0, status = ? WHERE id = ?', ('Draft', goal_id))
    db.commit()
    record_audit('Goal', goal_id, 'Unlock', user['id'], 'Unlocked goal for edit')
    flash('Goal unlocked for employee edit.', 'success')
    return redirect(url_for('admin_panel'))


@app.route('/admin/export')
@login_required(ROLE_ADMIN)
def export_report():
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Goal ID', 'Employee', 'Title', 'Thrust Area', 'UoM', 'Target', 'Weight', 'Status', 'Quarter', 'Actual', 'Progress Score', 'Manager'])
    rows = query_db('SELECT g.id, u.full_name, g.title, g.thrust_area, g.uom, g.target_value, g.weight, g.status, a.quarter, a.actual_value, a.progress_score, m.full_name as manager_name FROM goals g JOIN users u ON u.id = g.owner_id LEFT JOIN achievements a ON a.goal_id = g.id LEFT JOIN users m ON m.id = u.manager_id ORDER BY g.id')
    for row in rows:
        writer.writerow([row['id'], row['full_name'], row['title'], row['thrust_area'], row['uom'], row['target_value'], row['weight'], row['status'], row['quarter'], row['actual_value'], row['progress_score'], row['manager_name']])
    output.seek(0)
    return send_file(io.BytesIO(output.getvalue().encode('utf-8')), mimetype='text/csv', as_attachment=True, download_name='achievement_report.csv')


@app.route('/admin/share-goal', methods=['POST'])
@login_required(ROLE_ADMIN)
def share_goal():
    user = get_user()
    title = request.form['title'].strip()
    description = request.form['description'].strip()
    thrust_area = request.form['thrust_area']
    uom = request.form['uom']
    target_value = float(request.form['target_value'])
    weight = float(request.form['weight'])
    recipient_ids = request.form.getlist('recipients')
    if weight < 10:
        flash('Shared goal weightage must be at least 10%.', 'danger')
        return redirect(url_for('admin_panel'))
    if not recipient_ids:
        flash('Select at least one recipient for the shared goal.', 'danger')
        return redirect(url_for('admin_panel'))
    db = get_db()
    shared_group = int(datetime.utcnow().timestamp())
    for rid in recipient_ids:
        db.execute('INSERT INTO goals (owner_id, title, description, thrust_area, uom, target_value, weight, status, locked, shared_group, primary_owner, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                   (rid, title, description, thrust_area, uom, target_value, weight, 'Approved', 0, shared_group, None, datetime.utcnow().isoformat()))
    db.commit()
    record_audit('Goal', None, 'Share', user['id'], f'Shared goal to employees: {recipient_ids}')
    flash('Shared goal created for selected employees.', 'success')
    return redirect(url_for('admin_panel'))


if __name__ == '__main__':
    with app.app_context():
        init_db()
    app.run(host='0.0.0.0', port=5000, debug=True)
