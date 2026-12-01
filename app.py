
from datetime import date
import os
import uuid

from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, session, send_from_directory, abort, jsonify
)

from functools import wraps
from database import init_db, get_connection

from werkzeug.security import (
    generate_password_hash, check_password_hash
)

from werkzeug.utils import secure_filename


app = Flask(__name__)

app.secret_key = os.environ.get(
    "IT_DOST_SECRET_KEY",
    "it-dost-development-secret"
)

app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024


# =========================
# UPLOAD CONFIGURATION
# =========================

UPLOAD_FOLDER = os.environ.get(
    "IT_DOST_UPLOAD_DIR",
    os.path.join(app.root_path, "uploads", "verification")
)

ALLOWED_VERIFICATION_EXTENSIONS = {
    "pdf", "png", "jpg", "jpeg"
}

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


# =========================
# DATABASE INITIALIZATION
# =========================

init_db()


# =========================
# TECHNICIAN PRESENCE SYSTEM
# =========================

def init_presence_table():

    conn = get_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS technician_presence (
                technician_id INTEGER PRIMARY KEY,
                last_seen TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (technician_id)
                REFERENCES technicians(id) ON DELETE CASCADE
            )
        """)

        conn.commit()

    finally:
        conn.close()


init_presence_table()


@app.before_request
def update_technician_last_seen():

    if session.get("role") != "technician" or not session.get("user_id"):
        return

    conn = get_connection()

    try:
        technician = conn.execute(
            "SELECT id FROM technicians WHERE user_id = ?",
            (session["user_id"],)
        ).fetchone()

        if technician:

            conn.execute(
                """
                INSERT INTO technician_presence
                    (technician_id, last_seen)
                VALUES (?, CURRENT_TIMESTAMP)
                ON CONFLICT(technician_id)
                DO UPDATE SET last_seen = CURRENT_TIMESTAMP
                """,
                (technician["id"],)
            )

            conn.commit()

    finally:
        conn.close()


def allowed_verification_file(filename):

    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower()
        in ALLOWED_VERIFICATION_EXTENSIONS
    )


# =========================
# LOGIN REQUIRED DECORATOR
# =========================

def login_required(f):

    @wraps(f)
    def decorated_function(*args, **kwargs):

        if "user_id" not in session:

            flash("Please login first.", "error")

            return redirect(url_for("login"))

        return f(*args, **kwargs)

    return decorated_function


def admin_required(f):

    @wraps(f)
    @login_required
    def decorated_function(*args, **kwargs):

        if session.get("role") != "admin":

            flash("Admin access required.", "error")

            return redirect(url_for("home"))

        return f(*args, **kwargs)

    return decorated_function


# =========================
# TECHNICIAN HEARTBEAT
# =========================

@app.route("/technician-heartbeat", methods=["POST"])
@login_required
def technician_heartbeat():

    if session.get("role") != "technician":

        return jsonify({
            "ok": False,
            "message": "Technician access required."
        }), 403

    conn = get_connection()

    try:

        technician = conn.execute(
            "SELECT id FROM technicians WHERE user_id = ?",
            (session["user_id"],)
        ).fetchone()

        if not technician:

            return jsonify({
                "ok": False,
                "message": "Technician profile not found."
            }), 404

        conn.execute(
            """
            INSERT INTO technician_presence
                (technician_id, last_seen)
            VALUES (?, CURRENT_TIMESTAMP)
            ON CONFLICT(technician_id)
            DO UPDATE SET last_seen = CURRENT_TIMESTAMP
            """,
            (technician["id"],)
        )

        conn.commit()

        return jsonify({
            "ok": True,
            "status": "online"
        })

    finally:
        conn.close()


# =========================
# GLOBAL UNREAD NOTIFICATIONS
# =========================

@app.context_processor
def inject_unread_notifications_count():

    if "user_id" not in session:

        return {"unread_notifications_count": 0}

    conn = get_connection()

    try:

        count = conn.execute("""
            SELECT COUNT(*) AS total
            FROM notifications
            WHERE user_id = ? AND is_read = 0
        """, (session["user_id"],)).fetchone()["total"]

    finally:
        conn.close()

    return {"unread_notifications_count": count}


# =========================
# GLOBAL UNREAD CHAT COUNT
# =========================

@app.context_processor
def inject_unread_chat_count():

    if (
        "user_id" not in session
        or session.get("role") not in ["customer", "technician"]
    ):

        return {"unread_chat_count": 0}

    conn = get_connection()

    try:

        count = conn.execute("""
            SELECT COUNT(*) AS total
            FROM chat_messages AS messages
            JOIN chat_conversations AS conversations
                ON messages.conversation_id = conversations.id
            WHERE messages.is_read = 0
              AND messages.sender_id != ?
              AND (
                    conversations.customer_id = ?
                    OR conversations.technician_id IN (
                        SELECT id FROM technicians WHERE user_id = ?
                    )
              )
        """, (
            session["user_id"],
            session["user_id"],
            session["user_id"]
        )).fetchone()["total"]

    finally:
        conn.close()

    return {"unread_chat_count": count}


# =========================
# NOTIFICATION HELPER
# =========================

def add_notification(
    conn,
    user_id,
    message,
    notification_type="General"
):

    conn.execute(
        """
        INSERT INTO notifications
            (user_id, message, notification_type)
        VALUES (?, ?, ?)
        """,
        (user_id, message, notification_type)
    )


# =========================
# CREATE ADMIN COMMAND
# =========================

@app.cli.command("create-admin")
def create_admin():

    import getpass

    print("\nCreate IT Dost Admin Account")

    name = input("Admin name: ").strip()
    email = input("Admin email: ").strip().lower()
    phone = input("Admin phone: ").strip()

    password = getpass.getpass(
        "Admin password (minimum 8 characters): "
    )

    if not all([name, email, phone, password]) or len(password) < 8:

        print(
            "All fields are required and password "
            "must be at least 8 characters."
        )

        return

    conn = get_connection()

    try:

        existing = conn.execute(
            "SELECT id FROM users WHERE email = ?",
            (email,)
        ).fetchone()

        if existing:

            print("This email is already registered. Use another email.")

            return

        conn.execute(
            """
            INSERT INTO users (name, email, phone, password, role)
            VALUES (?, ?, ?, ?, 'admin')
            """,
            (
                name,
                email,
                phone,
                generate_password_hash(password)
            )
        )

        conn.commit()

        print("Admin account created successfully.")

    except Exception as error:

        conn.rollback()

        print(f"Could not create admin account: {error}")

    finally:
        conn.close()


# =========================
# PWA SERVICE WORKER ROUTE
# =========================

@app.route("/service-worker.js")
def service_worker():

    response = send_from_directory(
        app.static_folder,
        "service-worker.js",
        mimetype="application/javascript"
    )

    response.headers["Service-Worker-Allowed"] = "/"
    response.headers["Cache-Control"] = "no-cache"

    return response


# =========================
# HOME PAGE
# =========================

@app.route("/")
def home():

    return render_template("index.html")


# =========================
# REGISTRATION
# =========================

@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        role = request.form.get("role", "")

        if not all([name, email, phone, password, role]):

            flash("Please fill all required fields.", "error")

            return redirect(url_for("register"))

        if role not in ["customer", "technician"]:

            flash("Invalid account type.", "error")

            return redirect(url_for("register"))

        if len(password) < 8:

            flash(
                "Password must contain at least 8 characters.",
                "error"
            )

            return redirect(url_for("register"))

        hashed_password = generate_password_hash(password)

        conn = get_connection()

        try:

            cursor = conn.cursor()

            cursor.execute("""
                INSERT INTO users
                    (name, email, phone, password, role)
                VALUES (?, ?, ?, ?, ?)
            """, (
                name,
                email,
                phone,
                hashed_password,
                role
            ))

            user_id = cursor.lastrowid

            if role == "technician":

                cursor.execute("""
                    INSERT INTO technicians (user_id)
                    VALUES (?)
                """, (user_id,))

            conn.commit()

            flash(
                "Registration successful! Please login.",
                "success"
            )

            return redirect(url_for("login"))

        except Exception:

            conn.rollback()

            flash(
                "This email may already be registered.",
                "error"
            )

        finally:
            conn.close()

    return render_template("register.html")


# =========================
# LOGIN
# =========================

@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        conn = get_connection()

        user = conn.execute(
            "SELECT * FROM users WHERE email = ?",
            (email,)
        ).fetchone()

        conn.close()

        if user and check_password_hash(user["password"], password):

            session.clear()

            session["user_id"] = user["id"]
            session["name"] = user["name"]
            session["role"] = user["role"]

            if user["role"] == "customer":

                return redirect(url_for("customer_dashboard"))

            elif user["role"] == "technician":

                return redirect(url_for("technician_dashboard"))

            elif user["role"] == "admin":

                return redirect(
                    url_for("admin_verification_dashboard")
                )

        flash("Invalid email or password.", "error")

    return render_template("login.html")


# =========================
# CUSTOMER DASHBOARD
# =========================

@app.route("/customer-dashboard")
@login_required
def customer_dashboard():

    if session.get("role") != "customer":

        return redirect(url_for("home"))

    conn = get_connection()

    technicians = conn.execute("""
        SELECT
            technicians.id,
            users.name,
            technicians.category,
            technicians.skills,
            technicians.experience,
            technicians.area,
            technicians.charges,
            technicians.availability,
            technicians.verified,
            CASE
                WHEN technician_presence.last_seen
                    >= datetime('now', '-90 seconds')
                THEN 1
                ELSE 0
            END AS is_online
        FROM technicians
        JOIN users
            ON technicians.user_id = users.id
        LEFT JOIN technician_presence
            ON technicians.id = technician_presence.technician_id
        WHERE technicians.category IS NOT NULL
          AND technicians.verified = 1
        ORDER BY
            CASE
                WHEN technicians.availability = 'Available' THEN 1
                WHEN technicians.availability = 'Busy' THEN 2
                ELSE 3
            END
    """).fetchall()

    booking_stats = conn.execute("""
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN status = 'Pending' THEN 1 ELSE 0 END) AS pending,
            SUM(CASE WHEN status = 'Accepted' THEN 1 ELSE 0 END) AS accepted,
            SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END) AS completed
        FROM bookings
        WHERE customer_id = ?
    """, (session["user_id"],)).fetchone()

    total_reviews = conn.execute("""
        SELECT COUNT(*) AS total
        FROM reviews
        WHERE customer_id = ?
    """, (session["user_id"],)).fetchone()

    stats = {
        "total": booking_stats["total"] or 0,
        "pending": booking_stats["pending"] or 0,
        "accepted": booking_stats["accepted"] or 0,
        "completed": booking_stats["completed"] or 0,
        "reviews": total_reviews["total"] or 0
    }

    conn.close()

    return render_template(
        "customer_dashboard.html",
        technicians=technicians,
        stats=stats
    )


# =========================
# TECHNICIAN DASHBOARD
# =========================

@app.route("/technician-dashboard")
@login_required
def technician_dashboard():

    if session.get("role") != "technician":

        return redirect(url_for("home"))

    conn = get_connection()

    technician = conn.execute("""
        SELECT
            technicians.id,
            technicians.availability,
            COALESCE(AVG(reviews.rating), 0) AS average_rating,
            COUNT(reviews.id) AS total_reviews
        FROM technicians
        LEFT JOIN reviews
            ON technicians.id = reviews.technician_id
        WHERE technicians.user_id = ?
        GROUP BY technicians.id
    """, (session["user_id"],)).fetchone()

    reviews = []

    stats = {
        "total": 0,
        "pending": 0,
        "accepted": 0,
        "completed": 0,
        "rejected": 0
    }

    if technician:

        reviews = conn.execute("""
            SELECT
                reviews.rating,
                reviews.review,
                reviews.created_at,
                users.name AS customer_name
            FROM reviews
            JOIN users
                ON reviews.customer_id = users.id
            WHERE reviews.technician_id = ?
            ORDER BY reviews.id DESC
        """, (technician["id"],)).fetchall()

        booking_stats = conn.execute("""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'Pending' THEN 1 ELSE 0 END) AS pending,
                SUM(CASE WHEN status = 'Accepted' THEN 1 ELSE 0 END) AS accepted,
                SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END) AS completed,
                SUM(CASE WHEN status = 'Rejected' THEN 1 ELSE 0 END) AS rejected
            FROM bookings
            WHERE technician_id = ?
        """, (technician["id"],)).fetchone()

        stats = {
            "total": booking_stats["total"] or 0,
            "pending": booking_stats["pending"] or 0,
            "accepted": booking_stats["accepted"] or 0,
            "completed": booking_stats["completed"] or 0,
            "rejected": booking_stats["rejected"] or 0
        }

    conn.close()

    return render_template(
        "technician_dashboard.html",
        technician=technician,
        reviews=reviews,
        stats=stats
    )


# =========================
# TECHNICIAN PROFILE
# =========================

@app.route("/technician-profile", methods=["GET", "POST"])
@login_required
def technician_profile():

    if session.get("role") != "technician":

        return redirect(url_for("home"))

    conn = get_connection()

    if request.method == "POST":

        category = request.form.get("category", "")
        skills = request.form.get("skills", "").strip()
        experience = request.form.get("experience", 0)
        area = request.form.get("area", "").strip()
        charges = request.form.get("charges", 0)

        try:

            experience = int(experience)
            charges = float(charges)

            if not category or not skills or not area:

                flash(
                    "Please complete all required fields.",
                    "error"
                )

            elif experience < 0 or charges < 0:

                flash(
                    "Experience and charges cannot be negative.",
                    "error"
                )

            else:

                conn.execute("""
                    UPDATE technicians
                    SET category = ?,
                        skills = ?,
                        experience = ?,
                        area = ?,
                        charges = ?
                    WHERE user_id = ?
                """, (
                    category,
                    skills,
                    experience,
                    area,
                    charges,
                    session["user_id"]
                ))

                conn.commit()

                flash(
                    "Technician profile updated successfully!",
                    "success"
                )

        except ValueError:

            flash("Please enter valid numbers.", "error")

        finally:
            conn.close()

        return redirect(url_for("technician_profile"))

    profile = conn.execute("""
        SELECT *
        FROM technicians
        WHERE user_id = ?
    """, (session["user_id"],)).fetchone()

    conn.close()

    return render_template(
        "technician_profile.html",
        profile=profile
    )


# =========================
# UPDATE TECHNICIAN AVAILABILITY
# =========================

@app.route("/update-availability", methods=["POST"])
@login_required
def update_availability():

    if session.get("role") != "technician":

        return redirect(url_for("home"))

    availability = request.form.get("availability")

    allowed_status = [
        "Available",
        "Busy",
        "Unavailable"
    ]

    if availability not in allowed_status:

        flash("Invalid availability status.", "error")

        return redirect(url_for("technician_dashboard"))

    conn = get_connection()

    conn.execute("""
        UPDATE technicians
        SET availability = ?
        WHERE user_id = ?
    """, (
        availability,
        session["user_id"]
    ))

    conn.commit()
    conn.close()

    flash(
        "Availability updated successfully!",
        "success"
    )

    return redirect(url_for("technician_dashboard"))


# =========================
# TECHNICIAN SEARCH
# =========================

@app.route("/technician-search")
@login_required
def technician_search():

    if session.get("role") != "customer":

        return redirect(url_for("home"))

    category = request.args.get("category", "").strip()
    area = request.args.get("area", "").strip()

    conn = get_connection()

    query = """
        SELECT
            technicians.id,
            users.name,
            technicians.category,
            technicians.skills,
            technicians.experience,
            technicians.area,
            technicians.charges,
            technicians.availability,
            technicians.verified,
            CASE
                WHEN technician_presence.last_seen
                    >= datetime('now', '-90 seconds')
                THEN 1
                ELSE 0
            END AS is_online,
            COALESCE(AVG(reviews.rating), 0) AS average_rating,
            COUNT(reviews.id) AS total_reviews
        FROM technicians
        JOIN users
            ON technicians.user_id = users.id
        LEFT JOIN reviews
            ON technicians.id = reviews.technician_id
        LEFT JOIN technician_presence
            ON technicians.id = technician_presence.technician_id
        WHERE technicians.category IS NOT NULL
          AND technicians.verified = 1
    """

    params = []

    if category:

        query += " AND technicians.category = ?"

        params.append(category)

    if area:

        query += " AND technicians.area LIKE ?"

        params.append("%" + area + "%")

    query += """
        GROUP BY technicians.id
        ORDER BY
        CASE
            WHEN technicians.availability = 'Available' THEN 1
            WHEN technicians.availability = 'Busy' THEN 2
            ELSE 3
        END,
        average_rating DESC
    """

    technicians = conn.execute(
        query,
        params
    ).fetchall()

    conn.close()

    return render_template(
        "technician_search.html",
        technicians=technicians,
        selected_category=category,
        selected_area=area
    )


# =========================
# TECHNICIAN DETAILS
# =========================

@app.route("/technician/<int:technician_id>")
@login_required
def technician_details(technician_id):

    if session.get("role") != "customer":

        return redirect(url_for("home"))

    conn = get_connection()

    technician = conn.execute("""
        SELECT
            technicians.id,
            users.name,
            users.phone,
            users.email,
            technicians.category,
            technicians.skills,
            technicians.experience,
            technicians.area,
            technicians.charges,
            technicians.availability,
            technicians.verified,
            CASE
                WHEN technician_presence.last_seen
                    >= datetime('now', '-90 seconds')
                THEN 1
                ELSE 0
            END AS is_online,
            COALESCE(AVG(reviews.rating), 0) AS average_rating,
            COUNT(reviews.id) AS total_reviews
        FROM technicians
        JOIN users
            ON technicians.user_id = users.id
        LEFT JOIN reviews
            ON technicians.id = reviews.technician_id
        LEFT JOIN technician_presence
            ON technicians.id = technician_presence.technician_id
        WHERE technicians.id = ?
          AND technicians.verified = 1
        GROUP BY technicians.id
    """, (technician_id,)).fetchone()

    reviews = conn.execute("""
        SELECT
            reviews.rating,
            reviews.review,
            reviews.created_at,
            users.name AS customer_name
        FROM reviews
        JOIN users
            ON reviews.customer_id = users.id
        WHERE reviews.technician_id = ?
        ORDER BY reviews.id DESC
    """, (technician_id,)).fetchall()

    conn.close()

    if technician is None:

        flash("Technician not found.", "error")

        return redirect(url_for("technician_search"))

    return render_template(
        "technician_details.html",
        technician=technician,
        reviews=reviews
    )


# =========================
# CREATE TECHNICIAN BOOKING
# =========================

@app.route(
    "/book-technician/<int:technician_id>",
    methods=["GET", "POST"]
)
@login_required
def create_booking(technician_id):

    if session.get("role") != "customer":

        return redirect(url_for("home"))

    conn = get_connection()

    technician = conn.execute("""
        SELECT
            technicians.id,
            technicians.user_id,
            users.name,
            technicians.category,
            technicians.skills,
            technicians.experience,
            technicians.area,
            technicians.charges,
            technicians.availability,
            technicians.verified
        FROM technicians
        JOIN users
            ON technicians.user_id = users.id
        WHERE technicians.id = ?
    """, (technician_id,)).fetchone()

    if technician is None or technician["verified"] != 1:

        conn.close()

        flash(
            "This technician is not available for customer booking.",
            "error"
        )

        return redirect(url_for("technician_search"))

    if request.method == "POST":

        problem = request.form.get(
            "problem_description", ""
        ).strip()

        address = request.form.get(
            "service_address", ""
        ).strip()

        preferred_date = request.form.get(
            "preferred_date", ""
        )

        preferred_time = request.form.get(
            "preferred_time", ""
        )

        if not all([
            problem,
            address,
            preferred_date,
            preferred_time
        ]):

            conn.close()

            flash(
                "Please fill all booking details.",
                "error"
            )

            return redirect(url_for(
                "create_booking",
                technician_id=technician_id
            ))

        try:

            selected_date = date.fromisoformat(preferred_date)

            if selected_date < date.today():

                conn.close()

                flash(
                    "Please select today or a future date.",
                    "error"
                )

                return redirect(url_for(
                    "create_booking",
                    technician_id=technician_id
                ))

        except ValueError:

            conn.close()

            flash("Invalid booking date.", "error")

            return redirect(url_for(
                "create_booking",
                technician_id=technician_id
            ))

        if technician["availability"] != "Available":

            conn.close()

            flash(
                "This technician is currently not available.",
                "error"
            )

            return redirect(url_for("technician_search"))

        conn.execute("""
            INSERT INTO bookings (
                customer_id,
                technician_id,
                problem_description,
                service_address,
                preferred_date,
                preferred_time
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            session["user_id"],
            technician_id,
            problem,
            address,
            preferred_date,
            preferred_time
        ))

        add_notification(
            conn,
            technician["user_id"],
            (
                "New booking request received from "
                f"{session.get('name', 'a customer')}."
            ),
            "New Booking"
        )

        conn.commit()
        conn.close()

        flash(
            "Booking request submitted successfully!",
            "success"
        )

        return redirect(url_for("customer_dashboard"))

    conn.close()

    return render_template(
        "booking.html",
        technician=technician,
        today=date.today().isoformat()
    )


# =========================
# CUSTOMER MY BOOKINGS
# =========================

@app.route("/my-bookings")
@login_required
def my_bookings():

    if session.get("role") != "customer":

        return redirect(url_for("home"))

    conn = get_connection()

    bookings = conn.execute("""
        SELECT
            bookings.id,
            bookings.problem_description,
            bookings.service_address,
            bookings.preferred_date,
            bookings.preferred_time,
            bookings.status,
            technicians.category,
            users.name AS technician_name,
            reviews.id AS review_id,
            reviews.rating,
            reviews.review
        FROM bookings
        JOIN technicians
            ON bookings.technician_id = technicians.id
        JOIN users
            ON technicians.user_id = users.id
        LEFT JOIN reviews
            ON bookings.id = reviews.booking_id
        WHERE bookings.customer_id = ?
        ORDER BY bookings.id DESC
    """, (session["user_id"],)).fetchall()

    conn.close()

    return render_template(
        "my_bookings.html",
        bookings=bookings
    )


# =========================
# TECHNICIAN JOB REQUESTS
# =========================

@app.route("/job-requests")
@login_required
def job_requests():

    if session.get("role") != "technician":

        return redirect(url_for("home"))

    conn = get_connection()

    bookings = conn.execute("""
        SELECT
            bookings.id,
            bookings.problem_description,
            bookings.service_address,
            bookings.preferred_date,
            bookings.preferred_time,
            bookings.status,
            users.name AS customer_name,
            users.phone AS customer_phone
        FROM bookings
        JOIN users
            ON bookings.customer_id = users.id
        JOIN technicians
            ON bookings.technician_id = technicians.id
        WHERE technicians.user_id = ?
        ORDER BY bookings.id DESC
    """, (session["user_id"],)).fetchall()

    conn.close()

    return render_template(
        "job_requests.html",
        bookings=bookings
    )


# =========================
# UPDATE BOOKING STATUS
# =========================

@app.route(
    "/update-booking/<int:booking_id>",
    methods=["POST"]
)
@login_required
def update_booking(booking_id):

    if session.get("role") != "technician":

        return redirect(url_for("home"))

    status = request.form.get("status")

    if status not in [
        "Accepted",
        "Rejected",
        "Completed"
    ]:

        flash("Invalid booking status.", "error")

        return redirect(url_for("job_requests"))

    conn = get_connection()

    booking = conn.execute("""
        SELECT bookings.id, bookings.customer_id
        FROM bookings
        JOIN technicians
            ON bookings.technician_id = technicians.id
        WHERE bookings.id = ?
          AND technicians.user_id = ?
    """, (
        booking_id,
        session["user_id"]
    )).fetchone()

    if booking is None:

        conn.close()

        flash("Booking not found.", "error")

        return redirect(url_for("job_requests"))

    conn.execute("""
        UPDATE bookings
        SET status = ?
        WHERE id = ?
    """, (
        status,
        booking_id
    ))

    add_notification(
        conn,
        booking["customer_id"],
        (
            f"Your booking #{booking_id} has been "
            f"{status.lower()} by the technician."
        ),
        "Booking Update"
    )

    conn.commit()
    conn.close()

    flash(
        "Booking status updated successfully!",
        "success"
    )

    return redirect(url_for("job_requests"))


# =========================
# CUSTOMER SUBMIT REVIEW
# =========================

@app.route(
    "/submit-review/<int:booking_id>",
    methods=["POST"]
)
@login_required
def submit_review(booking_id):

    if session.get("role") != "customer":

        return redirect(url_for("home"))

    rating = request.form.get("rating", type=int)
    review = request.form.get("review", "").strip()

    if rating is None or rating < 1 or rating > 5:

        flash("Please select a valid rating.", "error")

        return redirect(url_for("my_bookings"))

    conn = get_connection()

    booking = conn.execute("""
        SELECT
            bookings.id,
            bookings.technician_id,
            technicians.user_id AS technician_user_id
        FROM bookings
        JOIN technicians
            ON bookings.technician_id = technicians.id
        WHERE bookings.id = ?
          AND customer_id = ?
          AND status = 'Completed'
    """, (
        booking_id,
        session["user_id"]
    )).fetchone()

    if booking is None:

        conn.close()

        flash(
            "Only your completed bookings can be reviewed.",
            "error"
        )

        return redirect(url_for("my_bookings"))

    existing_review = conn.execute("""
        SELECT id
        FROM reviews
        WHERE booking_id = ?
    """, (booking_id,)).fetchone()

    if existing_review:

        conn.close()

        flash(
            "You have already reviewed this booking.",
            "error"
        )

        return redirect(url_for("my_bookings"))

    conn.execute("""
        INSERT INTO reviews (
            booking_id,
            customer_id,
            technician_id,
            rating,
            review
        )
        VALUES (?, ?, ?, ?, ?)
    """, (
        booking_id,
        session["user_id"],
        booking["technician_id"],
        rating,
        review
    ))

    add_notification(
        conn,
        booking["technician_user_id"],
        (
            f"{session.get('name', 'A customer')} submitted "
            f"a {rating}-star review for your service."
        ),
        "New Review"
    )

    conn.commit()
    conn.close()

    flash(
        "Thank you! Your review has been submitted.",
        "success"
    )

    return redirect(url_for("my_bookings"))


# =========================
# NOTIFICATIONS PAGE
# =========================

@app.route("/notifications")
@login_required
def notifications():

    conn = get_connection()

    notification_list = conn.execute("""
        SELECT
            id,
            message,
            notification_type,
            is_read,
            created_at
        FROM notifications
        WHERE user_id = ?
        ORDER BY id DESC
    """, (session["user_id"],)).fetchall()

    unread_count = conn.execute("""
        SELECT COUNT(*) AS total
        FROM notifications
        WHERE user_id = ? AND is_read = 0
    """, (session["user_id"],)).fetchone()["total"]

    conn.close()

    return render_template(
        "notifications.html",
        notifications=notification_list,
        unread_count=unread_count
    )


# =========================
# MARK ONE NOTIFICATION READ
# =========================

@app.route(
    "/mark-notification-read/<int:notification_id>",
    methods=["POST"]
)
@login_required
def mark_notification_read(notification_id):

    conn = get_connection()

    conn.execute("""
        UPDATE notifications
        SET is_read = 1
        WHERE id = ? AND user_id = ?
    """, (
        notification_id,
        session["user_id"]
    ))

    conn.commit()
    conn.close()

    flash(
        "Notification marked as read.",
        "success"
    )

    return redirect(url_for("notifications"))


# =========================
# MARK ALL NOTIFICATIONS READ
# =========================

@app.route(
    "/mark-all-notifications-read",
    methods=["POST"]
)
@login_required
def mark_all_notifications_read():

    conn = get_connection()

    conn.execute("""
        UPDATE notifications
        SET is_read = 1
        WHERE user_id = ? AND is_read = 0
    """, (session["user_id"],))

    conn.commit()
    conn.close()

    flash(
        "All notifications marked as read.",
        "success"
    )

    return redirect(url_for("notifications"))


# =========================
# CUSTOMER PROFILE
# =========================

@app.route("/customer-profile", methods=["GET", "POST"])
@login_required
def customer_profile():

    if session.get("role") != "customer":

        return redirect(url_for("home"))

    conn = get_connection()

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()

        current_password = request.form.get(
            "current_password", ""
        )

        new_password = request.form.get(
            "new_password", ""
        )

        if not name or not phone:

            flash(
                "Name and phone number are required.",
                "error"
            )

        else:

            user = conn.execute("""
                SELECT password
                FROM users
                WHERE id = ?
            """, (session["user_id"],)).fetchone()

            if new_password:

                if (
                    not current_password
                    or not check_password_hash(
                        user["password"],
                        current_password
                    )
                ):

                    flash(
                        "Current password is incorrect.",
                        "error"
                    )

                elif len(new_password) < 6:

                    flash(
                        "New password must contain at least 6 characters.",
                        "error"
                    )

                else:

                    hashed_password = generate_password_hash(
                        new_password
                    )

                    conn.execute("""
                        UPDATE users
                        SET name = ?, phone = ?, password = ?
                        WHERE id = ?
                    """, (
                        name,
                        phone,
                        hashed_password,
                        session["user_id"]
                    ))

                    session["name"] = name

                    flash(
                        "Profile and password updated successfully!",
                        "success"
                    )

            else:

                conn.execute("""
                    UPDATE users
                    SET name = ?, phone = ?
                    WHERE id = ?
                """, (
                    name,
                    phone,
                    session["user_id"]
                ))

                session["name"] = name

                flash(
                    "Profile updated successfully!",
                    "success"
                )

            conn.commit()

    customer = conn.execute("""
        SELECT id, name, email, phone
        FROM users
        WHERE id = ?
    """, (session["user_id"],)).fetchone()

    conn.close()

    return render_template(
        "customer_profile.html",
        customer=customer
    )


# =========================
# TECHNICIAN VERIFICATION
# =========================

@app.route(
    "/technician-verification",
    methods=["GET", "POST"]
)
@login_required
def technician_verification():

    if session.get("role") != "technician":

        return redirect(url_for("home"))

    conn = get_connection()

    technician = conn.execute("""
        SELECT
            id,
            verification_document,
            verification_status,
            verification_note,
            verification_submitted_at,
            verification_reviewed_at,
            verified
        FROM technicians
        WHERE user_id = ?
    """, (session["user_id"],)).fetchone()

    if technician is None:

        conn.close()

        flash(
            "Technician profile not found.",
            "error"
        )

        return redirect(url_for("technician_dashboard"))

    if request.method == "POST":

        if technician["verification_status"] == "Approved":

            conn.close()

            flash(
                "Your verification is already approved.",
                "success"
            )

            return redirect(url_for("technician_verification"))

        uploaded_file = request.files.get(
            "verification_document"
        )

        if not uploaded_file or not uploaded_file.filename:

            conn.close()

            flash(
                "Please choose an ID proof file.",
                "error"
            )

            return redirect(url_for("technician_verification"))

        original_name = secure_filename(
            uploaded_file.filename
        )

        if (
            not original_name
            or not allowed_verification_file(original_name)
        ):

            conn.close()

            flash(
                "Only PDF, PNG, JPG or JPEG files are allowed.",
                "error"
            )

            return redirect(url_for("technician_verification"))

        extension = original_name.rsplit(".", 1)[1].lower()

        stored_name = (
            f"technician_{technician['id']}_"
            f"{uuid.uuid4().hex}.{extension}"
        )

        destination = os.path.join(
            UPLOAD_FOLDER,
            stored_name
        )

        try:

            uploaded_file.save(destination)

            conn.execute("""
                UPDATE technicians
                SET verification_document = ?,
                    verification_status = 'Pending',
                    verification_note = NULL,
                    verification_submitted_at = CURRENT_TIMESTAMP,
                    verification_reviewed_at = NULL,
                    verified = 0
                WHERE user_id = ?
            """, (
                stored_name,
                session["user_id"]
            ))

            conn.commit()

            flash(
                "ID proof submitted. Your request is waiting for admin review.",
                "success"
            )

        except Exception:

            conn.rollback()

            if os.path.exists(destination):
                os.remove(destination)

            flash(
                "Could not upload the document. Please try again.",
                "error"
            )

        finally:
            conn.close()

        return redirect(url_for("technician_verification"))

    conn.close()

    return render_template(
        "technician_verification.html",
        technician=technician
    )


# =========================
# ADMIN VERIFICATION DASHBOARD
# =========================

@app.route("/admin/verifications")
@admin_required
def admin_verification_dashboard():

    conn = get_connection()

    requests_list = conn.execute("""
        SELECT
            technicians.id AS technician_id,
            technicians.verification_status,
            technicians.verification_note,
            technicians.verification_submitted_at,
            technicians.verification_reviewed_at,
            users.name,
            users.email,
            users.phone,
            technicians.category,
            technicians.area,
            technicians.experience
        FROM technicians
        JOIN users
            ON technicians.user_id = users.id
        WHERE technicians.verification_status
            IN ('Pending', 'Approved', 'Rejected')
        ORDER BY
            CASE
                WHEN technicians.verification_status = 'Pending'
                THEN 0
                ELSE 1
            END,
            technicians.verification_submitted_at DESC
    """).fetchall()

    conn.close()

    return render_template(
        "admin_dashboard.html",
        requests_list=requests_list
    )


# =========================
# ADMIN VERIFICATION DOCUMENT
# =========================

@app.route(
    "/admin/verification-document/<int:technician_id>"
)
@admin_required
def admin_verification_document(technician_id):

    conn = get_connection()

    record = conn.execute("""
        SELECT verification_document
        FROM technicians
        WHERE id = ?
    """, (technician_id,)).fetchone()

    conn.close()

    if not record or not record["verification_document"]:

        abort(404)

    filename = os.path.basename(
        record["verification_document"]
    )

    return send_from_directory(
        UPLOAD_FOLDER,
        filename,
        as_attachment=False
    )


# =========================
# ADMIN REVIEW VERIFICATION
# =========================

@app.route(
    "/admin/review-verification/<int:technician_id>",
    methods=["POST"]
)
@admin_required
def review_technician_verification(technician_id):

    action = request.form.get(
        "action", ""
    ).strip().lower()

    note = request.form.get(
        "note", ""
    ).strip()

    if action not in ["approve", "reject"]:

        flash(
            "Invalid verification action.",
            "error"
        )

        return redirect(
            url_for("admin_verification_dashboard")
        )

    if action == "reject" and not note:

        flash(
            "Please enter a reason when rejecting a verification request.",
            "error"
        )

        return redirect(
            url_for("admin_verification_dashboard")
        )

    conn = get_connection()

    technician = conn.execute("""
        SELECT user_id, verification_status
        FROM technicians
        WHERE id = ?
    """, (technician_id,)).fetchone()

    if technician is None:

        conn.close()

        flash(
            "Technician request not found.",
            "error"
        )

        return redirect(
            url_for("admin_verification_dashboard")
        )

    if technician["verification_status"] != "Pending":

        conn.close()

        flash(
            "Only pending verification requests can be reviewed.",
            "error"
        )

        return redirect(
            url_for("admin_verification_dashboard")
        )

    if action == "approve":

        status = "Approved"
        verified = 1

        notification_message = (
            "Your IT Dost technician verification has been approved."
        )

        notification_type = "Verification Approved"
        review_note = "Approved by admin."

    else:

        status = "Rejected"
        verified = 0

        notification_message = (
            "Your IT Dost technician verification was rejected. "
            f"Reason: {note}"
        )

        notification_type = "Verification Rejected"
        review_note = note

    conn.execute("""
        UPDATE technicians
        SET verification_status = ?,
            verified = ?,
            verification_note = ?,
            verification_reviewed_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (
        status,
        verified,
        review_note,
        technician_id
    ))

    add_notification(
        conn,
        technician["user_id"],
        notification_message,
        notification_type
    )

    conn.commit()
    conn.close()

    flash(
        f"Technician verification {status.lower()}.",
        "success"
    )

    return redirect(
        url_for("admin_verification_dashboard")
    )


# =========================
# FILE SIZE ERROR HANDLER
# =========================

@app.errorhandler(413)
def uploaded_file_too_large(error):

    flash(
        "File is too large. Maximum allowed size is 5 MB.",
        "error"
    )

    return redirect(
        url_for("technician_verification")
    )


# =========================
# CHAT SYSTEM
# =========================

@app.route("/start-chat/<int:technician_id>")
@login_required
def start_chat(technician_id):

    if session.get("role") != "customer":

        flash(
            "Only customers can start a new technician chat.",
            "error"
        )

        return redirect(url_for("home"))

    conn = get_connection()

    technician = conn.execute("""
        SELECT id, user_id
        FROM technicians
        WHERE id = ? AND verified = 1
    """, (technician_id,)).fetchone()

    if technician is None:

        conn.close()

        flash(
            "Verified technician not found.",
            "error"
        )

        return redirect(url_for("technician_search"))

    conn.execute("""
        INSERT OR IGNORE INTO chat_conversations
            (customer_id, technician_id)
        VALUES (?, ?)
    """, (
        session["user_id"],
        technician_id
    ))

    conversation = conn.execute("""
        SELECT id
        FROM chat_conversations
        WHERE customer_id = ?
          AND technician_id = ?
    """, (
        session["user_id"],
        technician_id
    )).fetchone()

    conn.commit()
    conn.close()

    return redirect(
        url_for(
            "chat_room",
            conversation_id=conversation["id"]
        )
    )


# =========================
# MY CHATS
# =========================

@app.route("/my-chats")
@login_required
def my_chats():

    role = session.get("role")

    if role not in ["customer", "technician"]:

        flash(
            "Chat is not available for this account.",
            "error"
        )

        return redirect(url_for("home"))

    conn = get_connection()

    if role == "customer":

        conversations = conn.execute("""
            SELECT
                conversations.id,
                conversations.updated_at,
                users.name AS other_name,
                technicians.category AS technician_category,
                (
                    SELECT message
                    FROM chat_messages
                    WHERE conversation_id = conversations.id
                    ORDER BY id DESC
                    LIMIT 1
                ) AS last_message,
                (
                    SELECT COUNT(*)
                    FROM chat_messages
                    WHERE conversation_id = conversations.id
                      AND is_read = 0
                      AND sender_id != ?
                ) AS unread_count
            FROM chat_conversations AS conversations
            JOIN technicians
                ON conversations.technician_id = technicians.id
            JOIN users
                ON technicians.user_id = users.id
            WHERE conversations.customer_id = ?
            ORDER BY
                conversations.updated_at DESC,
                conversations.id DESC
        """, (
            session["user_id"],
            session["user_id"]
        )).fetchall()

    else:

        conversations = conn.execute("""
            SELECT
                conversations.id,
                conversations.updated_at,
                users.name AS other_name,
                'Customer' AS technician_category,
                (
                    SELECT message
                    FROM chat_messages
                    WHERE conversation_id = conversations.id
                    ORDER BY id DESC
                    LIMIT 1
                ) AS last_message,
                (
                    SELECT COUNT(*)
                    FROM chat_messages
                    WHERE conversation_id = conversations.id
                      AND is_read = 0
                      AND sender_id != ?
                ) AS unread_count
            FROM chat_conversations AS conversations
            JOIN users
                ON conversations.customer_id = users.id
            JOIN technicians
                ON conversations.technician_id = technicians.id
            WHERE technicians.user_id = ?
            ORDER BY
                conversations.updated_at DESC,
                conversations.id DESC
        """, (
            session["user_id"],
            session["user_id"]
        )).fetchall()

    conn.close()

    return render_template(
        "my_chats.html",
        conversations=conversations
    )


# =========================
# CHAT ROOM
# =========================

@app.route(
    "/chat/<int:conversation_id>",
    methods=["GET", "POST"]
)
@login_required
def chat_room(conversation_id):

    if session.get("role") not in [
        "customer",
        "technician"
    ]:

        flash(
            "Chat is not available for this account.",
            "error"
        )

        return redirect(url_for("home"))

    conn = get_connection()

    conversation = conn.execute("""
        SELECT
            conversations.id,
            conversations.customer_id,
            conversations.technician_id,
            customer.name AS customer_name,
            technician_user.name AS technician_name,
            technicians.user_id AS technician_user_id
        FROM chat_conversations AS conversations
        JOIN users AS customer
            ON conversations.customer_id = customer.id
        JOIN technicians
            ON conversations.technician_id = technicians.id
        JOIN users AS technician_user
            ON technicians.user_id = technician_user.id
        WHERE conversations.id = ?
    """, (conversation_id,)).fetchone()

    if conversation is None:

        conn.close()

        abort(404)

    current_user_id = session["user_id"]

    is_customer = (
        session.get("role") == "customer"
        and conversation["customer_id"] == current_user_id
    )

    is_technician = (
        session.get("role") == "technician"
        and conversation["technician_user_id"] == current_user_id
    )

    if not (is_customer or is_technician):

        conn.close()

        abort(403)

    if request.method == "POST":

        message = request.form.get(
            "message", ""
        ).strip()

        if not message:

            flash(
                "Please enter a message.",
                "error"
            )

        elif len(message) > 2000:

            flash(
                "Message cannot exceed 2000 characters.",
                "error"
            )

        else:

            recipient_id = (
                conversation["technician_user_id"]
                if is_customer
                else conversation["customer_id"]
            )

            conn.execute("""
                INSERT INTO chat_messages
                    (conversation_id, sender_id, message)
                VALUES (?, ?, ?)
            """, (
                conversation_id,
                current_user_id,
                message
            ))

            conn.execute("""
                UPDATE chat_conversations
                SET updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (conversation_id,))

            add_notification(
                conn,
                recipient_id,
                (
                    "New chat message from "
                    f"{session.get('name', 'a user')}."
                ),
                "New Chat Message"
            )

            conn.commit()

    conn.execute("""
        UPDATE chat_messages
        SET is_read = 1
        WHERE conversation_id = ?
          AND sender_id != ?
    """, (
        conversation_id,
        current_user_id
    ))

    conn.commit()

    messages = conn.execute("""
        SELECT
            chat_messages.id,
            chat_messages.sender_id,
            chat_messages.message,
            chat_messages.is_read,
            chat_messages.created_at,
            users.name AS sender_name
        FROM chat_messages
        JOIN users
            ON chat_messages.sender_id = users.id
        WHERE chat_messages.conversation_id = ?
        ORDER BY chat_messages.id ASC
    """, (conversation_id,)).fetchall()

    other_name = (
        conversation["technician_name"]
        if is_customer
        else conversation["customer_name"]
    )

    conn.close()

    return render_template(
        "chat_room.html",
        conversation=conversation,
        messages=messages,
        other_name=other_name
    )


# =========================
# LOGOUT
# =========================

@app.route("/logout")
@login_required
def logout():

    session.clear()

    flash(
        "You have logged out successfully.",
        "success"
    )

    return redirect(url_for("login"))


# =========================
# RUN APPLICATION
# =========================

if __name__ == "__main__":

    app.run(debug=True)
