import os
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash

# Try to import PostgreSQL connector
try:
    import psycopg2
    from psycopg2.extras import RealDictCursor

    POSTGRES_AVAILABLE = True
except ImportError:
    print("PostgreSQL driver not available")
    POSTGRES_AVAILABLE = False

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', os.urandom(24).hex())


# Fix DATABASE_URL for Render
def fix_database_url():
    """Fix DATABASE_URL for Render (postgres:// to postgresql://)"""
    db_url = os.environ.get('DATABASE_URL')
    if db_url and db_url.startswith('postgres://'):
        os.environ['DATABASE_URL'] = db_url.replace('postgres://', 'postgresql://', 1)
    return os.environ.get('DATABASE_URL')


# Database configuration
def get_db_connection():
    if not POSTGRES_AVAILABLE:
        print("PostgreSQL not available")
        return None

    # Get and fix DATABASE_URL
    DATABASE_URL = fix_database_url()

    if not DATABASE_URL:
        print("No DATABASE_URL found in environment")
        return None

    try:
        # Add SSL mode for production
        if 'render.com' in DATABASE_URL:
            conn = psycopg2.connect(DATABASE_URL, sslmode='require')
        else:
            conn = psycopg2.connect(DATABASE_URL)
        return conn
    except Exception as e:
        print(f"Database connection error: {e}")
        return None


def init_db():
    conn = get_db_connection()
    if conn is None:
        print("⚠️ Warning: Could not connect to database.")
        return

    cur = conn.cursor()

    try:
        # Create staff_info table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS staff_info (
                staff_id SERIAL PRIMARY KEY,
                full_name VARCHAR(100) NOT NULL,
                email_address VARCHAR(100) UNIQUE NOT NULL,
                department_name VARCHAR(100),
                registration_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # Create attendance_records table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS attendance_records (
                record_id SERIAL PRIMARY KEY,
                staff_id INTEGER REFERENCES staff_info(staff_id),
                attendance_date DATE NOT NULL,
                time_in TIME,
                time_out TIME,
                attendance_status VARCHAR(20) DEFAULT 'Present',
                record_created TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(staff_id, attendance_date)
            )
        ''')

        conn.commit()
        print("✅ Database tables created successfully!")

    except Exception as e:
        print(f"❌ Error creating tables: {e}")
        conn.rollback()
    finally:
        cur.close()
        conn.close()


@app.route('/')
def index():
    conn = get_db_connection()
    if conn is None:
        flash('Database connection failed. Please check your database configuration.', 'error')
        return render_template('index.html', staff_members=[],
                               summary={'total_staff': 0, 'present_today': 0, 'absent_today': 0},
                               today=datetime.now().strftime('%Y-%m-%d'))

    cur = conn.cursor(cursor_factory=RealDictCursor)

    try:
        # Get today's attendance
        cur.execute('''
            SELECT s.staff_id, s.full_name, s.department_name, ar.attendance_date, 
                   ar.time_in, ar.time_out, ar.attendance_status,
                   CASE 
                       WHEN ar.time_in IS NULL THEN 'Absent'
                       WHEN ar.time_out IS NULL THEN 'Working'
                       ELSE 'Completed'
                   END as day_status
            FROM staff_info s
            LEFT JOIN attendance_records ar ON s.staff_id = ar.staff_id 
                AND ar.attendance_date = CURRENT_DATE
            ORDER BY s.full_name
        ''')
        staff_members = cur.fetchall()

        # Get attendance summary
        cur.execute('''
            SELECT 
                COUNT(*) as total_staff,
                COUNT(CASE WHEN ar.time_in IS NOT NULL THEN 1 END) as present_today,
                COUNT(CASE WHEN ar.time_in IS NULL THEN 1 END) as absent_today
            FROM staff_info s
            LEFT JOIN attendance_records ar ON s.staff_id = ar.staff_id 
                AND ar.attendance_date = CURRENT_DATE
        ''')
        summary = cur.fetchone()

    except Exception as e:
        flash(f'Database error: {str(e)}', 'error')
        staff_members = []
        summary = {'total_staff': 0, 'present_today': 0, 'absent_today': 0}
    finally:
        cur.close()
        conn.close()

    return render_template('index.html',
                           staff_members=staff_members,
                           summary=summary,
                           today=datetime.now().strftime('%Y-%m-%d'))


@app.route('/add_staff', methods=['POST'])
def add_staff():
    full_name = request.form['name']
    email_address = request.form['email']
    department_name = request.form['department']

    conn = get_db_connection()
    if conn is None:
        flash('Database connection failed. Cannot add staff member.', 'error')
        return redirect(url_for('index'))

    cur = conn.cursor()

    try:
        cur.execute(
            'INSERT INTO staff_info (full_name, email_address, department_name) VALUES (%s, %s, %s)',
            (full_name, email_address, department_name)
        )
        conn.commit()
        flash('Staff member added successfully!', 'success')
    except psycopg2.IntegrityError:
        flash('Email address already exists! Please use a different email.', 'error')
    except Exception as e:
        flash(f'Error adding staff member: {str(e)}', 'error')
        conn.rollback()
    finally:
        cur.close()
        conn.close()

    return redirect(url_for('index'))


@app.route('/check_in/<int:staff_id>')
def check_in(staff_id):
    conn = get_db_connection()
    if conn is None:
        flash('Database connection failed. Cannot check in.', 'error')
        return redirect(url_for('index'))

    cur = conn.cursor()

    try:
        # Check if already checked in today
        cur.execute(
            'SELECT record_id FROM attendance_records WHERE staff_id = %s AND attendance_date = CURRENT_DATE',
            (staff_id,)
        )

        if cur.fetchone():
            flash('Staff member already checked in today!', 'warning')
        else:
            cur.execute(
                '''INSERT INTO attendance_records (staff_id, attendance_date, time_in, attendance_status) 
                   VALUES (%s, CURRENT_DATE, CURRENT_TIME, 'Present')''',
                (staff_id,)
            )
            conn.commit()
            flash('Check-in recorded successfully!', 'success')
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        conn.rollback()
    finally:
        cur.close()
        conn.close()

    return redirect(url_for('index'))


@app.route('/check_out/<int:staff_id>')
def check_out(staff_id):
    conn = get_db_connection()
    if conn is None:
        flash('Database connection failed. Cannot check out.', 'error')
        return redirect(url_for('index'))

    cur = conn.cursor()

    try:
        cur.execute(
            '''UPDATE attendance_records 
               SET time_out = CURRENT_TIME 
               WHERE staff_id = %s 
               AND attendance_date = CURRENT_DATE 
               AND time_out IS NULL''',
            (staff_id,)
        )

        if cur.rowcount > 0:
            conn.commit()
            flash('Check-out recorded successfully!', 'success')
        else:
            flash('No check-in found for today or already checked out!', 'warning')
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        conn.rollback()
    finally:
        cur.close()
        conn.close()

    return redirect(url_for('index'))


@app.route('/attendance_history')
def attendance_history():
    conn = get_db_connection()
    if conn is None:
        flash('Database connection failed.', 'error')
        return redirect(url_for('index'))

    cur = conn.cursor(cursor_factory=RealDictCursor)

    # Get date from query parameter or use today
    date_str = request.args.get('date', datetime.now().strftime('%Y-%m-%d'))

    try:
        cur.execute('''
            SELECT s.full_name, s.department_name, ar.attendance_date, 
                   ar.time_in, ar.time_out, ar.attendance_status
            FROM attendance_records ar
            JOIN staff_info s ON ar.staff_id = s.staff_id
            WHERE ar.attendance_date = %s
            ORDER BY s.full_name
        ''', (date_str,))

        attendance_history = cur.fetchall()
    except Exception as e:
        flash(f'Database error: {str(e)}', 'error')
        attendance_history = []
    finally:
        cur.close()
        conn.close()

    return render_template('index.html',
                           attendance_history=attendance_history,
                           selected_date=date_str,
                           today=datetime.now().strftime('%Y-%m-%d'))


@app.route('/health')
def health_check():
    """Health check endpoint for Render"""
    return 'OK', 200


if __name__ == '__main__':
    print("🚀 Starting Staff Attendance Management System...")
    print("📊 Initializing database...")
    init_db()
    port = int(os.environ.get('PORT', 5000))

    # Production settings
    debug = os.environ.get('FLASK_ENV') == 'development'

    app.run(host='0.0.0.0', port=port, debug=debug)