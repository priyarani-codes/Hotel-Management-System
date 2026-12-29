import os
import sqlite3
import math
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, send_file
from io import BytesIO
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, timedelta
from database.db import init_db
from openai import OpenAI
from dotenv import load_dotenv
from flask_wtf.csrf import CSRFProtect
# ---------------------------------
load_dotenv()

# APP CONFIGURATION
# ---------------------------------

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=os.getenv('SESSION_COOKIE_SECURE', 'False').lower() == 'true'
)

csrf = CSRFProtect(app)
@app.after_request
def add_no_cache_headers(response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "hotel.db")


def get_db_connection():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    return connection


# ---------------------------------
# LOGIN DECORATORS
# ---------------------------------

def login_required(route_function):
    @wraps(route_function)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please login first.", "warning")
            return redirect(url_for("login"))
        return route_function(*args, **kwargs)
    return wrapper


def manager_required(route_function):
    @wraps(route_function)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))

        if session.get("role") != "Manager":
            flash("Only Manager can access this page.", "danger")
            return redirect(url_for("dashboard"))

        return route_function(*args, **kwargs)
    return wrapper



def roles_required(*allowed_roles):
    def decorator(route_function):
        @wraps(route_function)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                flash("Please login first.", "warning")
                return redirect(url_for("login"))

            if session.get("role") not in allowed_roles:
                flash("You do not have permission to access this page.", "danger")
                return redirect(url_for("dashboard"))

            return route_function(*args, **kwargs)

        return wrapper
    return decorator

# ---------------------------------
# HOME
# ---------------------------------

@app.route("/")
def home():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


# ---------------------------------
# LOGIN
# ---------------------------------

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        from werkzeug.security import check_password_hash

        connection = get_db_connection()

        user = connection.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()

        connection.close()

        if user and check_password_hash(user["password"], password):
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]

            flash("Login successful!", "success")
            return redirect(url_for("dashboard"))

        flash("Invalid username or password.", "danger")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


# ---------------------------------
# DASHBOARD
# ---------------------------------

# ---------------------------------
# USER MANAGEMENT
# ---------------------------------

@app.route("/manage-users", methods=["GET", "POST"])
@login_required
@manager_required
def manage_users():
    connection = get_db_connection()

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        role = request.form.get("role", "").strip()
        staff_id = request.form.get("staff_id", "").strip()

        allowed_roles = ["Receptionist", "Accountant", "Staff"]

        if not username or len(username) < 3:
            flash("Username must contain at least 3 characters.", "danger")
        elif len(password) < 8:
            flash("Password must contain at least 8 characters.", "danger")
        elif role not in allowed_roles:
            flash("Please select a valid role.", "danger")
        elif role == "Staff" and not staff_id:
            flash("Please select an employee for the Staff account.", "danger")
        else:
            try:
                if role == "Staff":
                    employee = connection.execute(
                        "SELECT id FROM staff WHERE id = ?",
                        (staff_id,)
                    ).fetchone()

                    if not employee:
                        flash("Selected employee does not exist.", "danger")
                        connection.close()
                        return redirect(url_for("manage_users"))

                    linked = connection.execute(
                        "SELECT id FROM users WHERE staff_id = ?",
                        (staff_id,)
                    ).fetchone()

                    if linked:
                        flash("This employee already has a Staff account.", "danger")
                        connection.close()
                        return redirect(url_for("manage_users"))

                else:
                    staff_id = None

                connection.execute(
                    """
                    INSERT INTO users (username, password, role, staff_id)
                    VALUES (?, ?, ?, ?)
                    """,
                    (username, generate_password_hash(password), role, staff_id)
                )
                connection.commit()
                flash("User account created successfully.", "success")

            except sqlite3.IntegrityError:
                flash("Username or employee account already exists.", "danger")

        connection.close()
        return redirect(url_for("manage_users"))

    users = connection.execute(
        """
        SELECT users.id, users.username, users.role,
               staff.name AS staff_name
        FROM users
        LEFT JOIN staff ON users.staff_id = staff.id
        ORDER BY users.id
        """
    ).fetchall()

    staff_members = connection.execute(
        """
        SELECT id, name, position
        FROM staff
        WHERE id NOT IN (
            SELECT staff_id FROM users WHERE staff_id IS NOT NULL
        )
        ORDER BY name
        """
    ).fetchall()

    connection.close()
    return render_template(
        "manage_users.html",
        users=users,
        staff_members=staff_members
    )

@app.route("/dashboard")
@login_required
def dashboard():
    current_role = session.get("role")

    if current_role == "Staff":
        return redirect(url_for("staff_tasks"))

    if current_role == "Receptionist":
        return redirect(url_for("booking"))

    if current_role == "Accountant":
        return redirect(url_for("reports"))

    connection = get_db_connection()

    rooms = connection.execute(
        "SELECT COUNT(*) AS total FROM rooms"
    ).fetchone()["total"]

    customers = connection.execute(
        "SELECT COUNT(*) AS total FROM customers"
    ).fetchone()["total"]

    bookings = connection.execute(
        "SELECT COUNT(*) AS total FROM bookings"
    ).fetchone()["total"]

    staff = connection.execute(
        "SELECT COUNT(*) AS total FROM staff"
    ).fetchone()["total"]

    connection.close()

    return render_template(
        "dashboard.html",
        rooms=rooms,
        customers=customers,
        bookings=bookings,
        staff=staff
    )


# ---------------------------------
# ROOMS
# ---------------------------------

@app.route("/rooms", methods=["GET", "POST"])
@roles_required("Manager", "Receptionist")
def rooms():
    connection = get_db_connection()

    if request.method == "POST":
        room_number = request.form.get("room_number", "").strip()
        room_type = request.form.get("room_type", "").strip()
        price = request.form.get("price", "0")
        capacity = request.form.get("capacity", "1")

        try:
            price = float(price)
            capacity = int(capacity)

            if (
                not room_number
                or not room_type
                or price < 0
                or capacity < 1
                or not math.isfinite(price)
            ):
                raise ValueError

            connection.execute(
                """INSERT INTO rooms
                (room_number, room_type, price, capacity, status)
                VALUES (?, ?, ?, ?, ?)""",
                (room_number, room_type, price, capacity, "Available")
            )

            connection.commit()
            flash("Room added successfully!", "success")

        except sqlite3.IntegrityError:
            flash("Room number already exists.", "danger")

        except (ValueError, TypeError):
            flash("Please enter valid room details.", "danger")

        finally:
            connection.close()

        return redirect(url_for("rooms"))

    room_list = connection.execute(
        "SELECT * FROM rooms ORDER BY room_number"
    ).fetchall()

    connection.close()

    return render_template("rooms.html", rooms=room_list)


# ---------------------------------
# CUSTOMERS
# ---------------------------------

@app.route("/customers", methods=["GET", "POST"])
@roles_required("Manager", "Receptionist")
def customers():
    connection = get_db_connection()

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip()
        address = request.form.get("address", "").strip()
        id_proof = request.form.get("id_proof", "").strip()

        if not name or not phone:
            flash("Customer name and phone are required.", "danger")
        else:
            connection.execute(
                """INSERT INTO customers
                (name, phone, email, address, id_proof)
                VALUES (?, ?, ?, ?, ?)""",
                (name, phone, email, address, id_proof)
            )

            connection.commit()
            flash("Customer added successfully!", "success")

        connection.close()
        return redirect(url_for("customers"))

    customer_list = connection.execute(
        "SELECT * FROM customers ORDER BY id DESC"
    ).fetchall()

    connection.close()

    return render_template("customers.html", customers=customer_list)


# ---------------------------------
# BOOKING
# ---------------------------------

@app.route("/booking", methods=["GET", "POST"])
@roles_required("Manager", "Receptionist")
def booking():
    connection = get_db_connection()

    if request.method == "POST":
        customer_id = request.form.get("customer_id")
        room_id = request.form.get("room_id")
        check_in = request.form.get("check_in")
        check_out = request.form.get("check_out")
        guests = request.form.get("guests", "1")

        try:
            guests = int(guests)

            if not check_in or not check_out:
                raise ValueError

            start_date = datetime.strptime(check_in, "%Y-%m-%d")
            end_date = datetime.strptime(check_out, "%Y-%m-%d")

            if end_date <= start_date or guests < 1:
                raise ValueError

            room = connection.execute(
                "SELECT * FROM rooms WHERE id = ?",
                (room_id,)
            ).fetchone()

            if not room or guests > room["capacity"]:
                flash("Invalid room or guest capacity exceeded.", "danger")

            else:
                conflict = connection.execute(
                    """SELECT id FROM bookings
                    WHERE room_id = ?
                    AND status NOT IN ('Cancelled', 'Checked-out')
                    AND check_in < ?
                    AND check_out > ?""",
                    (room_id, check_out, check_in)
                ).fetchone()

                if conflict:
                    flash("Room is not available for these dates.", "danger")

                else:
                    connection.execute(
                        """INSERT INTO bookings
                        (customer_id, room_id, check_in, check_out,
                         guests, status, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (
                            customer_id,
                            room_id,
                            check_in,
                            check_out,
                            guests,
                            "Confirmed",
                            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        )
                    )

                    connection.commit()
                    flash("Booking created successfully!", "success")

        except (ValueError, TypeError):
            flash("Please enter valid booking details and dates.", "danger")

        connection.close()
        return redirect(url_for("booking"))

    booking_list = connection.execute(
        """SELECT bookings.*, customers.name AS customer_name,
        rooms.room_number, rooms.room_type
        FROM bookings
        JOIN customers ON bookings.customer_id = customers.id
        JOIN rooms ON bookings.room_id = rooms.id
        ORDER BY bookings.id DESC"""
    ).fetchall()

    customer_list = connection.execute(
        "SELECT * FROM customers ORDER BY name"
    ).fetchall()

    room_list = connection.execute(
        "SELECT * FROM rooms ORDER BY room_number"
    ).fetchall()

    connection.close()

    return render_template(
        "booking.html",
        bookings=booking_list,
        customers=customer_list,
        rooms=room_list
    )


@app.route("/cancel-booking/<int:booking_id>", methods=["POST"])
@roles_required("Manager", "Receptionist")
def cancel_booking(booking_id):
    connection = get_db_connection()

    booking_record = connection.execute(
        "SELECT * FROM bookings WHERE id = ?",
        (booking_id,)
    ).fetchone()

    if booking_record and booking_record["status"] not in [
        "Cancelled", "Checked-in", "Checked-out"
    ]:
        connection.execute(
            "UPDATE bookings SET status = 'Cancelled' WHERE id = ?",
            (booking_id,)
        )

        connection.commit()
        flash("Booking cancelled successfully.", "success")

    else:
        flash("This booking cannot be cancelled.", "danger")

    connection.close()
    return redirect(url_for("booking"))


# ---------------------------------
# CHECK-IN / CHECK-OUT
# ---------------------------------

@app.route("/checkin")
@roles_required("Manager", "Receptionist")
def checkin():
    connection = get_db_connection()

    booking_list = connection.execute(
        """SELECT bookings.*, customers.name AS customer_name,
        rooms.room_number
        FROM bookings
        JOIN customers ON bookings.customer_id = customers.id
        JOIN rooms ON bookings.room_id = rooms.id
        ORDER BY bookings.id DESC"""
    ).fetchall()

    connection.close()

    return render_template("checkin.html", bookings=booking_list)


@app.route("/check-in/<int:booking_id>", methods=["POST"])
@roles_required("Manager", "Receptionist")
def check_in(booking_id):
    connection = get_db_connection()

    booking_record = connection.execute(
        "SELECT * FROM bookings WHERE id = ?",
        (booking_id,)
    ).fetchone()

    if not booking_record or booking_record["status"] != "Confirmed":
        flash("This booking is not available for check-in.", "danger")

    else:
        connection.execute(
            "UPDATE bookings SET status = 'Checked-in' WHERE id = ?",
            (booking_id,)
        )

        connection.execute(
            "UPDATE rooms SET status = 'Occupied' WHERE id = ?",
            (booking_record["room_id"],)
        )

        connection.commit()
        flash("Guest checked in successfully!", "success")

    connection.close()
    return redirect(url_for("checkin"))


@app.route("/check-out/<int:booking_id>", methods=["POST"])
@roles_required("Manager", "Receptionist")
def check_out(booking_id):
    connection = get_db_connection()

    booking_record = connection.execute(
        "SELECT * FROM bookings WHERE id = ?",
        (booking_id,)
    ).fetchone()

    if not booking_record or booking_record["status"] != "Checked-in":
        flash("This booking is not available for check-out.", "danger")

    else:
        connection.execute(
            "UPDATE bookings SET status = 'Checked-out' WHERE id = ?",
            (booking_id,)
        )

        connection.execute(
            "UPDATE rooms SET status = 'Available' WHERE id = ?",
            (booking_record["room_id"],)
        )

        connection.commit()
        flash("Guest checked out successfully!", "success")

    connection.close()
    return redirect(url_for("checkin"))


# ---------------------------------
# STAFF MANAGEMENT
# ---------------------------------

@app.route("/staff", methods=["GET", "POST"])
@roles_required("Manager")
def staff():
    connection = get_db_connection()

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        position = request.form.get("position", "").strip()
        salary = request.form.get("salary", "0")
        joining_date = request.form.get("joining_date", "")

        try:
            salary = float(salary)

            if (
                not name
                or not position
                or salary < 0
                or not math.isfinite(salary)
            ):
                raise ValueError

            connection.execute(
                """INSERT INTO staff
                (name, phone, position, salary, joining_date)
                VALUES (?, ?, ?, ?, ?)""",
                (name, phone, position, salary, joining_date)
            )

            connection.commit()
            flash("Staff member added successfully!", "success")

        except (ValueError, TypeError):
            flash("Please enter valid staff details.", "danger")

        finally:
            connection.close()

        return redirect(url_for("staff"))

    search = request.args.get("search", "").strip()
    position_filter = request.args.get("position", "").strip()

    query = "SELECT * FROM staff WHERE 1=1"
    parameters = []

    if search:
        query += " AND (name LIKE ? OR phone LIKE ? OR position LIKE ?)"
        search_value = f"%{search}%"
        parameters.extend([search_value, search_value, search_value])

    if position_filter:
        query += " AND position = ?"
        parameters.append(position_filter)

    query += " ORDER BY id DESC"

    staff_list = connection.execute(
        query, parameters
    ).fetchall()

    # Total staff count
    total_staff = connection.execute(
        "SELECT COUNT(*) AS total FROM staff"
    ).fetchone()["total"]

    # Total salary
    total_salary = connection.execute(
        "SELECT COALESCE(SUM(salary), 0) AS total FROM staff"
    ).fetchone()["total"]

    # Staff position summary
    position_rows = connection.execute(
        """SELECT position, COUNT(*) AS total
        FROM staff
        GROUP BY position
        ORDER BY position"""
    ).fetchall()

    position_summary = {
        row["position"]: row["total"]
        for row in position_rows
    }

    connection.close()

    return render_template(
        "staff.html",
        staff=staff_list,
        search=search,
        position_filter=position_filter,
        total_staff=total_staff,
        total_salary=total_salary,
        position_summary=position_summary
    )


@app.route("/edit-staff/<int:staff_id>", methods=["POST"])
@roles_required("Manager")
def edit_staff(staff_id):
    name = request.form.get("name", "").strip()
    phone = request.form.get("phone", "").strip()
    position = request.form.get("position", "").strip()
    salary = request.form.get("salary", "0")
    joining_date = request.form.get("joining_date", "")

    try:
        salary = float(salary)

        if (
            not name
            or not position
            or salary < 0
            or not math.isfinite(salary)
        ):
            raise ValueError

        connection = get_db_connection()

        cursor = connection.execute(
            """UPDATE staff
            SET name = ?, phone = ?, position = ?,
                salary = ?, joining_date = ?
            WHERE id = ?""",
            (name, phone, position, salary, joining_date, staff_id)
        )

        connection.commit()

        if cursor.rowcount:
            flash("Staff details updated successfully!", "success")
        else:
            flash("Staff member not found.", "warning")

        connection.close()

    except (ValueError, TypeError):
        flash("Please enter valid staff details.", "danger")

    return redirect(url_for("staff"))


@app.route("/delete-staff/<int:staff_id>", methods=["POST"])
@roles_required("Manager")
def delete_staff(staff_id):
    connection = get_db_connection()

    cursor = connection.execute(
        "DELETE FROM staff WHERE id = ?",
        (staff_id,)
    )

    connection.commit()
    connection.close()

    if cursor.rowcount:
        flash("Staff member deleted successfully.", "success")
    else:
        flash("Staff member not found.", "warning")

    return redirect(url_for("staff"))

# ---------------------------------
# STAFF TASK MANAGEMENT
# ---------------------------------

@app.route("/staff-tasks", methods=["GET", "POST"])
@roles_required("Manager", "Staff")
def staff_tasks():

    connection = get_db_connection()

    try:
        current_role = session.get("role")
        current_user_id = session.get("user_id")

        linked_employee = None

        if current_role == "Staff":
            linked_employee = connection.execute(
                "SELECT staff_id FROM users WHERE id = ? AND role = 'Staff'",
                (current_user_id,)
            ).fetchone()

            if not linked_employee or linked_employee["staff_id"] is None:
                flash("Your account is not linked to an employee.", "danger")
                return redirect(url_for("dashboard"))

            employee_id = linked_employee["staff_id"]

        if request.method == "POST":
            action = request.form.get("action", "").strip()

            if action == "update_status":
                task_id = request.form.get("task_id", "").strip()
                new_status = request.form.get("status", "").strip()

                if new_status not in ["Pending", "In Progress", "Completed"]:
                    flash("Invalid task status.", "danger")
                else:
                    if current_role == "Staff":
                        cursor = connection.execute(
                            """
                            UPDATE staff_tasks
                            SET status = ?, completed_at = CASE
                                WHEN ? = 'Completed' THEN CURRENT_TIMESTAMP
                                ELSE NULL
                            END
                            WHERE id = ? AND staff_id = ?
                            """,
                            (new_status, new_status, task_id, employee_id)
                        )
                    else:
                        cursor = connection.execute(
                            """
                            UPDATE staff_tasks
                            SET status = ?, completed_at = CASE
                                WHEN ? = 'Completed' THEN CURRENT_TIMESTAMP
                                ELSE NULL
                            END
                            WHERE id = ?
                            """,
                            (new_status, new_status, task_id)
                        )

                    connection.commit()

                    if cursor.rowcount == 1:
                        flash("Task status updated successfully!", "success")
                    else:
                        flash("Task not found or you do not have permission.", "danger")

                return redirect(url_for("staff_tasks"))

            if current_role != "Manager":
                flash("Only Manager can assign tasks.", "danger")
                return redirect(url_for("staff_tasks"))

            staff_id = request.form.get("staff_id", "").strip()
            task_title = request.form.get("task_title", "").strip()
            description = request.form.get("description", "").strip()
            due_date = request.form.get("due_date", "").strip()

            if not staff_id or not task_title:
                flash("Please select staff and enter task title.", "danger")
            else:
                staff_member = connection.execute(
                    "SELECT id FROM staff WHERE id = ?",
                    (staff_id,)
                ).fetchone()

                if not staff_member:
                    flash("Selected staff member does not exist.", "danger")
                else:
                    connection.execute(
                        """
                        INSERT INTO staff_tasks
                        (staff_id, task_title, description, due_date)
                        VALUES (?, ?, ?, ?)
                        """,
                        (staff_id, task_title, description, due_date or None)
                    )
                    connection.commit()
                    flash("Task assigned successfully!", "success")

            return redirect(url_for("staff_tasks"))

        if current_role == "Manager":
            staff_list = connection.execute(
                "SELECT id, name, position FROM staff ORDER BY name"
            ).fetchall()

            task_list = connection.execute(
                """
                SELECT staff_tasks.*, staff.name AS staff_name,
                       staff.position AS staff_position
                FROM staff_tasks
                JOIN staff ON staff.id = staff_tasks.staff_id
                ORDER BY staff_tasks.id DESC
                """
            ).fetchall()
        else:
            staff_list = []
            task_list = connection.execute(
                """
                SELECT staff_tasks.*, staff.name AS staff_name,
                       staff.position AS staff_position
                FROM staff_tasks
                JOIN staff ON staff.id = staff_tasks.staff_id
                WHERE staff_tasks.staff_id = ?
                ORDER BY staff_tasks.id DESC
                """,
                (employee_id,)
            ).fetchall()

        return render_template(
            "staff_tasks.html",
            staff=staff_list,
            tasks=task_list
        )

    finally:
        connection.close()

# ---------------------------------
# SUPPLIERS
# ---------------------------------

@app.route("/suppliers", methods=["GET", "POST"])
@roles_required("Manager")
def suppliers():
    connection = get_db_connection()

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip()
        address = request.form.get("address", "").strip()

        if not name:
            flash("Supplier name is required.", "danger")

        else:
            connection.execute(
                """INSERT INTO suppliers
                (name, phone, email, address)
                VALUES (?, ?, ?, ?)""",
                (name, phone, email, address)
            )

            connection.commit()
            flash("Supplier added successfully!", "success")

        connection.close()
        return redirect(url_for("suppliers"))

    supplier_list = connection.execute(
        "SELECT * FROM suppliers ORDER BY id DESC"
    ).fetchall()

    connection.close()

    return render_template("suppliers.html", suppliers=supplier_list)


# ---------------------------------
# RESTAURANT
# ---------------------------------

@app.route("/restaurant", methods=["GET", "POST"])
@roles_required("Manager", "Receptionist")
def restaurant():
    connection = get_db_connection()

    if request.method == "POST":
        customer_id = request.form.get("customer_id") or None
        room_id = request.form.get("room_id") or None
        item_name = request.form.get("item_name", "").strip()
        quantity = request.form.get("quantity", "1")
        price = request.form.get("price", "0")

        try:
            quantity = int(quantity)
            price = float(price)

            if (
                not item_name
                or quantity < 1
                or price < 0
                or not math.isfinite(price)
            ):
                raise ValueError

            connection.execute(
                """INSERT INTO food_orders
                (customer_id, room_id, item_name, quantity,
                 price, order_date, status)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    customer_id,
                    room_id,
                    item_name,
                    quantity,
                    price,
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "Pending"
                )
            )

            connection.commit()
            flash("Food order added successfully!", "success")

        except (ValueError, TypeError):
            flash("Please enter valid food order details.", "danger")

        connection.close()
        return redirect(url_for("restaurant"))

    orders = connection.execute(
        """SELECT food_orders.*, customers.name AS customer_name,
        rooms.room_number
        FROM food_orders
        LEFT JOIN customers ON food_orders.customer_id = customers.id
        LEFT JOIN rooms ON food_orders.room_id = rooms.id
        ORDER BY food_orders.id DESC"""
    ).fetchall()

    customer_list = connection.execute(
        "SELECT * FROM customers ORDER BY name"
    ).fetchall()

    room_list = connection.execute(
        "SELECT * FROM rooms ORDER BY room_number"
    ).fetchall()

    connection.close()

    return render_template(
        "restaurant.html",
        orders=orders,
        customers=customer_list,
        rooms=room_list
    )


@app.route("/update-food-order/<int:order_id>", methods=["POST"])
@roles_required("Manager", "Receptionist")
def update_food_order(order_id):
    status = request.form.get("status")

    if status not in ["Pending", "Preparing", "Served", "Cancelled"]:
        flash("Invalid order status.", "danger")
        return redirect(url_for("restaurant"))

    connection = get_db_connection()

    connection.execute(
        "UPDATE food_orders SET status = ? WHERE id = ?",
        (status, order_id)
    )

    connection.commit()
    connection.close()

    flash("Food order status updated.", "success")
    return redirect(url_for("restaurant"))


# ---------------------------------
# SALES AND PURCHASES
# ---------------------------------

@app.route("/sales", methods=["GET", "POST"])
@roles_required("Manager")
def sales():
    connection = get_db_connection()

    if request.method == "POST":
        record_type = request.form.get("record_type", "sale")

        if record_type == "purchase":
            supplier_id = request.form.get("supplier_id") or None
            item_name = request.form.get("item_name", "").strip()
            quantity = request.form.get("quantity", "1")
            total_cost = request.form.get("total_cost", "0")

            purchase_date = (
                request.form.get("purchase_date")
                or datetime.now().strftime("%Y-%m-%d")
            )

            try:
                quantity = int(quantity)
                total_cost = float(total_cost)

                if (
                    not item_name
                    or quantity < 1
                    or total_cost < 0
                    or not math.isfinite(total_cost)
                ):
                    raise ValueError

                connection.execute(
                    """INSERT INTO purchases
                    (supplier_id, item_name, quantity, total_cost, purchase_date)
                    VALUES (?, ?, ?, ?, ?)""",
                    (supplier_id, item_name, quantity, total_cost, purchase_date)
                )

                connection.commit()
                flash("Purchase record added successfully!", "success")

            except (ValueError, TypeError):
                flash("Please enter valid purchase details.", "danger")

        else:
            item_name = request.form.get("item_name", "").strip()
            quantity = request.form.get("quantity", "1")
            unit_price = request.form.get("unit_price", "0")

            sale_date = (
                request.form.get("sale_date")
                or datetime.now().strftime("%Y-%m-%d")
            )

            try:
                quantity = int(quantity)
                unit_price = float(unit_price)

                if (
                    not item_name
                    or quantity < 1
                    or unit_price < 0
                    or not math.isfinite(unit_price)
                ):
                    raise ValueError

                total_amount = quantity * unit_price

                connection.execute(
                    """INSERT INTO sales
                    (item_name, quantity, unit_price, total_amount, sale_date)
                    VALUES (?, ?, ?, ?, ?)""",
                    (item_name, quantity, unit_price, total_amount, sale_date)
                )

                connection.commit()
                flash("Sales record added successfully!", "success")

            except (ValueError, TypeError):
                flash("Please enter valid sales details.", "danger")

        connection.close()
        return redirect(url_for("sales"))

    purchases = connection.execute(
        """SELECT purchases.*, suppliers.name AS supplier_name
        FROM purchases
        LEFT JOIN suppliers ON purchases.supplier_id = suppliers.id
        ORDER BY purchases.id DESC"""
    ).fetchall()

    sales_list = connection.execute(
        "SELECT * FROM sales ORDER BY id DESC"
    ).fetchall()

    supplier_list = connection.execute(
        "SELECT * FROM suppliers ORDER BY name"
    ).fetchall()

    connection.close()

    return render_template(
        "sales.html",
        purchases=purchases,
        sales=sales_list,
        suppliers=supplier_list
    )


# ---------------------------------
# BILLING
# ---------------------------------

@app.route("/billing", methods=["GET", "POST"])
@roles_required("Manager")
def billing():
    connection = get_db_connection()

    if request.method == "POST":
        action = request.form.get("action", "create_bill")

        try:
            if action == "create_bill":
                booking_id = request.form.get("booking_id")
                room_charges = float(request.form.get("room_charges", "0"))
                food_charges = float(request.form.get("food_charges", "0"))
                other_charges = float(request.form.get("other_charges", "0"))

                amounts = [room_charges, food_charges, other_charges]

                if not booking_id or any(
                    value < 0 or not math.isfinite(value)
                    for value in amounts
                ):
                    raise ValueError

                booking = connection.execute(
                    "SELECT id FROM bookings WHERE id = ?",
                    (booking_id,)
                ).fetchone()

                if not booking:
                    flash("Booking not found.", "danger")
                else:
                    existing_bill = connection.execute(
                        "SELECT id FROM bills WHERE booking_id = ?",
                        (booking_id,)
                    ).fetchone()

                    if existing_bill:
                        flash("A bill already exists for this booking.", "warning")
                    else:
                        total_amount = sum(amounts)

                        connection.execute(
                            """INSERT INTO bills
                            (booking_id, room_charges, food_charges,
                             other_charges, total_amount, bill_date)
                            VALUES (?, ?, ?, ?, ?, ?)""",
                            (
                                booking_id, room_charges, food_charges,
                                other_charges, total_amount,
                                datetime.now().strftime("%Y-%m-%d")
                            )
                        )
                        connection.commit()
                        flash("Bill created successfully!", "success")

            elif action == "record_payment":
                bill_id = request.form.get("bill_id")
                amount = float(request.form.get("amount", "0"))
                payment_method = request.form.get("payment_method", "")

                if (
                    not bill_id
                    or amount <= 0
                    or not math.isfinite(amount)
                    or payment_method not in [
                        "Cash", "UPI", "Card", "Bank Transfer"
                    ]
                ):
                    raise ValueError

                bill = connection.execute(
                    "SELECT id, total_amount FROM bills WHERE id = ?",
                    (bill_id,)
                ).fetchone()

                if not bill:
                    flash("Bill not found.", "danger")
                else:
                    paid_result = connection.execute(
                        """SELECT COALESCE(SUM(amount), 0)
                        FROM payments
                        WHERE bill_id = ?
                        AND payment_status = 'Paid'""",
                        (bill_id,)
                    ).fetchone()

                    paid_amount = paid_result[0]
                    remaining_amount = bill["total_amount"] - paid_amount

                    if amount > remaining_amount + 0.000001:
                        flash(
                            "Payment exceeds the remaining bill balance.",
                            "danger"
                        )
                    else:
                        payment_status = "Paid"

                        connection.execute(
                            """INSERT INTO payments
                            (bill_id, amount, payment_method,
                             payment_status, payment_date)
                            VALUES (?, ?, ?, ?, ?)""",
                            (
                                bill_id, amount, payment_method,
                                payment_status,
                                datetime.now().strftime("%Y-%m-%d")
                            )
                        )
                        connection.commit()
                        flash("Payment recorded successfully!", "success")

            else:
                flash("Invalid billing action.", "danger")

        except (ValueError, TypeError):
            flash("Please enter valid billing details.", "danger")

        connection.close()
        return redirect(url_for("billing"))

    bills = connection.execute(
        """SELECT bills.*,
        bills.booking_id AS booking_number,
        customers.name AS customer_name,
        bookings.check_in, bookings.check_out
        FROM bills
        JOIN bookings ON bills.booking_id = bookings.id
        JOIN customers ON bookings.customer_id = customers.id
        ORDER BY bills.id DESC"""
    ).fetchall()

    booking_list = connection.execute(
        """SELECT bookings.id,
        customers.name AS customer_name,
        rooms.room_number
        FROM bookings
        JOIN customers ON bookings.customer_id = customers.id
        JOIN rooms ON bookings.room_id = rooms.id
        WHERE bookings.id NOT IN (SELECT booking_id FROM bills)
        ORDER BY bookings.id DESC"""
    ).fetchall()

    payments = connection.execute(
        """SELECT payments.*,
        payments.bill_id AS bill_number,
        bills.total_amount
        FROM payments
        JOIN bills ON payments.bill_id = bills.id
        ORDER BY payments.id DESC"""
    ).fetchall()

    connection.close()

    return render_template(
        "billing.html",
        bills=bills,
        bookings=booking_list,
        payments=payments
    )

# REPORTS
# ---------------------------------

@app.route("/reports")
@roles_required("Manager", "Accountant")
def reports():
    connection = get_db_connection()

    total_rooms = connection.execute(
        "SELECT COUNT(*) AS total FROM rooms"
    ).fetchone()["total"]

    total_customers = connection.execute(
        "SELECT COUNT(*) AS total FROM customers"
    ).fetchone()["total"]

    total_bookings = connection.execute(
        "SELECT COUNT(*) AS total FROM bookings"
    ).fetchone()["total"]

    total_staff = connection.execute(
        "SELECT COUNT(*) AS total FROM staff"
    ).fetchone()["total"]

    revenue = connection.execute(
        """SELECT COALESCE(SUM(amount), 0) AS total
        FROM payments WHERE payment_status = 'Paid'"""
    ).fetchone()["total"]

    purchase_cost = connection.execute(
        "SELECT COALESCE(SUM(total_cost), 0) AS total FROM purchases"
    ).fetchone()["total"]

    sales_amount = connection.execute(
        "SELECT COALESCE(SUM(total_amount), 0) AS total FROM sales"
    ).fetchone()["total"]
    sales_revenue_data = connection.execute(
        """
        SELECT sale_date, SUM(total_amount) AS total
        FROM sales
        GROUP BY sale_date
        ORDER BY sale_date
        """
    ).fetchall()

    sales_revenue_labels = [
        row["sale_date"] for row in sales_revenue_data
    ]

    sales_revenue_values = [
        row["total"] for row in sales_revenue_data
    ]
    purchase_expense_data = connection.execute(
        """
        SELECT purchase_date, SUM(total_cost) AS total
        FROM purchases
        GROUP BY purchase_date
        ORDER BY purchase_date
        """
    ).fetchall()

    purchase_expense_labels = [
        row["purchase_date"] for row in purchase_expense_data
    ]

    purchase_expense_values = [
        row["total"] for row in purchase_expense_data
    ]
    room_status_data = connection.execute(
        """
        SELECT status, COUNT(*) AS total
        FROM rooms
        GROUP BY status
        """
    ).fetchall()

    room_status_labels = [
        row["status"] for row in room_status_data
    ]

    room_status_values = [
        row["total"] for row in room_status_data
    ]
    booking_status_data = connection.execute(
        """
        SELECT status, COUNT(*) AS total
        FROM bookings
        GROUP BY status
        """
    ).fetchall()

    booking_status_labels = [
        row["status"] for row in booking_status_data
    ]

    booking_status_values = [
        row["total"] for row in booking_status_data
    ]
    payment_status_data = connection.execute(
        """
        SELECT payment_status, COUNT(*) AS total
        FROM payments
        GROUP BY payment_status
        """
    ).fetchall()

    payment_status_labels = [
        row["payment_status"] for row in payment_status_data
    ]

    payment_status_values = [
        row["total"] for row in payment_status_data
    ]
    food_order_status_data = connection.execute(
        """
        SELECT status, COUNT(*) AS total
        FROM food_orders
        GROUP BY status
        """
    ).fetchall()

    food_order_status_labels = [
        row["status"] for row in food_order_status_data
    ]

    food_order_status_values = [
        row["total"] for row in food_order_status_data
    ]
    connection.close()

    return render_template(
        "reports.html",
        total_rooms=total_rooms,
        total_customers=total_customers,
        total_bookings=total_bookings,
        total_staff=total_staff,
        revenue=revenue,
        purchase_cost=purchase_cost,
        sales_amount=sales_amount,
          room_status_labels=room_status_labels,
        room_status_values=room_status_values,
        booking_status_labels=booking_status_labels,
        booking_status_values=booking_status_values,
        payment_status_labels=payment_status_labels,
        payment_status_values=payment_status_values,
        food_order_status_labels=food_order_status_labels,
        food_order_status_values=food_order_status_values,
        sales_revenue_labels=sales_revenue_labels,
        sales_revenue_values=sales_revenue_values,
        purchase_expense_labels=purchase_expense_labels,
        purchase_expense_values=purchase_expense_values
    )
@app.route("/download-report-excel")
@roles_required("Manager", "Accountant")
def download_report_excel():
    report_type = request.args.get("type", "daily").lower()

    if report_type not in ["daily", "weekly", "monthly"]:
        return "Invalid report type", 400

    report_message = {
        "daily": "Generate today's hotel report",
        "weekly": "Generate weekly hotel report",
        "monthly": "Generate monthly hotel report"
    }

    report_text = get_automated_hotel_report(
        report_message[report_type]
    )

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Hotel Report"

    sheet["A1"] = "AI-POWERED HOTEL MANAGEMENT SYSTEM"
    sheet["A1"].font = Font(bold=True, size=16)

    sheet["A2"] = report_type.upper() + " HOTEL REPORT"
    sheet["A2"].font = Font(bold=True, size=14)

    row_number = 4

    for line in report_text.strip().split("\n"):
        if not line.strip():
            row_number += 1
            continue

        cell = sheet.cell(
            row=row_number,
            column=1,
            value=line.strip()
        )

        cell.alignment = Alignment(
            vertical="center",
            wrap_text=True
        )

        if line.strip().endswith(":"):
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill(
                start_color="1F4E78",
                end_color="1F4E78",
                fill_type="solid"
            )

        row_number += 1

    sheet.column_dimensions["A"].width = 65

    for row in range(1, row_number):
        sheet.row_dimensions[row].height = 22

    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name=f"{report_type}_hotel_report.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
@app.route("/download-report-pdf")
@roles_required("Manager", "Accountant")
def download_report_pdf():
    report_type = request.args.get("type", "daily").lower()

    if report_type not in ["daily", "weekly", "monthly"]:
        return "Invalid report type", 400

    report_message = {
        "daily": "Generate today's hotel report",
        "weekly": "Generate weekly hotel report",
        "monthly": "Generate monthly hotel report"
    }

    report_text = get_automated_hotel_report(
        report_message[report_type]
    )

    buffer = BytesIO()

    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=40,
        leftMargin=40,
        topMargin=40,
        bottomMargin=40
    )

    styles = getSampleStyleSheet()
    story = []

    story.append(
        Paragraph("AI-Powered Hotel Management System", styles["Title"])
    )
    story.append(Spacer(1, 15))

    for line in report_text.strip().split("\n"):
        if line.strip():
            story.append(
                Paragraph(line.strip().replace("&", "&amp;"), styles["Normal"])
            )
            story.append(Spacer(1, 7))

    document.build(story)
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name=f"{report_type}_hotel_report.pdf",
        mimetype="application/pdf"
    )

# ---------------------------------
# AI HOTEL ASSISTANT PAGE
# ---------------------------------

@app.route("/ai-assistant")
@roles_required("Manager", "Receptionist", "Accountant", "Staff")
def ai_assistant():
    return render_template("ai_assistant.html")


# ---------------------------------
# LIVE BOOKING INFORMATION
# ---------------------------------

def get_booking_information(message):

    msg = message.lower()
    connection = get_db_connection()

    try:
        total = connection.execute(
            "SELECT COUNT(*) FROM bookings"
        ).fetchone()[0]

        confirmed = connection.execute(
            "SELECT COUNT(*) FROM bookings WHERE status = 'Confirmed'"
        ).fetchone()[0]

        cancelled = connection.execute(
            "SELECT COUNT(*) FROM bookings WHERE status = 'Cancelled'"
        ).fetchone()[0]

        checked_in = connection.execute(
            "SELECT COUNT(*) FROM bookings WHERE status = 'Checked-in'"
        ).fetchone()[0]

        checked_out = connection.execute(
            "SELECT COUNT(*) FROM bookings WHERE status = 'Checked-out'"
        ).fetchone()[0]

        if any(word in msg for word in [
            "today", "??", "?? ??", "?? ?????"
        ]):
            today = datetime.now().strftime("%Y-%m-%d")

            today_count = connection.execute(
                "SELECT COUNT(*) FROM bookings WHERE DATE(created_at) = ?",
                (today,)
            ).fetchone()[0]

            return f"Today's bookings: {today_count}"

        if "cancel" in msg or "????" in msg:
            return f"Total cancelled bookings: {cancelled}"

        if "check-in" in msg or "checked-in" in msg or "????" in msg:
            return f"Currently checked-in bookings: {checked_in}"

        if "check-out" in msg or "checked-out" in msg:
            return f"Total checked-out bookings: {checked_out}"

        if "confirm" in msg:
            return f"Confirmed bookings: {confirmed}"

        return (
            f"Booking Summary:\n"
            f"Total Bookings: {total}\n"
            f"Confirmed: {confirmed}\n"
            f"Cancelled: {cancelled}\n"
            f"Currently Checked-in: {checked_in}\n"
            f"Checked-out: {checked_out}"
        )

    finally:
        connection.close()




# ---------------------------------
# LIVE HOTEL DATABASE QUERIES
# ---------------------------------

def get_room_information(message):

    msg = message.lower()

    connection = get_db_connection()

    try:
        total = connection.execute(
            "SELECT COUNT(*) FROM rooms"
        ).fetchone()[0]

        available = connection.execute(
            "SELECT COUNT(*) FROM rooms WHERE LOWER(status) = 'available'"
        ).fetchone()[0]

        occupied = connection.execute(
            "SELECT COUNT(*) FROM rooms WHERE LOWER(status) = 'occupied'"
        ).fetchone()[0]

        if any(word in msg for word in [
            "list", "show", "details", "which", "???",
            "????", "?????", "???", "?????"
        ]):
            rooms = connection.execute(
                "SELECT room_number, room_type, price, capacity, status "
                "FROM rooms ORDER BY room_number"
            ).fetchall()

            if not rooms:
                return "There are no rooms in the hotel database."

            reply = "Here are the room details:\n"

            for room in rooms:
                reply += (
                    f"\nRoom {room['room_number']}: "
                    f"{room['room_type']}, "
                    f"Price: {room['price']}, "
                    f"Capacity: {room['capacity']}, "
                    f"Status: {room['status']}"
                )

            return reply

        if "occupied" in msg or "???" in msg or "????" in msg:
            return f"Currently, {occupied} rooms are occupied."

        if "available" in msg or "????" in msg:
            return f"Currently, {available} rooms are available."

        if "price" in msg or "????" in msg or "????? ??" in msg:
            rooms = connection.execute(
                "SELECT room_number, room_type, price "
                "FROM rooms ORDER BY room_number"
            ).fetchall()

            reply = "Room prices:\n"

            for room in rooms:
                reply += (
                    f"\n{room['room_type']} "
                    f"(Room {room['room_number']}): "
                    f"{room['price']}"
                )

            return reply

        return (
            f"Hotel room summary:\n"
            f"Total Rooms: {total}\n"
            f"Available Rooms: {available}\n"
            f"Occupied Rooms: {occupied}"
        )

    finally:
        connection.close()


# ---------------------------------
# CUSTOMER INTELLIGENCE
# ---------------------------------

def get_customer_information(message):

    msg = message.lower()
    connection = get_db_connection()

    try:
        total = connection.execute(
            "SELECT COUNT(*) FROM customers"
        ).fetchone()[0]
        # CUSTOMER BOOKING HISTORY
        history_terms = [
            "customer booking history for ",
            "booking history for customer ",
            "customer bookings for ",
            "show bookings for customer ",
            "booking history of customer "
        ]

        history_customer_name = ""

        for term in history_terms:
            if term in msg:
                history_customer_name = msg.split(term, 1)[1].strip()
                break

        if history_customer_name:
            customer = connection.execute(
                """
                SELECT id, name
                FROM customers
                WHERE LOWER(name) LIKE ?
                LIMIT 1
                """,
                (f"%{history_customer_name}%",)
            ).fetchone()

            if not customer:
                return "No matching customer found."

            bookings = connection.execute(
                """
                SELECT id, check_in, check_out, guests, status
                FROM bookings
                WHERE customer_id = ?
                ORDER BY check_in DESC
                """,
                (customer["id"],)
            ).fetchall()

            if not bookings:
                return (
                    f"Booking History for {customer['name']}:\n"
                    "No booking history found."
                )

            total_bookings = len(bookings)

            confirmed = sum(
                1 for b in bookings
                if (b["status"] or "").lower() == "confirmed"
            )

            cancelled = sum(
                1 for b in bookings
                if (b["status"] or "").lower() in ["cancelled", "canceled"]
            )
            today = datetime.now().date().isoformat()

            upcoming = sum(
                1 for b in bookings
                if b["check_in"] >= today
                and (b["status"] or "").lower() == "confirmed"
            )

            past = sum(
                1 for b in bookings
                if b["check_out"] < today
            )

            reply = (
                f"Customer Booking History:\n"
                f"Customer Name: {customer['name']}\n"
                f"Total Bookings: {total_bookings}\n"
                f"Confirmed Bookings: {confirmed}\n"
                f"Cancelled Bookings: {cancelled}\n"
f"Upcoming Bookings: {upcoming}\n"
f"Past Bookings: {past}\n"
                "\nBooking Details:\n"
            )

            for booking in bookings:
                reply += (
                    f"\nBooking ID: {booking['id']}"
                    f"\nCheck-in: {booking['check_in']}"
                    f"\nCheck-out: {booking['check_out']}"
                    f"\nGuests: {booking['guests']}"
                    f"\nStatus: {booking['status']}\n"
                )

            return reply

        # CUSTOMER REVENUE INTELLIGENCE

        revenue_terms = [
            "customer revenue for ",
            "revenue for customer ",
            "customer spending for ",
            "spending by customer ",
            "guest spending for "
        ]

        revenue_customer_name = ""

        for term in revenue_terms:
            if term in msg:
                revenue_customer_name = msg.split(term, 1)[1].strip()
                break

        if revenue_customer_name:
            customer_revenue = connection.execute(
                """
                SELECT c.name,
                       COALESCE(SUM(p.amount), 0) AS paid_revenue
                FROM customers c
                LEFT JOIN bookings b ON b.customer_id = c.id
                LEFT JOIN bills bl ON bl.booking_id = b.id
                LEFT JOIN payments p
                    ON p.bill_id = bl.id
                    AND p.payment_status = 'Paid'
                WHERE LOWER(c.name) LIKE ?
                GROUP BY c.id, c.name
                LIMIT 1
                """,
                (f"%{revenue_customer_name}%",)
            ).fetchone()

            if not customer_revenue:
                return f"Customer '{revenue_customer_name}' not found."

            return (
                f"Customer Revenue Details:\n"
                f"Customer: {customer_revenue['name']}\n"
                f"Total Paid Revenue: {customer_revenue['paid_revenue']:.2f}"
            )

        if any(term in msg for term in [
            "customer-wise revenue",
            "customer revenue summary",
            "all customer revenue",
            "customer spending summary",
            "top spending customers"
        ]):
            revenue_data = connection.execute(
                """
                SELECT c.name,
                       COALESCE(SUM(p.amount), 0) AS paid_revenue
                FROM customers c
                LEFT JOIN bookings b ON b.customer_id = c.id
                LEFT JOIN bills bl ON bl.booking_id = b.id
                LEFT JOIN payments p
                    ON p.bill_id = bl.id
                    AND p.payment_status = 'Paid'
                GROUP BY c.id, c.name
                ORDER BY paid_revenue DESC, c.name
                LIMIT 20
                """
            ).fetchall()

            reply = "Customer Revenue Summary:\n"

            for customer in revenue_data:
                reply += (
                    f"\nCustomer: {customer['name']}"
                    f"\nPaid Revenue: {customer['paid_revenue']:.2f}\n"
                )

            return reply
        # CUSTOMER INSIGHTS & ANALYTICS

        if any(term in msg for term in [
            "most active customers",
            "top active customers",
            "most frequent customers"
        ]):
            active_customers = connection.execute(
                """
                SELECT c.name, COUNT(b.id) AS total_bookings
                FROM customers c
                INNER JOIN bookings b ON b.customer_id = c.id
                GROUP BY c.id, c.name
                ORDER BY total_bookings DESC
                LIMIT 10
                """
            ).fetchall()

            if not active_customers:
                return "No booking activity found for any customer."

            reply = "Most Active Customers:\n"
            for customer in active_customers:
                reply += (
                    f"\nCustomer: {customer['name']}"
                    f"\nTotal Bookings: {customer['total_bookings']}\n"
                )
            return reply

        if any(term in msg for term in [
            "repeat vs one-time customers",
            "repeat customers",
            "one-time customers",
            "customer booking frequency"
        ]):
            frequency = connection.execute(
                """
                SELECT
                    COUNT(CASE WHEN booking_count >= 2 THEN 1 END) AS repeat_customers,
                    COUNT(CASE WHEN booking_count = 1 THEN 1 END) AS one_time_customers,
                    COUNT(CASE WHEN booking_count = 0 THEN 1 END) AS no_booking_customers
                FROM (
                    SELECT c.id, COUNT(b.id) AS booking_count
                    FROM customers c
                    LEFT JOIN bookings b ON b.customer_id = c.id
                    GROUP BY c.id
                )
                """
            ).fetchone()

            return (
                "Customer Booking Frequency:\n"
                f"Repeat Customers (2+ bookings): {frequency['repeat_customers']}\n"
                f"One-Time Customers (1 booking): {frequency['one_time_customers']}\n"
                f"Customers Without Bookings: {frequency['no_booking_customers']}"
            )
        # CUSTOMER BOOKING TRENDS

        if any(term in msg for term in [
            "customer booking trends",
            "monthly booking trends",
            "monthly customer bookings",
            "booking trends by month"
        ]):
            monthly_trends = connection.execute(
                """
                SELECT
                    strftime('%Y-%m', check_in) AS booking_month,
                    COUNT(*) AS total_bookings,
                    COUNT(DISTINCT customer_id) AS unique_customers
                FROM bookings
                WHERE check_in IS NOT NULL
                GROUP BY strftime('%Y-%m', check_in)
                ORDER BY booking_month
                """
            ).fetchall()

            if not monthly_trends:
                return "No booking trend data available yet."

            reply = "Monthly Customer Booking Trends:\n"

            for trend in monthly_trends:
                reply += (
                    f"\nMonth: {trend['booking_month']}"
                    f"\nTotal Bookings: {trend['total_bookings']}"
                    f"\nUnique Customers: {trend['unique_customers']}\n"
                )

            return reply
        # CUSTOMER RETENTION INTELLIGENCE

        if any(term in msg for term in [
            "customer retention rate",
            "retention rate",
            "customer retention analysis"
        ]):
            retention = connection.execute(
                """
                SELECT
                    COUNT(CASE WHEN booking_count >= 2 THEN 1 END) AS returning_customers,
                    COUNT(CASE WHEN booking_count = 1 THEN 1 END) AS one_time_customers,
                    COUNT(CASE WHEN booking_count >= 1 THEN 1 END) AS customers_with_bookings,
                    COUNT(*) AS total_customers
                FROM (
                    SELECT c.id, COUNT(b.id) AS booking_count
                    FROM customers c
                    LEFT JOIN bookings b ON b.customer_id = c.id
                    GROUP BY c.id
                )
                """
            ).fetchone()

            eligible = retention["customers_with_bookings"]
            returning = retention["returning_customers"]

            if eligible == 0:
                return (
                    "Customer Retention Analysis:\n"
                    "No booking history available yet.\n"
                    f"Total Customers: {retention['total_customers']}"
                )

            rate = (returning / eligible) * 100

            return (
                "Customer Retention Analysis:\n"
                f"Total Customers: {retention['total_customers']}\n"
                f"Customers With Bookings: {eligible}\n"
                f"Returning Customers: {returning}\n"
                f"One-Time Customers: {retention['one_time_customers']}\n"
                f"Customer Retention Rate: {rate:.2f}%"
            )
        # RETURNING CUSTOMER ANALYSIS

        if any(term in msg for term in [
            "returning customer analysis",
            "returning customers analysis",
            "customer return analysis"
        ]):
            analysis = connection.execute(
                """
                SELECT
                    COUNT(CASE WHEN booking_count >= 2 THEN 1 END) AS returning_customers,
                    COUNT(CASE WHEN booking_count = 1 THEN 1 END) AS one_time_customers,
                    COUNT(CASE WHEN booking_count = 0 THEN 1 END) AS never_booked,
                    COUNT(CASE WHEN booking_count >= 1 THEN 1 END) AS customers_with_bookings
                FROM (
                    SELECT c.id, COUNT(b.id) AS booking_count
                    FROM customers c
                    LEFT JOIN bookings b ON b.customer_id = c.id
                    GROUP BY c.id
                )
                """
            ).fetchone()

            eligible = analysis["customers_with_bookings"]
            returning = analysis["returning_customers"]

            if eligible == 0:
                return (
                    "Returning Customer Analysis:\n"
                    "No booking history available yet.\n"
                    f"Customers Who Never Booked: {analysis['never_booked']}"
                )

            percentage = (returning / eligible) * 100

            return (
                "Returning Customer Analysis:\n"
                f"Returning Customers: {returning}\n"
                f"One-Time Customers: {analysis['one_time_customers']}\n"
                f"Customers Who Never Booked: {analysis['never_booked']}\n"
                f"Returning Customer Percentage: {percentage:.2f}%"
            )
        # INACTIVE CUSTOMER ANALYSIS

        if any(term in msg for term in [
            "inactive customer analysis",
            "inactive customers",
            "customer inactivity analysis"
        ]):
            inactive = connection.execute(
                """
                SELECT
                    c.name,
                    MAX(date(b.check_out)) AS last_booking
                FROM customers c
                LEFT JOIN bookings b ON b.customer_id = c.id
                GROUP BY c.id, c.name
                ORDER BY last_booking
                """
            ).fetchall()

            if not inactive:
                return "No customer records available."

            today = datetime.now().date()
            never_booked = 0
            inactive_90 = []
            inactive_180 = []

            for customer in inactive:
                last_booking = customer["last_booking"]

                if not last_booking:
                    never_booked += 1
                    continue

                try:
                    last_date = datetime.strptime(
                        last_booking, "%Y-%m-%d"
                    ).date()
                    days_inactive = (today - last_date).days

                    if days_inactive >= 180:
                        inactive_180.append((customer["name"], days_inactive))
                    elif days_inactive >= 90:
                        inactive_90.append((customer["name"], days_inactive))

                except ValueError:
                    continue

            return (
                "Inactive Customer Analysis:\n"
                f"Customers Who Never Booked: {never_booked}\n"
                f"Inactive for 90-179 Days: {len(inactive_90)}\n"
                f"Inactive for 180+ Days: {len(inactive_180)}\n"
                "Note: Inactivity is measured from the last booking check-out date."
            )
        # CUSTOMER LOYALTY INSIGHTS

        if any(term in msg for term in [
            "customer loyalty insights",
            "customer loyalty analysis",
            "loyalty customers",
            "customer loyalty report"
        ]):
            loyalty = connection.execute(
                """
                SELECT
                    COUNT(CASE WHEN booking_count >= 5 THEN 1 END) AS highly_loyal,
                    COUNT(CASE WHEN booking_count BETWEEN 3 AND 4 THEN 1 END) AS loyal,
                    COUNT(CASE WHEN booking_count = 2 THEN 1 END) AS regular,
                    COUNT(CASE WHEN booking_count = 1 THEN 1 END) AS one_time,
                    COUNT(CASE WHEN booking_count = 0 THEN 1 END) AS no_booking,
                    COUNT(*) AS total_customers
                FROM (
                    SELECT c.id, COUNT(b.id) AS booking_count
                    FROM customers c
                    LEFT JOIN bookings b ON b.customer_id = c.id
                    GROUP BY c.id
                )
                """
            ).fetchone()

            return (
                "Customer Loyalty Insights:\n"
                f"Highly Loyal (5+ bookings): {loyalty['highly_loyal']}\n"
                f"Loyal (3-4 bookings): {loyalty['loyal']}\n"
                f"Regular (2 bookings): {loyalty['regular']}\n"
                f"New / One-Time (1 booking): {loyalty['one_time']}\n"
                f"No Booking: {loyalty['no_booking']}\n"
                f"Total Customers: {loyalty['total_customers']}"
            )
        # CUSTOMER BOOKING SUMMARY
        if any(word in msg for word in [
            "booking summary",
            "customers with bookings",
            "customers without bookings",
            "booking statistics"
        ]):
            with_bookings = connection.execute(
                """
                SELECT COUNT(*)
                FROM customers c
                WHERE EXISTS (
                    SELECT 1 FROM bookings b
                    WHERE b.customer_id = c.id
                )
                """
            ).fetchone()[0]

            without_bookings = total - with_bookings

            return (
                "Customer Booking Summary:\n"
                f"Total Customers: {total}\n"
                f"Customers With Bookings: {with_bookings}\n"
                f"Customers Without Bookings: {without_bookings}"
            )

        # TOTAL CUSTOMER COUNT
        if any(word in msg for word in [
            "total", "how many", "count", "number of"
        ]):
            return f"Total customers in the hotel: {total}"

        # CUSTOMER LIST
        if any(word in msg for word in [
            "list", "show all", "all customers", "customer list"
        ]):
            customers = connection.execute(
                """
                SELECT c.name,
                       COUNT(b.id) AS total_bookings
                FROM customers c
                LEFT JOIN bookings b
                    ON c.id = b.customer_id
                GROUP BY c.id, c.name
                ORDER BY c.name
                LIMIT 50
                """
            ).fetchall()

            if not customers:
                return "No customers found in the database."

            reply = "Customer List:\n"

            for customer in customers:
                reply += (
                    f"\nName: {customer['name']}"
                    f"\nTotal Bookings: {customer['total_bookings']}\n"
                )

            return reply

        # SEARCH CUSTOMER BY NAME
        search_terms = [
            "customer named ",
            "customer name ",
            "customer details for ",
            "find customer ",
            "search customer ",
            "guest named ",
            "guest name "
        ]

        customer_name = ""

        for term in search_terms:
            if term in msg:
                customer_name = msg.split(term, 1)[1].strip()
                break

        if customer_name:
            customers = connection.execute(
                """
                SELECT c.name,
                       COUNT(b.id) AS total_bookings
                FROM customers c
                LEFT JOIN bookings b
                    ON c.id = b.customer_id
                WHERE LOWER(c.name) LIKE ?
                GROUP BY c.id, c.name
                ORDER BY c.name
                LIMIT 10
                """,
                (f"%{customer_name}%",)
            ).fetchall()

            if not customers:
                return "No matching customer found."

            reply = "Customer Information:\n"

            for customer in customers:
                reply += (
                    f"\nName: {customer['name']}"
                    f"\nTotal Bookings: {customer['total_bookings']}\n"
                )

            return reply

        return (
            f"Customer Summary:\n"
            f"Total Customers: {total}\n"
            "You can ask me to show all customers "
            "or search by customer name."
        )

    finally:
        connection.close()


def get_receptionist_customer_information(message):
    msg = message.lower().strip()
    connection = get_db_connection()

    try:
        total = connection.execute(
            "SELECT COUNT(*) FROM customers"
        ).fetchone()[0]

        search_terms = [
            "customer named ",
            "customer name ",
            "customer details for ",
            "find customer ",
            "search customer ",
            "guest named ",
            "guest name "
        ]

        customer_name = ""

        for term in search_terms:
            if term in msg:
                customer_name = msg.split(term, 1)[1].strip()
                break

        if customer_name:
            customers = connection.execute(
                """
                SELECT c.name, COUNT(b.id) AS total_bookings
                FROM customers c
                LEFT JOIN bookings b ON c.id = b.customer_id
                WHERE LOWER(c.name) LIKE ?
                GROUP BY c.id, c.name
                LIMIT 10
                """,
                (f"%{customer_name}%",)
            ).fetchall()

            if not customers:
                return "No matching customer found."

            reply = "Customer Information:\n"

            for customer in customers:
                reply += (
                    f"\nName: {customer['name']}"
                    f"\nTotal Bookings: {customer['total_bookings']}\n"
                )

            return reply

        # CUSTOMER BOOKING HISTORY
        history_terms = [
            "booking history for customer ",
            "booking history of customer ",
            "customer booking history for ",
            "show bookings for customer ",
            "customer bookings for ",
            "booking history for ",
            "booking history of "
        ]

        history_name = ""

        for term in history_terms:
            if term in msg:
                history_name = msg.split(term, 1)[1].strip()
                break

        if history_name:
            rows = connection.execute(
                """
                SELECT
                    c.name AS customer_name,
                    b.id AS booking_id,
                    r.room_number,
                    b.check_in,
                    b.check_out,
                    b.guests,
                    b.status
                FROM customers c
                JOIN bookings b ON c.id = b.customer_id
                LEFT JOIN rooms r ON b.room_id = r.id
                WHERE LOWER(c.name) LIKE ?
                ORDER BY b.created_at DESC, b.id DESC
                LIMIT 20
                """,
                (f"%{history_name}%",)
            ).fetchall()

            if not rows:
                return "No booking history found for this customer."

            reply = "CUSTOMER BOOKING HISTORY:\n"

            for row in rows:
                reply += (
                    f"\nCustomer: {row['customer_name']}"
                    f"\nBooking ID: {row['booking_id']}"
                    f"\nRoom: {row['room_number'] or 'Not Assigned'}"
                    f"\nCheck-in: {row['check_in']}"
                    f"\nCheck-out: {row['check_out']}"
                    f"\nGuests: {row['guests']}"
                    f"\nStatus: {row['status']}\n"
                )

            return reply

        if any(word in msg for word in [
            "list", "show all", "all customers", "customer list"
        ]):
            customers = connection.execute(
                """
                SELECT c.name, COUNT(b.id) AS total_bookings
                FROM customers c
                LEFT JOIN bookings b ON c.id = b.customer_id
                GROUP BY c.id, c.name
                ORDER BY c.name
                LIMIT 50
                """
            ).fetchall()

            if not customers:
                return "No customers found."

            reply = "Customer List:\n"

            for customer in customers:
                reply += (
                    f"\nName: {customer['name']}"
                    f"\nTotal Bookings: {customer['total_bookings']}\n"
                )

            return reply

        if any(word in msg for word in ["total", "how many", "count"]):
            return f"Total customers in the hotel: {total}"

        return (
            "I can help you search customers by name, "
            "view the customer list or check total customers."
        )

    finally:
        connection.close()


def get_receptionist_ai_information(message):
    msg = message.lower().strip()

    restricted = [
        "revenue", "profit", "expense", "salary",
        "financial", "retention", "loyalty",
        "spending", "payment", "billing",
        "purchase", "supplier", "business performance",
        "active customer", "active customers",
        "repeat customer", "repeat customers",
        "one-time customer", "one time customer",
        "returning customer", "returning customers",
        "inactive customer", "inactive customers",
        "booking trends", "customer trends",
        "customer frequency", "booking frequency",
        "customer analytics", "customer statistics",
        "customer summary", "customer summaries",
        "top customers", "most valuable customers",
        "average customer", "customer lifetime",
        "customer value", "retention rate"
    ]

    if any(word in msg for word in restricted):
        return "Sorry, this information is not available for your role."

    if any(word in msg for word in ["food", "restaurant", "order status", "recent orders", "show orders"]):
        connection = get_db_connection()
        try:
            if any(word in msg for word in ["recent", "latest", "show orders"]):
                rows = connection.execute(
                    """
                    SELECT item_name, quantity, order_date, food_orders.status AS status,
                           customers.name AS customer_name,
                           rooms.room_number
                    FROM food_orders
                    LEFT JOIN customers ON food_orders.customer_id = customers.id
                    LEFT JOIN rooms ON food_orders.room_id = rooms.id
                    ORDER BY food_orders.order_date DESC, food_orders.id DESC
                    LIMIT 10
                    """
                ).fetchall()

                if not rows:
                    return "No food orders found."

                reply = "RECENT FOOD ORDERS:\n"
                for row in rows:
                    reply += (
                        f"\nItem: {row['item_name']}"
                        f"\nQuantity: {row['quantity']}"
                        f"\nCustomer: {row['customer_name'] or 'Not Available'}"
                        f"\nRoom: {row['room_number'] or 'Not Assigned'}"
                        f"\nDate: {row['order_date']}"
                        f"\nStatus: {row['status']}\n"
                    )
                return reply
            else:
                rows = connection.execute(
                    """
                    SELECT status, COUNT(*) AS total
                    FROM food_orders
                    GROUP BY status
                    ORDER BY total DESC
                    """
                ).fetchall()

                if not rows:
                    return "No food order records found."

                return "FOOD ORDER STATUS:\n" + "\n".join(
                    f"{row['status']}: {row['total']}" for row in rows
                )
        finally:
            connection.close()

    if any(word in msg for word in ["room", "available", "occupied"]):
        return get_room_information(message)

    # Customer-specific booking history must be checked first.
    if any(word in msg for word in ["customer", "guest"]):
        return get_receptionist_customer_information(message)

    if any(word in msg for word in ["booking", "check-in", "check in", "check-out", "check out"]):
        return get_booking_information(message)

    return (
        "I can help with room availability, booking information, "
        "customer records and restaurant order status."
    )


def get_accountant_ai_information(message):
    msg = message.lower().strip()

    restricted = [
        "salary", "employee name", "staff name",
        "customer name", "customer details",
        "supplier details", "individual customer",
        "individual staff", "invoice details",
        "transaction details", "personal details",
        "employee details", "staff details",
        "customer list", "all customers",
        "payment details", "supplier name",
        "individual records"
    ]

    if any(term in msg for term in restricted):
        return "Sorry, individual records and confidential details are not available. You can ask about Reports and report summaries."

    connection = get_db_connection()

    try:
        def format_status_report(title, rows):
            if not rows:
                return f"{title}: No records found."

            return title + ":\n" + "\n".join(
                f"{row[0]}: {row[1]}" for row in rows
            )

        if any(term in msg for term in ["sales revenue", "sales report"]):
            value = connection.execute(
                "SELECT COALESCE(SUM(total_amount), 0) FROM sales"
            ).fetchone()[0]
            return f"Sales Revenue Report: {value:.2f}"

        if any(term in msg for term in ["purchase expense", "purchase report"]):
            value = connection.execute(
                "SELECT COALESCE(SUM(total_cost), 0) FROM purchases"
            ).fetchone()[0]
            return f"Purchase Expense Report: {value:.2f}"

        if "room status" in msg:
            rows = connection.execute(
                "SELECT status, COUNT(*) FROM rooms GROUP BY status"
            ).fetchall()
            return format_status_report("ROOM STATUS REPORT", rows)

        if "booking status" in msg:
            rows = connection.execute(
                "SELECT status, COUNT(*) FROM bookings GROUP BY status"
            ).fetchall()
            return format_status_report("BOOKING STATUS REPORT", rows)

        if "payment status" in msg:
            rows = connection.execute(
                "SELECT payment_status, COUNT(*) FROM payments GROUP BY payment_status"
            ).fetchall()
            return format_status_report("PAYMENT STATUS REPORT", rows)

        if "food order status" in msg or "food orders status" in msg:
            rows = connection.execute(
                "SELECT status, COUNT(*) FROM food_orders GROUP BY status"
            ).fetchall()
            return format_status_report("FOOD ORDER STATUS REPORT", rows)

        report_queries = {
            "total rooms": ("Total Rooms", "SELECT COUNT(*) FROM rooms"),
            "total customers": ("Total Customers", "SELECT COUNT(*) FROM customers"),
            "total bookings": ("Total Bookings", "SELECT COUNT(*) FROM bookings"),
            "total staff": ("Total Staff", "SELECT COUNT(*) FROM staff"),
            "paid revenue": (
                "Paid Revenue",
                "SELECT COALESCE(SUM(amount), 0) FROM payments WHERE payment_status = 'Paid'"
            ),
            "total revenue": (
                "Paid Revenue",
                "SELECT COALESCE(SUM(amount), 0) FROM payments WHERE payment_status = 'Paid'"
            ),
            "revenue": (
                "Paid Revenue",
                "SELECT COALESCE(SUM(amount), 0) FROM payments WHERE payment_status = 'Paid'"
            ),
            "purchase cost": (
                "Purchase Cost",
                "SELECT COALESCE(SUM(total_cost), 0) FROM purchases"
            ),
            "sales amount": (
                "Sales Amount",
                "SELECT COALESCE(SUM(total_amount), 0) FROM sales"
            )
        }

        for keyword, (label, sql) in report_queries.items():
            if keyword in msg:
                value = connection.execute(sql).fetchone()[0]
                return f"{label}: {value:.2f}" if isinstance(value, float) else f"{label}: {value}"

        total_rooms = connection.execute(
            "SELECT COUNT(*) FROM rooms"
        ).fetchone()[0]
        total_customers = connection.execute(
            "SELECT COUNT(*) FROM customers"
        ).fetchone()[0]
        total_bookings = connection.execute(
            "SELECT COUNT(*) FROM bookings"
        ).fetchone()[0]
        total_staff = connection.execute(
            "SELECT COUNT(*) FROM staff"
        ).fetchone()[0]
        revenue = connection.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM payments WHERE payment_status = 'Paid'"
        ).fetchone()[0]
        purchase_cost = connection.execute(
            "SELECT COALESCE(SUM(total_cost), 0) FROM purchases"
        ).fetchone()[0]
        sales_amount = connection.execute(
            "SELECT COALESCE(SUM(total_amount), 0) FROM sales"
        ).fetchone()[0]

        if any(term in msg for term in ["report summary", "hotel summary", "overall summary", "summary report"]):
            return (
                "HOTEL REPORT SUMMARY\n"
                f"Total Rooms: {total_rooms}\n"
                f"Total Customers: {total_customers}\n"
                f"Total Bookings: {total_bookings}\n"
                f"Total Staff: {total_staff}\n"
                f"Paid Revenue: Rs. {revenue:.2f}\n"
                f"Purchase Cost: Rs. {purchase_cost:.2f}\n"
                f"Sales Amount: Rs. {sales_amount:.2f}"
            )

        return (
            "I can help with approved hotel reports only. "
            "Please ask about total rooms, total customers, total bookings, "
            "total staff, paid revenue, sales revenue, purchase expense, "
            "room status, booking status, payment status or food order status."
        )

    finally:
        connection.close()


# ---------------------------------
# AI HOTEL ASSISTANT CHAT
# ---------------------------------

@app.route("/ai-chat", methods=["POST"])
@roles_required("Manager", "Receptionist", "Accountant", "Staff")
def ai_chat():

    data = request.get_json()

    if not data or not isinstance(data.get("message"), str):
        return jsonify({"error": "Please enter a message."}), 400

    message = data["message"].strip()

    if not message:
        return jsonify({"error": "Message cannot be empty."}), 400

    if len(message) > 2000:
        return jsonify({"error": "Message is too long."}), 400

    msg = message.lower()

    msg = message.lower()

    # ROLE-BASED AI ACCESS
    current_role = session.get("role")

    if current_role == "Staff":
        if msg in ["hi", "hello", "hey", "good morning", "good afternoon", "good evening"]:
            reply = "Hello! I can help you check your assigned tasks, task status and due dates."
        elif any(term in msg for term in [
            "task", "tasks", "assignment", "assignments",
            "pending", "completed", "in progress",
            "overdue", "due date", "my work", "mera kaam",
            "mere task", "mere tasks", "mera task",
            "kaam", "?????", "?????"
        ]):
            reply = get_my_staff_task_information(message)
        else:
            reply = (
                "I can only help with your assigned tasks, "
                "task status and due dates."
            )

        return jsonify({
            "reply": reply,
            "mode": "database"
        })

    elif current_role == "Receptionist":
        reply = get_receptionist_ai_information(message)

        return jsonify({
            "reply": reply,
            "mode": "database"
        })

    elif current_role == "Accountant":
        reply = get_accountant_ai_information(message)

        return jsonify({
            "reply": reply,
            "mode": "database"
        })

    # MANAGER HOTEL REPORT SUMMARY
    if current_role == "Manager" and any(term in msg for term in [
        "report summary", "overall summary", "summary report"
    ]):
        reply = get_accountant_ai_information(message)
        return jsonify({
            "reply": reply,
            "mode": "database"
        })

    # AI GUEST AND REVENUE CONNECTION ROUTING
    guest_revenue_keywords = [
        "guest and revenue connection",
        "guest revenue analysis",
        "customer revenue connection",
        "customer booking and revenue",
        "repeat customer revenue analysis",
        "guest financial analysis",
        "customer billing analysis"
    ]

    # AI ROOM AND BOOKING EFFICIENCY ROUTING
    room_booking_keywords = [
        "room and booking efficiency",
        "room booking efficiency",
        "room occupancy analysis",
        "room wise booking performance",
        "room and booking connection",
        "room booking performance analysis",
        "hotel room efficiency"
    ]

    # AI RESTAURANT AND CUSTOMER INSIGHTS ROUTING
    restaurant_customer_keywords = [
        "restaurant and customer insights",
        "restaurant customer analysis",
        "customer food order analysis",
        "customer restaurant connection",
        "food order customer analysis",
        "restaurant customer performance",
        "customer wise food orders"
    ]

    if any(keyword in msg for keyword in restaurant_customer_keywords):
        try:
            reply = get_restaurant_customer_insights(message)
            return jsonify({
                "reply": reply,
                "mode": "database"
            })
        except Exception as e:
            print("Restaurant Customer Insights Error:", e)
            return jsonify({
                "error": "Unable to generate restaurant and customer insights."
            }), 500

    if any(keyword in msg for keyword in room_booking_keywords):
        try:
            reply = get_room_booking_efficiency(message)
            return jsonify({
                "reply": reply,
                "mode": "database"
            })
        except Exception as e:
            print("Room Booking Efficiency Error:", e)
            return jsonify({
                "error": "Unable to generate room and booking efficiency analysis."
            }), 500

    if any(keyword in msg for keyword in guest_revenue_keywords):
        try:
            reply = get_guest_revenue_connection(message)
            return jsonify({
                "reply": reply,
                "mode": "database"
            })
        except Exception as e:
            print("Guest Revenue Routing Error:", e)
            return jsonify({
                "error": "Unable to generate guest and revenue analysis."
            }), 500

    # AI BUSINESS PERFORMANCE INSIGHTS ROUTING
    business_insights_keywords = [
        "overall business performance",
        "business performance insights",
        "room utilization insights",
        "customer and booking performance",
        "customer booking performance",
        "restaurant performance insights",
        "expense control insights",
        "revenue performance insights",
        "business improvement recommendations",
        "business recommendations",
        "hotel improvement recommendations"
    ]

    if any(word in msg for word in business_insights_keywords):
        try:
            reply = get_business_performance_insights(message)

            return jsonify({
                "reply": reply,
                "mode": "database"
            })

        except Exception as e:
            print("Business Performance Insights Error:", e)
            return jsonify({
                "error": "Unable to retrieve business performance insights."
            }), 500
            # AI OPERATIONAL EFFICIENCY & SMART ALERTS ROUTING
    operational_alert_keywords = [
        "operational alerts",
        "operational efficiency",
        "smart alerts",
        "hotel alerts",
        "pending food orders alert",
        "available rooms without bookings",
        "pending payment alerts",
        "operational warnings",
        "hotel operational status"
    ]

    if any(keyword in msg for keyword in operational_alert_keywords):
        try:
            reply = get_operational_alerts(message)
            return jsonify({"reply": reply})
        except Exception as e:
            print("Operational Alerts Routing Error:", e)
            return jsonify({
                "reply": "Unable to generate operational alerts right now."
            }), 500

    # AI PREDICTIVE ANALYTICS ROUTING
    predictive_keywords = [
        "predictive analytics",
        "business forecasting",
        "booking demand forecast",
        "future booking demand",
        "revenue forecast",
        "future revenue",
        "room demand prediction",
        "restaurant demand trends",
        "business growth forecast",
        "future business trends"
    ]

    if any(keyword in msg for keyword in predictive_keywords):
        try:
            reply = get_predictive_analytics(message)
            return jsonify({"reply": reply})
        except Exception as e:
            print("Predictive Analytics Routing Error:", e)
            return jsonify({
                "reply": "Unable to generate predictive analytics right now."
            }),

    # AI SMART HOTEL RECOMMENDATIONS ROUTING
    smart_recommendation_keywords = [
        "smart hotel recommendations",
        "hotel recommendations",
        "hotel decision support",
        "room pricing recommendations",
        "room pricing suggestions",
        "customer service improvement",
        "restaurant recommendations",
        "expense optimization",
        "management decision support",
        "hotel improvement suggestions",
         "how can i improve customer service",
        "improve customer service",
        "restaurant improvement recommendations",
    ]

    if any(keyword in msg for keyword in smart_recommendation_keywords):
        try:
            reply = get_smart_hotel_recommendations(message)
            return jsonify({"reply": reply})
        except Exception as e:
            print("Smart Recommendations Routing Error:", e)
            return jsonify({
                "reply": "Unable to generate hotel recommendations right now."
            }), 500
            # AI AUTOMATED HOTEL REPORT ROUTING
    report_keywords = [
        "daily hotel report",
        "daily report",
        "today hotel report",
        "weekly hotel report",
        "weekly report",
        "last 7 days report",
        "monthly hotel report",
        "monthly report",
        "this month report",
        "automated hotel report",
        "generate hotel report",
        "hotel performance report",
        "hotel business report",
        "generate today's hotel report",
    ]

    if any(keyword in msg for keyword in report_keywords):
        try:
            reply = get_automated_hotel_report(message)
            return jsonify({"reply": reply})
        except Exception as e:
            print("Automated Hotel Report Error:", e)
            return jsonify({
                "reply": "Unable to generate the hotel report right now."
            }), 500
# CUSTOMER QUESTIONS
    customer_keywords = [
        "customer", "customers",
        "guest", "guests"
    ]


    # CUSTOMER QUESTIONS
    customer_keywords = [
        "customer", "customers",
        "guest", "guests"
    ]

    if any(word in msg for word in customer_keywords):
        try:
            reply = get_customer_information(message)

            return jsonify({
                "reply": reply,
                "mode": "database"
            })

        except Exception as e:
            print("Customer Intelligence Error:", e)

            return jsonify({
                "error": "Unable to retrieve customer information."
            })
    # PROFIT ANALYSIS INTELLIGENCE QUESTIONS
    profit_keywords = [
        "business financial summary",
        "financial summary",
        "profit analysis",
        "net profit",
        "net loss",
        "profit margin",
        "profit and loss",
        "profit or loss",
        "revenue versus expenses",
        "revenue vs expenses",
        "business expenses",
        "financial performance",
        "payment financial summary",
        "food order value",
        "sales and food order",
        "sales revenue and food order",
        "compare business revenue and expenses",
        "compare revenue and expenses",
        "business revenue versus expenses",
    ]

    if any(word in msg for word in profit_keywords):
        try:
            reply = get_profit_analysis_information(message)

            return jsonify({
                "reply": reply,
                "mode": "database"
            })

        except Exception as e:
            print("Profit Analysis Error:", e)
            return jsonify({
                "error": "Unable to retrieve profit analysis."
            }), 500

    # DASHBOARD INTELLIGENCE QUESTIONS
    dashboard_keywords = [
        "hotel overview",
        "hotel dashboard overview",
        "hotel summary",
        "overall hotel",
        "hotel performance",
        "room performance",
        "room overview",
        "room status summary",
        "booking performance",
        "booking overview",
        "booking summary",
        "staff performance",
        "staff overview",
        "salary expense overview",
        "revenue overview",
        "hotel revenue",
        "revenue summary",
        "expense overview",
        "hotel expenses",
        "expense summary"
    ]

    if any(word in msg for word in dashboard_keywords):
        try:
            reply = get_dashboard_information(message)

            return jsonify({
                "reply": reply,
                "mode": "database"
            })

        except Exception as e:
            print("Dashboard Intelligence Error:", e)

            return jsonify({
                "error": "Unable to retrieve dashboard information."
            }), 500
    # STAFF QUESTIONS
    staff_keywords = [
        "staff", "employee", "employees",
        "salary expense", "total salary",
        "highest paid", "highest salary",
        "position wise", "staff by position",
        "salary analysis", "average salary",
        "salary by position", "position salary",
        "joining date", "joined this month",
         "recently joined", "oldest staff",
        "experience analysis", "most experienced staff",
        "less than 1 year", "more than 5 years",
                "task", "tasks",
        "pending tasks", "completed tasks",
        "overdue tasks", "in progress",
        "employee wise tasks", "staff wise tasks",
    ]

    if any(word in msg for word in staff_keywords):
        try:
            if any(keyword in msg for keyword in [
                "staff and operations analysis",
                "staff operations analysis",
                "operational workload",
                "employee workload analysis",
                "workload analysis"
            ]):
                reply = get_staff_operations_analysis(message)
            else:
                reply = get_staff_information(message)

            return jsonify({
                "reply": reply,
                "mode": "database"
            })

        except Exception as e:
            print("Staff Intelligence Error:", e)

            return jsonify({
                "error": "Unable to retrieve staff information."
            }), 500
            # BILLING AND PAYMENT INTELLIGENCE QUESTIONS
    # AI FINANCIAL DEPARTMENT COMPARISON ROUTING
    financial_keywords = [
        "financial department comparison",
        "financial comparison",
        "cross department financial",
        "finance overview",
        "financial overview"
    ]

    if any(keyword in msg for keyword in financial_keywords):
        try:
            reply = get_financial_department_comparison(message)

            return jsonify({
                "reply": reply,
                "mode": "database"
            })

        except Exception as e:
            print("Financial Comparison Error:", e)

            return jsonify({
                "error": "Unable to retrieve financial comparison."
            }), 500

    billing_keywords = [
        "total bills",
        "bill count",
        "total billed revenue",
        "total bill amount",
        "total payments received",
        "payments received",
        "total payment collection",
        "pending payments",
        "payment status analysis",
        "payment method analysis",
        "recent bills",
        "latest bills"
    ]

    if any(word in msg for word in billing_keywords):
        try:
            reply = get_billing_payment_information(message)

            return jsonify({
                "reply": reply,
                "mode": "database"
            })

        except Exception as e:
            print("Billing Intelligence Error:", e)

            return jsonify({
                "error": "Unable to retrieve billing information."
            }), 500
            # PURCHASE INTELLIGENCE QUESTIONS
    purchase_keywords = [
        "today's purchases",
        "today purchases",
        "most purchased",
        "item wise purchase",
        "item-wise purchase",
        "purchase item analysis",
        "highest purchase item",
        "purchase quantity analysis"
    ]

    if any(word in msg for word in purchase_keywords):
        try:
            reply = get_purchase_information(message)

            return jsonify({
                "reply": reply,
                "mode": "database"
            })

        except Exception as e:
            print("Purchase Intelligence Error:", e)

            return jsonify({
                "error": "Unable to retrieve purchase information."
            }), 500
    # SUPPLIER AND PURCHASE QUESTIONS
    supplier_keywords = [
        "supplier", "suppliers",
        "purchase", "purchases",
        "purchase spending",
        "purchase cost",
        "purchase amount",
        "top supplier",
        "highest spending supplier",
        "supplier wise",
        "supplier-wise",
        "recent purchases",
        "latest purchases"
    ]

    if any(word in msg for word in supplier_keywords):
        try:
            reply = get_supplier_information(message)

            return jsonify({
                "reply": reply,
                "mode": "database"
            })

        except Exception as e:
            print("Supplier Intelligence Error:", e)

            return jsonify({
                "error": "Unable to retrieve supplier information."
            }), 500
            # RESTAURANT AND FOOD QUESTIONS
    food_keywords = [
        "food order", "food orders",
        "restaurant", "food revenue",
        "food sales", "food item",
        "food items", "most ordered",
        "order status", "today's food",
        "today food", "recent food",
        "recent orders", "latest food orders",
    ]

    if any(word in msg for word in food_keywords):
        try:
            reply = get_food_information(message)

            return jsonify({
                "reply": reply,
                "mode": "database"
            })

        except Exception as e:
            print("Food Intelligence Error:", e)

            return jsonify({
                "error": "Unable to retrieve food order information."
            }),
    # SALES INTELLIGENCE QUESTIONS
    sales_keywords = [
        "total sales",
        "sales count",
        "today's sales",
        "today sales",
        "sales revenue",
        "total revenue",
        "most sold",
        "best selling",
        "sales item",
        "item wise sales",
        "item-wise sales",
        "recent sales",
        "latest sales",
        "highest revenue item"
    ]

    if any(word in msg for word in sales_keywords):
        try:
            reply = get_sales_information(message)

            return jsonify({
                "reply": reply,
                "mode": "database"
            })

        except Exception as e:
            print("Sales Intelligence Error:", e)

            return jsonify({
                "error": "Unable to retrieve sales information."
            }), 500
    # BOOKING QUESTIONS
    booking_keywords = [
        "booking", "bookings", "reservation",
        "confirmed", "cancelled", "canceled",
        "check-in", "checked-in", "check-out",
        "checked-out", "??????", "?????????"
    ]

    if any(word in msg for word in booking_keywords):
        try:
            reply = get_booking_information(message)

            return jsonify({
                "reply": reply,
                "mode": "database"
            })

        except Exception:
            return jsonify({
                "error": "Unable to retrieve booking information."
            }), 500

    # ROOM QUESTIONS
    room_keywords = [
        "room", "rooms", "available", "occupied",
        "????", "????", "????", "???",
        "price", "????", "????? ??"
    ]

    if any(word in msg for word in room_keywords):
        try:
            reply = get_room_information(message)

            return jsonify({
                "reply": reply,
                "mode": "database"
            })

        except Exception:
            return jsonify({
                "error": "Unable to retrieve room information."
            }), 500

    # GREETING
    if msg in [
        "hi", "hello", "hey", "??????", "???????"
    ]:
        reply = (
            "Hello! Welcome to your Hotel Assistant. "
            "You can ask me about rooms, bookings and customers."
        )

    else:
        reply = (
            "I can currently answer live room, booking and customer questions. "
            "More hotel features will be added next."
        )

    return jsonify({
        "reply": reply,
        "mode": "demo"
    })

# ---------------------------------
def get_my_staff_task_information(message):
    connection = get_db_connection()

    try:
        user_id = session.get("user_id")

        if not user_id:
            return "Please login first."

        user = connection.execute(
            """
            SELECT staff_id
            FROM users
            WHERE id = ? AND role = 'Staff'
            """,
            (user_id,)
        ).fetchone()

        if not user or user["staff_id"] is None:
            return "Your account is not linked to an employee."

        staff_id = user["staff_id"]
        msg = message.lower()

        if any(word in msg for word in ["overdue", "late", "past due"]):
            condition = """
                AND due_date IS NOT NULL
                AND due_date != ''
                AND date(due_date) < date('now')
                AND status != 'Completed'
            """
        elif "pending" in msg:
            condition = "AND status = 'Pending'"
        elif "completed" in msg:
            condition = "AND status = 'Completed'"
        elif "in progress" in msg:
            condition = "AND status = 'In Progress'"
        else:
            condition = ""

        tasks = connection.execute(
            f"""
            SELECT task_title, description, status,
                   assigned_date, due_date, completed_at
            FROM staff_tasks
            WHERE staff_id = ?
            {condition}
            ORDER BY id DESC
            """,
            (staff_id,)
        ).fetchall()

        if not tasks:
            return "No matching tasks found in your assigned tasks."

        reply = "YOUR TASK INFORMATION:\n"

        for task in tasks:
            reply += (
                f"\nTask: {task['task_title']}"
                f"\nDescription: {task['description'] or 'Not provided'}"
                f"\nStatus: {task['status']}"
                f"\nAssigned Date: {task['assigned_date'] or 'Not available'}"
                f"\nDue Date: {task['due_date'] or 'Not set'}"
                "\n--------------------\n"
            )

        return reply

    finally:
        connection.close()


# AI STAFF INTELLIGENCE
# ---------------------------------

def get_staff_operations_analysis(message):

    connection = get_db_connection()

    try:
        # 1. STAFF SUMMARY
        staff_data = connection.execute("""
            SELECT
                COUNT(*) AS total_staff,
                COALESCE(SUM(salary), 0) AS total_salary
            FROM staff
        """).fetchone()

        # 2. TASK STATUS SUMMARY
        task_data = connection.execute("""
            SELECT
                COUNT(*) AS total_tasks,
                SUM(CASE WHEN status = 'Pending' THEN 1 ELSE 0 END) AS pending,
                SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END) AS completed,
                SUM(CASE WHEN status = 'In Progress' THEN 1 ELSE 0 END) AS in_progress,
                SUM(
                    CASE
                        WHEN due_date IS NOT NULL
                        AND due_date != ''
                        AND date(due_date) < date('now')
                        AND status != 'Completed'
                        THEN 1 ELSE 0
                    END
                ) AS overdue
            FROM staff_tasks
        """).fetchone()

        # 3. EMPLOYEE-WISE WORKLOAD
        employee_data = connection.execute("""
            SELECT
                staff.name,
                staff.position,
                COUNT(staff_tasks.id) AS total_tasks,
                SUM(
                    CASE WHEN staff_tasks.status = 'Pending'
                    THEN 1 ELSE 0 END
                ) AS pending_tasks,
                SUM(
                    CASE WHEN staff_tasks.status = 'Completed'
                    THEN 1 ELSE 0 END
                ) AS completed_tasks
            FROM staff
            LEFT JOIN staff_tasks
                ON staff.id = staff_tasks.staff_id
            GROUP BY staff.id
            ORDER BY total_tasks DESC, staff.name
        """).fetchall()

        # 4. POSITION-WISE OPERATIONS
        position_data = connection.execute("""
            SELECT
                staff.position,
                COUNT(DISTINCT staff.id) AS total_staff,
                COUNT(staff_tasks.id) AS total_tasks
            FROM staff
            LEFT JOIN staff_tasks
                ON staff.id = staff_tasks.staff_id
            GROUP BY staff.position
            ORDER BY total_tasks DESC
        """).fetchall()

        total_staff = staff_data["total_staff"]
        total_tasks = task_data["total_tasks"] or 0
        pending = task_data["pending"] or 0
        completed = task_data["completed"] or 0
        in_progress = task_data["in_progress"] or 0
        overdue = task_data["overdue"] or 0

        reply = (
            "STAFF & OPERATIONS ANALYSIS\n"
            "============================\n\n"
            f"Total Staff Members: {total_staff}\n"
            f"Total Salary Expense: Rs. {staff_data['total_salary']:,.2f}\n\n"
            "TASK PERFORMANCE:\n"
            f"Total Tasks: {total_tasks}\n"
            f"Pending Tasks: {pending}\n"
            f"Completed Tasks: {completed}\n"
            f"In Progress Tasks: {in_progress}\n"
            f"Overdue Tasks: {overdue}\n\n"
        )

        # 5. EMPLOYEE-WISE WORKLOAD REPORT
        reply += "EMPLOYEE-WISE WORKLOAD:\n"

        if employee_data:
            for employee in employee_data:
                reply += (
                    f"\nEmployee: {employee['name']}\n"
                    f"Position: {employee['position']}\n"
                    f"Total Tasks: {employee['total_tasks']}\n"
                    f"Pending: {employee['pending_tasks'] or 0}\n"
                    f"Completed: {employee['completed_tasks'] or 0}\n"
                    "--------------------\n"
                )
        else:
            reply += "No staff members available.\n"

        # 6. POSITION-WISE OPERATIONS
        reply += "\nPOSITION-WISE OPERATIONS:\n"

        if position_data:
            for position in position_data:
                reply += (
                    f"\nPosition: {position['position']}\n"
                    f"Staff Members: {position['total_staff']}\n"
                    f"Assigned Tasks: {position['total_tasks']}\n"
                )
        else:
            reply += "No position data available.\n"

        # 7. OPERATIONAL OBSERVATIONS
        reply += "\nOPERATIONAL OBSERVATIONS:\n"

        if total_staff == 0:
            reply += "- No staff members are registered.\n"

        if total_tasks == 0:
            reply += "- No staff tasks have been assigned.\n"

        if overdue > 0:
            reply += f"- Attention required: {overdue} tasks are overdue.\n"

        if pending > 0:
            reply += f"- {pending} tasks are still pending.\n"

        if completed > 0:
            reply += f"- {completed} tasks have been completed.\n"

        if total_tasks > 0 and completed == total_tasks:
            reply += "- All assigned tasks are completed.\n"

        return reply

    finally:
        connection.close()

def get_staff_information(message):
    connection = get_db_connection()
    try:
        message = message.lower().strip()

        # 1. TOTAL STAFF COUNT
        if ("total staff" in message or "staff count" in message) and not any(term in message for term in ["salary", "payroll", "expense"]):

            total = connection.execute(
                "SELECT COUNT(*) AS total FROM staff"
            ).fetchone()["total"]

            return f"Total Staff Members: {total}"

        # 2. SHOW ALL STAFF
        elif any(term in message for term in [
            "show all staff",
            "list all staff",
            "show all employees",
            "list all employees",
            "show employees",
            "list employees",
            "employee list",
            "show staff",
            "list staff",
            "staff information",
            "information staff",
            "show information",
            "list staff members"
        ]):

            staff_list = connection.execute(
                "SELECT name, position, phone, salary FROM staff ORDER BY id DESC"
            ).fetchall()

            if not staff_list:
                return "No staff members found."

            reply = "STAFF DETAILS:\n"

            for staff in staff_list:
                reply += (
                    f"\nName: {staff['name']}"
                    f"\nPosition: {staff['position']}"
                    f"\nPhone: {staff['phone']}"
                    f"\nSalary: {staff['salary']}"
                    "\n------------------"
                )

            return reply

        # 3. SEARCH STAFF BY NAME
        elif "search staff" in message or "find staff" in message:

            name = message.replace("search staff", "").replace(
                "find staff", ""
            ).strip()

            if not name:
                return "Please provide a staff name to search."

            staff = connection.execute(
                "SELECT name, position, phone, salary FROM staff WHERE name LIKE ?",
                (f"%{name}%",)
            ).fetchall()

            if not staff:
                return f"No staff found with name: {name}"

            reply = "STAFF SEARCH RESULTS:\n"

            for person in staff:
                reply += (
                    f"\nName: {person['name']}"
                    f"\nPosition: {person['position']}"
                    f"\nPhone: {person['phone']}"
                    f"\nSalary: {person['salary']}\n"
                )

            return reply

        # 4. POSITION-WISE STAFF COUNT
        elif "position wise" in message or "staff by position" in message:

            rows = connection.execute(
                """SELECT position, COUNT(*) AS total
                FROM staff
                GROUP BY position
                ORDER BY total DESC"""
            ).fetchall()

            if not rows:
                return "No staff position data available."

            reply = "POSITION-WISE STAFF SUMMARY:\n"

            for row in rows:
                reply += f"\n{row['position']}: {row['total']}"

            return reply

        # 5. TOTAL SALARY EXPENSE
        elif "total salary" in message or "salary expense" in message:

            total = connection.execute(
                "SELECT COALESCE(SUM(salary), 0) AS total FROM staff"
            ).fetchone()["total"]

            return f"Total Staff Salary Expense: {total:,.2f}"

        # 6. HIGHEST PAID STAFF
        elif "highest paid" in message or "highest salary" in message:

            staff = connection.execute(
                """SELECT name, position, salary
                FROM staff
                ORDER BY salary DESC
                LIMIT 1"""
            ).fetchone()

            if not staff:
                return "No staff records available."

            return (
                f"Highest Paid Staff:\n"
                f"Name: {staff['name']}\n"
                f"Position: {staff['position']}\n"
                f"Salary: {staff['salary']:,.2f}"
            )
                # 8. POSITION-WISE SALARY ANALYSIS
        elif "position salary" in message or "salary by position" in message:

            rows = connection.execute(
                """
                SELECT
                    position,
                    COUNT(*) AS total_staff,
                    COALESCE(SUM(salary), 0) AS total_salary,
                    COALESCE(AVG(salary), 0) AS average_salary
                FROM staff
                GROUP BY position
                ORDER BY total_salary DESC
                """
            ).fetchall()

            if not rows:
                return "No staff salary records available."

            reply = "POSITION-WISE SALARY ANALYSIS:\n"

            for row in rows:
                reply += (
                    f"\nPosition: {row['position']}"
                    f"\nStaff Count: {row['total_staff']}"
                    f"\nTotal Salary: {row['total_salary']:,.2f}"
                    f"\nAverage Salary: {row['average_salary']:,.2f}"
                    "\n------------------"
                )

            return reply
                # 9. STAFF JOINING DATE ANALYSIS
        elif (
            "joining date" in message
            or "joined this month" in message
            or "recently joined" in message
            or "oldest staff" in message
        ):

            # Total staff joined this month
            if "joined this month" in message:

                total = connection.execute(
                    """
                    SELECT COUNT(*) AS total
                    FROM staff
                    WHERE joining_date >= date('now', 'start of month')
                    AND joining_date <= date('now')
                    """
                ).fetchone()["total"]

                return f"Staff Joined This Month: {total}"

            # Recently joined staff (last 30 days)
            elif "recently joined" in message:

                rows = connection.execute(
                    """
                    SELECT name, position, joining_date
                    FROM staff
                    WHERE joining_date >= date('now', '-30 days')
                    AND joining_date <= date('now')
                    ORDER BY joining_date DESC
                    """
                ).fetchall()

                if not rows:
                    return "No recently joined staff found."

                reply = "RECENTLY JOINED STAFF:\n"

                for row in rows:
                    reply += (
                        f"\nName: {row['name']}"
                        f"\nPosition: {row['position']}"
                        f"\nJoining Date: {row['joining_date']}"
                        "\n------------------"
                    )

                return reply

            # Oldest joining-date staff
            elif "oldest staff" in message:

                staff = connection.execute(
                    """
                    SELECT name, position, joining_date
                    FROM staff
                    WHERE joining_date IS NOT NULL
                    AND joining_date != ''
                    ORDER BY joining_date ASC
                    LIMIT 1
                    """
                ).fetchone()

                if not staff:
                    return "No staff joining date records available."

                return (
                    f"Oldest Joining Staff:\n"
                    f"Name: {staff['name']}\n"
                    f"Position: {staff['position']}\n"
                    f"Joining Date: {staff['joining_date']}"
                )
                        # General joining date summary
            else:

                data = connection.execute(
                    """
                    SELECT
                        COUNT(*) AS total_staff,
                        MIN(joining_date) AS earliest_joining,
                        MAX(joining_date) AS latest_joining
                    FROM staff
                    WHERE joining_date IS NOT NULL
                    AND joining_date != ''
                    """
                ).fetchone()

                if data["total_staff"] == 0:
                    return "No staff joining date records available."

                return (
                    "STAFF JOINING DATE SUMMARY:\n"
                    f"Staff with Joining Dates: {data['total_staff']}\n"
                    f"Earliest Joining Date: {data['earliest_joining']}\n"
                    f"Latest Joining Date: {data['latest_joining']}"
                )
                # 10. STAFF EXPERIENCE ANALYSIS
        elif (
            "experience analysis" in message
            or "most experienced staff" in message
            or "less than 1 year" in message
            or "more than 5 years" in message
        ):

            # Most experienced staff
            if "most experienced staff" in message:

                staff = connection.execute(
                    """
                    SELECT name, position, joining_date,
                           CAST((julianday('now') - julianday(joining_date)) / 365.25 AS INTEGER) AS experience
                    FROM staff
                    WHERE joining_date IS NOT NULL
                    AND joining_date != ''
                    ORDER BY experience DESC
                    LIMIT 1
                    """
                ).fetchone()

                if not staff:
                    return "No staff experience records available."

                return (
                    f"Most Experienced Staff:\n"
                    f"Name: {staff['name']}\n"
                    f"Position: {staff['position']}\n"
                    f"Experience: {staff['experience']} years"
                )

            # Staff with less than 1 year experience
            elif "less than 1 year" in message:

                total = connection.execute(
                    """
                    SELECT COUNT(*) AS total
                    FROM staff
                    WHERE joining_date IS NOT NULL
                    AND joining_date != ''
                    AND julianday('now') - julianday(joining_date) < 365.25
                    AND julianday('now') >= julianday(joining_date)
                    """
                ).fetchone()["total"]

                return f"Staff with Less Than 1 Year Experience: {total}"

            # Staff with more than 5 years experience
            elif "more than 5 years" in message:

                total = connection.execute(
                    """
                    SELECT COUNT(*) AS total
                    FROM staff
                    WHERE joining_date IS NOT NULL
                    AND joining_date != ''
                    AND julianday('now') - julianday(joining_date) >= 1826.25
                    """
                ).fetchone()["total"]

                return f"Staff with More Than 5 Years Experience: {total}"

            # Overall staff experience summary
            else:

                data = connection.execute(
                    """
                    SELECT
                        COUNT(*) AS total_staff,
                        COALESCE(AVG(julianday('now') - julianday(joining_date)) / 365.25, 0) AS average_experience
                    FROM staff
                    WHERE joining_date IS NOT NULL
                    AND joining_date != ''
                    AND julianday('now') >= julianday(joining_date)
                    """
                ).fetchone()

                return (
                    f"STAFF EXPERIENCE ANALYSIS:\n"
                    f"Staff with Joining Dates: {data['total_staff']}\n"
                    f"Average Experience: {data['average_experience']:.2f} years"
                )
        # 7. STAFF SALARY ANALYSIS
        elif "salary analysis" in message or "average salary" in message:

            salary_data = connection.execute(
                """
                SELECT
                    COUNT(*) AS total_staff,
                    COALESCE(AVG(salary), 0) AS average_salary,
                    COALESCE(MAX(salary), 0) AS highest_salary,
                    COALESCE(MIN(salary), 0) AS lowest_salary,
                    COALESCE(SUM(salary), 0) AS total_salary
                FROM staff
                """
            ).fetchone()

            if salary_data["total_staff"] == 0:
                return "No staff records available for salary analysis."

            return (
                "STAFF SALARY ANALYSIS:\n"
                f"Total Staff: {salary_data['total_staff']}\n"
                f"Average Salary: {salary_data['average_salary']:,.2f}\n"
                f"Highest Salary: {salary_data['highest_salary']:,.2f}\n"
                f"Lowest Salary: {salary_data['lowest_salary']:,.2f}\n"
                f"Total Salary Expense: {salary_data['total_salary']:,.2f}"
            )
                # 11. STAFF TASK ANALYTICS

        elif "overdue tasks" in message or "overdue task" in message:

            tasks = connection.execute(
                """
                SELECT staff.name, staff_tasks.task_title,
                       staff_tasks.status, staff_tasks.due_date
                FROM staff_tasks
                JOIN staff ON staff.id = staff_tasks.staff_id
                WHERE staff_tasks.due_date IS NOT NULL
                AND staff_tasks.due_date != ''
                AND date(staff_tasks.due_date) < date('now')
                AND staff_tasks.status != 'Completed'
                ORDER BY staff_tasks.due_date
                """
            ).fetchall()

            if not tasks:
                return "No overdue staff tasks found."

            reply = "OVERDUE STAFF TASKS:\n"

            for task in tasks:
                reply += (
                    f"\nEmployee: {task['name']}"
                    f"\nTask: {task['task_title']}"
                    f"\nStatus: {task['status']}"
                    f"\nDue Date: {task['due_date']}\n"
                )

            return reply

        elif "pending tasks" in message or "pending task" in message:

            total = connection.execute(
                "SELECT COUNT(*) FROM staff_tasks WHERE status = 'Pending'"
            ).fetchone()[0]

            return f"Pending Staff Tasks: {total}"

        elif "completed tasks" in message or "completed task" in message:

            total = connection.execute(
                "SELECT COUNT(*) FROM staff_tasks WHERE status = 'Completed'"
            ).fetchone()[0]

            return f"Completed Staff Tasks: {total}"

        elif "in progress" in message:

            total = connection.execute(
                "SELECT COUNT(*) FROM staff_tasks WHERE status = 'In Progress'"
            ).fetchone()[0]

            return f"Staff Tasks In Progress: {total}"

        elif "employee wise tasks" in message or "staff wise tasks" in message:

            tasks = connection.execute(
                """
                SELECT staff.name, staff.position,
                       staff_tasks.task_title, staff_tasks.status,
                       staff_tasks.due_date
                FROM staff_tasks
                JOIN staff ON staff.id = staff_tasks.staff_id
                ORDER BY staff.name
                """
            ).fetchall()

            if not tasks:
                return "No staff tasks found."

            reply = "EMPLOYEE-WISE TASK REPORT:\n"

            for task in tasks:
                reply += (
                    f"\nEmployee: {task['name']}"
                    f"\nPosition: {task['position']}"
                    f"\nTask: {task['task_title']}"
                    f"\nStatus: {task['status']}"
                    f"\nDue Date: {task['due_date'] or 'Not Set'}\n"
                )

            return reply
        return "Please ask a valid staff-related question."

    finally:
        connection.close()

# ---------------------------------
# SUPPLIER INTELLIGENCE
# ---------------------------------

def get_supplier_information(message):
    connection = get_db_connection()

    try:
        message = message.lower().strip()

        # 1. TOTAL SUPPLIERS
        if "total suppliers" in message or "supplier count" in message:
            total = connection.execute(
                "SELECT COUNT(*) FROM suppliers"
            ).fetchone()[0]

            return f"Total Suppliers: {total}"

        # 2. SHOW ALL SUPPLIERS
        elif "show all suppliers" in message or "list all suppliers" in message:
            suppliers = connection.execute(
                "SELECT * FROM suppliers ORDER BY name"
            ).fetchall()

            if not suppliers:
                return "No suppliers found."

            reply = "ALL SUPPLIERS:\n"

            for supplier in suppliers:
                reply += (
                    f"\nName: {supplier['name']}"
                    f"\nPhone: {supplier['phone'] or 'Not Available'}"
                    f"\nEmail: {supplier['email'] or 'Not Available'}"
                    f"\nAddress: {supplier['address'] or 'Not Available'}\n"
                )

            return reply

        # 3. SUPPLIER CONTACT DETAILS
        elif any(term in message for term in [
            "supplier contact details",
            "supplier contact information",
            "contact details of supplier",
            "supplier phone number",
            "supplier email",
            "supplier address"
        ]):
            suppliers = connection.execute(
                "SELECT name, phone, email, address FROM suppliers ORDER BY name"
            ).fetchall()

            if not suppliers:
                return "No supplier contact details found."

            reply = "SUPPLIER CONTACT DETAILS:\n"

            for supplier in suppliers:
                reply += (
                    f"\nName: {supplier['name']}"
                    f"\nPhone: {supplier['phone'] or 'Not Available'}"
                    f"\nEmail: {supplier['email'] or 'Not Available'}"
                    f"\nAddress: {supplier['address'] or 'Not Available'}"
                    "\n------------------"
                )

            return reply

        # 4. SEARCH SUPPLIER
        elif "search supplier" in message or "find supplier" in message:
            keyword = (
                message.replace("search supplier", "")
                .replace("find supplier", "")
                .strip()
            )

            if not keyword:
                return "Please provide a supplier name to search."

            suppliers = connection.execute(
                """
                SELECT * FROM suppliers
                WHERE name LIKE ?
                ORDER BY name
                """,
                (f"%{keyword}%",)
            ).fetchall()

            if not suppliers:
                return f"No supplier found matching '{keyword}'."

            reply = "SUPPLIER SEARCH RESULTS:\n"

            for supplier in suppliers:
                reply += (
                    f"\nName: {supplier['name']}"
                    f"\nPhone: {supplier['phone'] or 'Not Available'}"
                    f"\nEmail: {supplier['email'] or 'Not Available'}"
                    f"\nAddress: {supplier['address'] or 'Not Available'}\n"
                )

            return reply

        # 4. TOTAL PURCHASES
        elif "total purchases" in message or "purchase count" in message:
            total = connection.execute(
                "SELECT COUNT(*) FROM purchases"
            ).fetchone()[0]

            return f"Total Purchase Records: {total}"

        # 5. TOTAL PURCHASE SPENDING
        elif (
            "total purchase spending" in message
            or "total purchase cost" in message
            or "total purchase amount" in message
        ):
            total = connection.execute(
                "SELECT COALESCE(SUM(total_cost), 0) FROM purchases"
            ).fetchone()[0]

            return f"Total Purchase Spending: {total:.2f}"

        # 6. SUPPLIER-WISE PURCHASE ANALYSIS
        elif "supplier wise" in message or "supplier-wise" in message:
            rows = connection.execute(
                """
                SELECT
                    suppliers.name,
                    COUNT(purchases.id) AS purchase_count,
                    COALESCE(SUM(purchases.total_cost), 0) AS total_spending
                FROM suppliers
                LEFT JOIN purchases
                    ON suppliers.id = purchases.supplier_id
                GROUP BY suppliers.id, suppliers.name
                ORDER BY total_spending DESC
                """
            ).fetchall()

            if not rows:
                return "No supplier records found."

            reply = "SUPPLIER-WISE PURCHASE ANALYSIS:\n"

            for row in rows:
                reply += (
                    f"\nSupplier: {row['name']}"
                    f"\nPurchase Records: {row['purchase_count']}"
                    f"\nTotal Spending: {row['total_spending']:.2f}\n"
                )

            return reply

        # 7. HIGHEST SPENDING SUPPLIER
        elif (
            "highest purchase supplier" in message
            or "top supplier" in message
            or "highest spending supplier" in message
        ):
            supplier = connection.execute(
                """
                SELECT
                    suppliers.name,
                    SUM(purchases.total_cost) AS total_spending
                FROM purchases
                JOIN suppliers
                    ON purchases.supplier_id = suppliers.id
                GROUP BY suppliers.id, suppliers.name
                ORDER BY total_spending DESC
                LIMIT 1
                """
            ).fetchone()

            if not supplier:
                return "No supplier purchase records found."

            return (
                f"Highest Spending Supplier: {supplier['name']}\n"
                f"Total Spending: {supplier['total_spending']:.2f}"
            )

        # 8. RECENT PURCHASES
        elif "recent purchases" in message or "latest purchases" in message:
            purchases = connection.execute(
                """
                SELECT
                    purchases.*,
                    suppliers.name AS supplier_name
                FROM purchases
                LEFT JOIN suppliers
                    ON purchases.supplier_id = suppliers.id
                ORDER BY purchases.purchase_date DESC, purchases.id DESC
                LIMIT 10
                """
            ).fetchall()

            if not purchases:
                return "No purchase records found."

            reply = "RECENT PURCHASES:\n"

            for purchase in purchases:
                reply += (
                    f"\nSupplier: {purchase['supplier_name'] or 'Not Assigned'}"
                    f"\nItem: {purchase['item_name']}"
                    f"\nQuantity: {purchase['quantity']}"
                    f"\nTotal Cost: {purchase['total_cost']:.2f}"
                    f"\nDate: {purchase['purchase_date']}\n"
                )

            return reply

        return "Please ask a valid supplier or purchase-related question."

    finally:
        connection.close()
# ---------------------------------
# RESTAURANT AND FOOD INTELLIGENCE
# ---------------------------------

def get_food_information(message):
    connection = get_db_connection()

    try:
        message = message.lower().strip()

        # 1. TOTAL FOOD ORDERS
        if "total food orders" in message or "food order count" in message:
            total = connection.execute(
                "SELECT COUNT(*) FROM food_orders"
            ).fetchone()[0]

            return f"Total Food Orders: {total}"

        # 2. TODAY'S FOOD ORDERS
        elif "today's food" in message or "today food" in message:
            total = connection.execute(
                """
                SELECT COUNT(*)
                FROM food_orders
                WHERE date(order_date) = date('now', 'localtime')
                """
            ).fetchone()[0]

            return f"Today's Food Orders: {total}"

        # 3. FOOD REVENUE ANALYSIS
        elif any(term in message for term in [
            "food revenue",
            "restaurant revenue",
            "total food sales",
            "food sales",
            "restaurant sales"
        ]):
            result = connection.execute(
                """
                SELECT
                    COUNT(*) AS total_orders,
                    COALESCE(SUM(quantity), 0) AS total_items,
                    COALESCE(SUM(price * quantity), 0) AS total_revenue
                FROM food_orders
                """
            ).fetchone()

            return (
                "FOOD REVENUE ANALYSIS:\n"
                f"Total Orders: {result['total_orders']}\n"
                f"Total Items Sold: {result['total_items']}\n"
                f"Total Food Revenue: {result['total_revenue']:.2f}"
            )

        # 4. MOST ORDERED FOOD ITEMS
        elif "most ordered" in message:
            rows = connection.execute(
                """
                SELECT
                    item_name,
                    SUM(quantity) AS total_quantity,
                    SUM(price * quantity) AS total_revenue
                FROM food_orders
                GROUP BY item_name
                ORDER BY total_quantity DESC
                LIMIT 5
                """
            ).fetchall()

            if not rows:
                return "No food orders found."

            reply = "MOST ORDERED FOOD ITEMS:\n"

            for row in rows:
                reply += (
                    f"\nItem: {row['item_name']}"
                    f"\nQuantity Sold: {row['total_quantity']}"
                    f"\nRevenue: {row['total_revenue']:.2f}\n"
                )

            return reply

        # 5. ORDER STATUS ANALYSIS
        elif "order status" in message:
            rows = connection.execute(
                """
                SELECT status, COUNT(*) AS total
                FROM food_orders
                GROUP BY status
                ORDER BY total DESC
                """
            ).fetchall()

            if not rows:
                return "No food order records found."

            reply = "FOOD ORDER STATUS ANALYSIS:\n"

            for row in rows:
                reply += (
                    f"\nStatus: {row['status']}"
                    f"\nTotal Orders: {row['total']}\n"
                )

            return reply

        # 6. RECENT FOOD ORDERS
        elif "recent food" in message or "recent orders" in message or "latest food orders" in message:
            rows = connection.execute(
                """
                SELECT
                    food_orders.*,
                    customers.name AS customer_name,
                    rooms.room_number
                FROM food_orders
                LEFT JOIN customers
                    ON food_orders.customer_id = customers.id
                LEFT JOIN rooms
                    ON food_orders.room_id = rooms.id
                ORDER BY food_orders.order_date DESC, food_orders.id DESC
                LIMIT 10
                """
            ).fetchall()

            if not rows:
                return "No food orders found."

            reply = "RECENT FOOD ORDERS:\n"

            for row in rows:
                reply += (
                    f"\nCustomer: {row['customer_name'] or 'Not Available'}"
                    f"\nRoom: {row['room_number'] or 'Not Assigned'}"
                    f"\nItem: {row['item_name']}"
                    f"\nQuantity: {row['quantity']}"
                    f"\nPrice per Item: {row['price']:.2f}"
                    f"\nTotal: {row['price'] * row['quantity']:.2f}"
                    f"\nDate: {row['order_date']}"
                    f"\nStatus: {row['status']}\n"
                )

            return reply

        # 7. FOOD ITEM-WISE SALES
        elif "item wise sales" in message or "item-wise sales" in message or "food item sales" in message:
            rows = connection.execute(
                """
                SELECT
                    item_name,
                    SUM(quantity) AS total_quantity,
                    SUM(price * quantity) AS total_revenue
                FROM food_orders
                GROUP BY item_name
                ORDER BY total_revenue DESC
                """
            ).fetchall()

            if not rows:
                return "No food item sales found."

            reply = "FOOD ITEM-WISE SALES:\n"

            for row in rows:
                reply += (
                    f"\nItem: {row['item_name']}"
                    f"\nQuantity Sold: {row['total_quantity']}"
                    f"\nTotal Revenue: {row['total_revenue']:.2f}\n"
                )

            return reply

        return "Please ask a valid restaurant or food-related question."

    finally:
        connection.close()
# ---------------------------------
# SALES INTELLIGENCE
# ---------------------------------

def get_sales_information(message):
    connection = get_db_connection()

    try:
        message = message.lower().strip()

        # 1. TODAY'S SALES
        if "today's sales" in message or "today sales" in message:
            result = connection.execute(
                """
                SELECT
                    COUNT(*) AS total_sales,
                    COALESCE(SUM(total_amount), 0) AS revenue
                FROM sales
                WHERE date(sale_date) = date('now', 'localtime')
                """
            ).fetchone()

            return (
                f"Today's Sales Records: {result['total_sales']}\n"
                f"Today's Sales Revenue: {result['revenue']:.2f}"
            )

        # 2. TOTAL SALES REVENUE
        elif (
            "sales revenue" in message
            or "total revenue" in message
        ):
            result = connection.execute(
                """
                SELECT
                    COUNT(*) AS total_sales,
                    COALESCE(SUM(quantity), 0) AS total_quantity,
                    COALESCE(SUM(total_amount), 0) AS revenue
                FROM sales
                """
            ).fetchone()

            return (
                "SALES REVENUE ANALYSIS:\n"
                f"Total Sales Records: {result['total_sales']}\n"
                f"Total Items Sold: {result['total_quantity']}\n"
                f"Total Sales Revenue: {result['revenue']:.2f}"
            )

        # 3. MOST SOLD ITEMS
        elif "most sold" in message or "best selling" in message:
            rows = connection.execute(
                """
                SELECT
                    item_name,
                    SUM(quantity) AS total_quantity,
                    SUM(total_amount) AS total_revenue
                FROM sales
                GROUP BY item_name
                ORDER BY total_quantity DESC
                LIMIT 5
                """
            ).fetchall()

            if not rows:
                return "No sales records found."

            reply = "MOST SOLD ITEMS:\n"

            for row in rows:
                reply += (
                    f"\nItem: {row['item_name']}"
                    f"\nQuantity Sold: {row['total_quantity']}"
                    f"\nRevenue: {row['total_revenue']:.2f}\n"
                )

            return reply

        # 4. SALES ITEM-WISE ANALYSIS
        elif (
            "item wise sales" in message
            or "item-wise sales" in message
            or "sales item analysis" in message
        ):
            rows = connection.execute(
                """
                SELECT
                    item_name,
                    SUM(quantity) AS total_quantity,
                    SUM(total_amount) AS total_revenue
                FROM sales
                GROUP BY item_name
                ORDER BY total_revenue DESC
                """
            ).fetchall()

            if not rows:
                return "No sales item records found."

            reply = "SALES ITEM-WISE ANALYSIS:\n"

            for row in rows:
                reply += (
                    f"\nItem: {row['item_name']}"
                    f"\nQuantity Sold: {row['total_quantity']}"
                    f"\nTotal Revenue: {row['total_revenue']:.2f}\n"
                )

            return reply

        # 5. RECENT SALES
        elif "recent sales" in message or "latest sales" in message:
            rows = connection.execute(
                """
                SELECT *
                FROM sales
                ORDER BY sale_date DESC, id DESC
                LIMIT 10
                """
            ).fetchall()

            if not rows:
                return "No sales records found."

            reply = "RECENT SALES:\n"

            for row in rows:
                reply += (
                    f"\nItem: {row['item_name']}"
                    f"\nQuantity: {row['quantity']}"
                    f"\nUnit Price: {row['unit_price']:.2f}"
                    f"\nTotal Amount: {row['total_amount']:.2f}"
                    f"\nSale Date: {row['sale_date']}\n"
                )

            return reply

        # 6. HIGHEST REVENUE ITEM
        elif "highest revenue item" in message:
            row = connection.execute(
                """
                SELECT
                    item_name,
                    SUM(total_amount) AS total_revenue
                FROM sales
                GROUP BY item_name
                ORDER BY total_revenue DESC
                LIMIT 1
                """
            ).fetchone()

            if not row:
                return "No sales records found."

            return (
                f"Highest Revenue Item: {row['item_name']}\n"
                f"Total Revenue: {row['total_revenue']:.2f}"
            )

        # 7. TOTAL SALES RECORDS
        elif (
            "total sales" in message
            or "sales count" in message
        ):
            total = connection.execute(
                "SELECT COUNT(*) FROM sales"
            ).fetchone()[0]

            return f"Total Sales Records: {total}"

        return "Please ask a valid sales-related question."

    finally:
        connection.close()
        # ---------------------------------
# PURCHASE INTELLIGENCE
# ---------------------------------

def get_purchase_information(message):
    connection = get_db_connection()

    try:
        message = message.lower().strip()

        # 1. TODAY'S PURCHASES
        if "today's purchases" in message or "today purchases" in message:
            result = connection.execute("""
                SELECT
                    COUNT(*) AS total_purchases,
                    COALESCE(SUM(quantity), 0) AS total_quantity,
                    COALESCE(SUM(total_cost), 0) AS total_spending
                FROM purchases
                WHERE date(purchase_date) = date('now', 'localtime')
            """).fetchone()

            return (
                "TODAY'S PURCHASE ANALYSIS:\n"
                f"Purchase Records: {result['total_purchases']}\n"
                f"Total Quantity: {result['total_quantity']}\n"
                f"Total Spending: {result['total_spending']:.2f}"
            )

        # 2. MOST PURCHASED ITEMS
        elif "most purchased" in message:
            rows = connection.execute("""
                SELECT
                    item_name,
                    SUM(quantity) AS total_quantity,
                    SUM(total_cost) AS total_cost
                FROM purchases
                GROUP BY item_name
                ORDER BY total_quantity DESC
                LIMIT 5
            """).fetchall()

            if not rows:
                return "No purchase records found."

            reply = "MOST PURCHASED ITEMS:\n"

            for row in rows:
                reply += (
                    f"\nItem: {row['item_name']}"
                    f"\nQuantity Purchased: {row['total_quantity']}"
                    f"\nTotal Cost: {row['total_cost']:.2f}\n"
                )

            return reply

        # 3. ITEM-WISE PURCHASE ANALYSIS
        elif (
            "item wise purchase" in message
            or "item-wise purchase" in message
            or "purchase item analysis" in message
        ):
            rows = connection.execute("""
                SELECT
                    item_name,
                    SUM(quantity) AS total_quantity,
                    SUM(total_cost) AS total_cost
                FROM purchases
                GROUP BY item_name
                ORDER BY total_cost DESC
            """).fetchall()

            if not rows:
                return "No purchase records found."

            reply = "ITEM-WISE PURCHASE ANALYSIS:\n"

            for row in rows:
                reply += (
                    f"\nItem: {row['item_name']}"
                    f"\nQuantity: {row['total_quantity']}"
                    f"\nTotal Cost: {row['total_cost']:.2f}\n"
                )

            return reply

        # 4. HIGHEST COST ITEM
        elif "highest purchase item" in message:
            row = connection.execute("""
                SELECT
                    item_name,
                    SUM(total_cost) AS total_cost
                FROM purchases
                GROUP BY item_name
                ORDER BY total_cost DESC
                LIMIT 1
            """).fetchone()

            if not row:
                return "No purchase records found."

            return (
                f"Highest Purchase Cost Item: {row['item_name']}\n"
                f"Total Cost: {row['total_cost']:.2f}"
            )

        # 5. TOTAL PURCHASE QUANTITY
        elif "purchase quantity analysis" in message:
            result = connection.execute("""
                SELECT
                    COUNT(*) AS total_records,
                    COALESCE(SUM(quantity), 0) AS total_quantity
                FROM purchases
            """).fetchone()

            return (
                "PURCHASE QUANTITY ANALYSIS:\n"
                f"Purchase Records: {result['total_records']}\n"
                f"Total Quantity Purchased: {result['total_quantity']}"
            )

        return "Please ask a valid purchase-related question."

    finally:
        connection.close()
        # ---------------------------------
# BILLING & PAYMENT INTELLIGENCE
# ---------------------------------

def get_billing_payment_information(message):
    connection = get_db_connection()

    try:
        message = message.lower().strip()

        # 1. TOTAL BILLS
        if "total bills" in message or "bill count" in message:
            total = connection.execute(
                "SELECT COUNT(*) FROM bills"
            ).fetchone()[0]

            return f"Total Bills: {total}"

        # 2. TOTAL BILLED REVENUE
        elif "total billed revenue" in message or "total bill amount" in message:
            result = connection.execute("""
                SELECT
                    COUNT(*) AS total_bills,
                    COALESCE(SUM(total_amount), 0) AS revenue
                FROM bills
            """).fetchone()

            return (
                "BILLING REVENUE ANALYSIS:\n"
                f"Total Bills: {result['total_bills']}\n"
                f"Total Billed Revenue: {result['revenue']:.2f}"
            )

        # 3. TOTAL PAYMENTS RECEIVED
        elif (
            "total payments received" in message
            or "payments received" in message
            or "total payment collection" in message
        ):
            result = connection.execute("""
                SELECT
                    COUNT(*) AS payment_count,
                    COALESCE(SUM(amount), 0) AS total_received
                FROM payments
                WHERE payment_status = 'Paid'
            """).fetchone()

            return (
                "PAYMENT COLLECTION ANALYSIS:\n"
                f"Paid Transactions: {result['payment_count']}\n"
                f"Total Payments Received: {result['total_received']:.2f}"
            )

        # 4. PENDING PAYMENTS
        elif "pending payments" in message:
            result = connection.execute("""
                SELECT
                    COUNT(*) AS pending_count,
                    COALESCE(SUM(amount), 0) AS pending_amount
                FROM payments
                WHERE payment_status = 'Pending'
            """).fetchone()

            return (
                "PENDING PAYMENT ANALYSIS:\n"
                f"Pending Transactions: {result['pending_count']}\n"
                f"Pending Amount: {result['pending_amount']:.2f}"
            )

        # 5. PAYMENT STATUS ANALYSIS
        elif "payment status analysis" in message:
            rows = connection.execute("""
                SELECT
                    payment_status,
                    COUNT(*) AS total_transactions,
                    COALESCE(SUM(amount), 0) AS total_amount
                FROM payments
                GROUP BY payment_status
                ORDER BY total_transactions DESC
            """).fetchall()

            if not rows:
                return "No payment records found."

            reply = "PAYMENT STATUS ANALYSIS:\n"

            for row in rows:
                reply += (
                    f"\nStatus: {row['payment_status']}"
                    f"\nTransactions: {row['total_transactions']}"
                    f"\nAmount: {row['total_amount']:.2f}\n"
                )

            return reply

        # 6. PAYMENT METHOD ANALYSIS
        elif "payment method analysis" in message:
            rows = connection.execute("""
                SELECT
                    payment_method,
                    COUNT(*) AS total_transactions,
                    COALESCE(SUM(amount), 0) AS total_amount
                FROM payments
                GROUP BY payment_method
                ORDER BY total_amount DESC
            """).fetchall()

            if not rows:
                return "No payment records found."

            reply = "PAYMENT METHOD ANALYSIS:\n"

            for row in rows:
                reply += (
                    f"\nMethod: {row['payment_method'] or 'Not Specified'}"
                    f"\nTransactions: {row['total_transactions']}"
                    f"\nAmount: {row['total_amount']:.2f}\n"
                )

            return reply

        # 7. RECENT BILLS
        elif "recent bills" in message or "latest bills" in message:
            rows = connection.execute("""
                SELECT
                    bills.*,
                    customers.name AS customer_name
                FROM bills
                JOIN bookings ON bills.booking_id = bookings.id
                JOIN customers ON bookings.customer_id = customers.id
                ORDER BY bills.bill_date DESC, bills.id DESC
                LIMIT 10
            """).fetchall()

            if not rows:
                return "No bill records found."

            reply = "RECENT BILLS:\n"

            for row in rows:
                reply += (
                    f"\nCustomer: {row['customer_name']}"
                    f"\nBill ID: {row['id']}"
                    f"\nTotal Amount: {row['total_amount']:.2f}"
                    f"\nBill Date: {row['bill_date']}\n"
                )

            return reply

        return "Please ask a valid billing or payment-related question."

    finally:
        connection.close()


# ---------------------------------
# AI FINANCIAL DEPARTMENT COMPARISON
# ---------------------------------

def get_financial_department_comparison(message):

    connection = get_db_connection()

    try:
        # 1. SALES SUMMARY
        sales = connection.execute("""
            SELECT
                COUNT(*) AS records,
                COALESCE(SUM(quantity), 0) AS quantity,
                COALESCE(SUM(total_amount), 0) AS revenue
            FROM sales
        """).fetchone()

        # 2. PURCHASE SUMMARY
        purchases = connection.execute("""
            SELECT
                COUNT(*) AS records,
                COALESCE(SUM(quantity), 0) AS quantity,
                COALESCE(SUM(total_cost), 0) AS expenses
            FROM purchases
        """).fetchone()

        # 3. BILLING SUMMARY
        bills = connection.execute("""
            SELECT
                COUNT(*) AS total_bills,
                COALESCE(SUM(total_amount), 0) AS billed_revenue
            FROM bills
        """).fetchone()

        # 4. PAYMENT SUMMARY
        payments = connection.execute("""
            SELECT
                COUNT(*) AS total_transactions,

                COALESCE(SUM(
                    CASE WHEN payment_status = 'Paid'
                    THEN amount ELSE 0 END
                ), 0) AS received,

                SUM(
                    CASE WHEN payment_status = 'Paid'
                    THEN 1 ELSE 0 END
                ) AS paid_count,

                COALESCE(SUM(
                    CASE WHEN payment_status = 'Pending'
                    THEN amount ELSE 0 END
                ), 0) AS pending_amount,

                SUM(
                    CASE WHEN payment_status = 'Pending'
                    THEN 1 ELSE 0 END
                ) AS pending_count

            FROM payments
        """).fetchone()

        sales_revenue = sales["revenue"]
        purchase_expenses = purchases["expenses"]
        billed_revenue = bills["billed_revenue"]
        received = payments["received"]
        pending_amount = payments["pending_amount"]

        comparison = sales_revenue - purchase_expenses

        reply = (
            "FINANCIAL DEPARTMENT COMPARISON\n"
            "================================\n\n"

            "1. SALES PERFORMANCE\n"
            f"Sales Records: {sales['records']}\n"
            f"Items Sold: {sales['quantity']}\n"
            f"Sales Revenue: Rs. {sales_revenue:,.2f}\n\n"

            "2. PURCHASE PERFORMANCE\n"
            f"Purchase Records: {purchases['records']}\n"
            f"Items Purchased: {purchases['quantity']}\n"
            f"Purchase Expenses: Rs. {purchase_expenses:,.2f}\n\n"

            "3. BILLING PERFORMANCE\n"
            f"Total Bills: {bills['total_bills']}\n"
            f"Total Billed Revenue: Rs. {billed_revenue:,.2f}\n\n"

            "4. PAYMENT COLLECTION\n"
            f"Payment Transactions: {payments['total_transactions']}\n"
            f"Paid Transactions: {payments['paid_count'] or 0}\n"
            f"Payments Received: Rs. {received:,.2f}\n"
            f"Pending Transactions: {payments['pending_count'] or 0}\n"
            f"Pending Payment Amount: Rs. {pending_amount:,.2f}\n\n"

            "5. FINANCIAL COMPARISON\n"
            f"Sales Revenue: Rs. {sales_revenue:,.2f}\n"
            f"Purchase Expenses: Rs. {purchase_expenses:,.2f}\n"
            f"Sales Less Purchase Expenses: Rs. {comparison:,.2f}\n\n"

            "IMPORTANT NOTE:\n"
            "Sales less purchase expenses is only a basic comparison, "
            "not actual net profit. Other hotel expenses must also be "
            "considered.\n"
        )

        reply += "\nFINANCIAL OBSERVATIONS:\n"

        if sales_revenue == 0:
            reply += "- No sales revenue has been recorded.\n"

        if purchase_expenses == 0:
            reply += "- No purchase expenses have been recorded.\n"

        if billed_revenue == 0:
            reply += "- No billing revenue has been recorded.\n"

        if received == 0:
            reply += "- No paid payment transactions are recorded.\n"

        if pending_amount > 0:
            reply += (
                f"- Rs. {pending_amount:,.2f} in payments "
                "is currently pending.\n"
            )

        if sales_revenue > purchase_expenses:
            reply += "- Recorded sales revenue is higher than purchase expenses.\n"
        elif purchase_expenses > sales_revenue:
            reply += "- Purchase expenses are higher than recorded sales revenue.\n"
        else:
            reply += "- Sales revenue and purchase expenses are equal.\n"

        if billed_revenue > received:
            reply += "- Billed revenue is higher than recorded payments received.\n"

        return reply

    finally:
        connection.close()


def get_dashboard_information(message):
    import sqlite3

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    try:
        msg = message.lower().strip()

        # HOTEL OVERVIEW
        if any(word in msg for word in [
            "hotel overview", "hotel dashboard overview",
            "hotel summary", "overall hotel", "hotel performance"
        ]):
            cursor.execute("SELECT COUNT(*) FROM rooms")
            total_rooms = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM customers")
            total_customers = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM bookings")
            total_bookings = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM staff")
            total_staff = cursor.fetchone()[0]

            return (
                "HOTEL OVERVIEW"
                f"\\nTotal Rooms: {total_rooms}"
                f"\\nTotal Customers: {total_customers}"
                f"\\nTotal Bookings: {total_bookings}"
                f"\\nTotal Staff: {total_staff}"
            )

        # ROOM PERFORMANCE
        if any(word in msg for word in [
            "room performance", "room overview", "room status summary"
        ]):
            cursor.execute(
                "SELECT status, COUNT(*) AS total FROM rooms "
                "GROUP BY status ORDER BY status"
            )
            rows = cursor.fetchall()

            if not rows:
                return "No room records found."

            reply = "ROOM PERFORMANCE"
            for row in rows:
                reply += f"\\n{row['status']}: {row['total']}"

            return reply

        # BOOKING PERFORMANCE
        if any(word in msg for word in [
            "booking performance", "booking overview", "booking summary"
        ]):
            cursor.execute(
                "SELECT status, COUNT(*) AS total FROM bookings "
                "GROUP BY status ORDER BY status"
            )
            rows = cursor.fetchall()

            if not rows:
                return "No booking records found."

            reply = "BOOKING PERFORMANCE"
            for row in rows:
                reply += f"\\n{row['status']}: {row['total']}"

            return reply

        # STAFF PERFORMANCE
        if any(word in msg for word in [
            "staff performance", "staff overview", "salary expense overview"
        ]):
            cursor.execute("SELECT COUNT(*), COALESCE(SUM(salary), 0) FROM staff")
            total_staff, salary_expense = cursor.fetchone()

            return (
                "STAFF PERFORMANCE"
                f"\\nTotal Staff: {total_staff}"
                f"\\nTotal Salary Expense: {salary_expense:,.2f}"
            )

        # REVENUE OVERVIEW
        if any(word in msg for word in [
            "revenue overview", "hotel revenue", "revenue summary"
        ]):
            cursor.execute("SELECT COALESCE(SUM(total_amount), 0) FROM bills")
            billed_revenue = cursor.fetchone()[0]

            cursor.execute("SELECT COALESCE(SUM(total_amount), 0) FROM sales")
            sales_revenue = cursor.fetchone()[0]

            cursor.execute(
                "SELECT COALESCE(SUM(quantity * price), 0) FROM food_orders"
            )
            food_revenue = cursor.fetchone()[0]

            total_revenue = billed_revenue + sales_revenue + food_revenue

            return (
                "REVENUE OVERVIEW"
                f"\\nBilled Revenue: {billed_revenue:,.2f}"
                f"\\nSales Revenue: {sales_revenue:,.2f}"
                f"\\nFood Order Value: {food_revenue:,.2f}"
                f"\\nCombined Revenue: {total_revenue:,.2f}"
            )

        # EXPENSE OVERVIEW
        if any(word in msg for word in [
            "expense overview", "hotel expenses", "expense summary"
        ]):
            cursor.execute("SELECT COALESCE(SUM(total_cost), 0) FROM purchases")
            purchase_expense = cursor.fetchone()[0]

            cursor.execute("SELECT COALESCE(SUM(salary), 0) FROM staff")
            salary_expense = cursor.fetchone()[0]

            total_expenses = purchase_expense + salary_expense

            return (
                "EXPENSE OVERVIEW"
                f"\\nPurchase Expense: {purchase_expense:,.2f}"
                f"\\nStaff Salary Expense: {salary_expense:,.2f}"
                f"\\nCombined Expenses: {total_expenses:,.2f}"
            )

        return "Please ask a valid hotel dashboard-related question."

    finally:
        conn.close()




# ---------------------------------
# ADVANCED BUSINESS PROFIT ANALYSIS
# ---------------------------------

def get_profit_analysis_information(message):
    connection = get_db_connection()

    try:
        msg = message.lower().strip()

        billed_revenue = connection.execute(
            "SELECT COALESCE(SUM(total_amount), 0) FROM bills"
        ).fetchone()[0]

        sales_revenue = connection.execute(
            "SELECT COALESCE(SUM(total_amount), 0) FROM sales"
        ).fetchone()[0]

        food_order_value = connection.execute(
            "SELECT COALESCE(SUM(quantity * price), 0) FROM food_orders"
        ).fetchone()[0]

        purchase_expense = connection.execute(
            "SELECT COALESCE(SUM(total_cost), 0) FROM purchases"
        ).fetchone()[0]

        staff_salary = connection.execute(
            "SELECT COALESCE(SUM(salary), 0) FROM staff"
        ).fetchone()[0]

        payments_received = connection.execute(
            """SELECT COALESCE(SUM(amount), 0)
            FROM payments
            WHERE LOWER(payment_status) = 'paid'"""
        ).fetchone()[0]

        pending_payments = connection.execute(
            """SELECT COALESCE(SUM(amount), 0)
            FROM payments
            WHERE LOWER(payment_status) = 'pending'"""
        ).fetchone()[0]

        total_expenses = purchase_expense + staff_salary
        net_profit = billed_revenue - total_expenses

        if billed_revenue > 0:
            profit_margin = (net_profit / billed_revenue) * 100
        else:
            profit_margin = 0

        if "payment" in msg:
            return (
                "PAYMENT FINANCIAL SUMMARY"
                f"\nPayments Received: {payments_received:,.2f}"
                f"\nPending Payments: {pending_payments:,.2f}"
            )

        if "sales" in msg or "food order" in msg:
            return (
                "ADDITIONAL REVENUE SUMMARY"
                f"\nSales Revenue: {sales_revenue:,.2f}"
                f"\nFood Order Value: {food_order_value:,.2f}"
                "\nNote: These figures are separate from billed revenue "
                "to avoid possible double counting."
            )
        if (
            "compare" in msg
            or "versus" in msg
            or "revenue vs expenses" in msg
        ):
            result = "Profit" if net_profit > 0 else (
                "Loss" if net_profit < 0 else "Break-even"
            )

            return (
                "REVENUE VS EXPENSES ANALYSIS"
                f"\nBilled Revenue: {billed_revenue:,.2f}"
                f"\nTotal Expenses: {total_expenses:,.2f}"
                f"\nNet Result: {result}"
                f"\nNet Amount: {abs(net_profit):,.2f}"
            )

        if "expense" in msg:
            return (
                "BUSINESS EXPENSE SUMMARY"
                f"\nPurchase Expense: {purchase_expense:,.2f}"
                f"\nStaff Salary Expense: {staff_salary:,.2f}"
                f"\nTotal Expenses: {total_expenses:,.2f}"
            )

        if "margin" in msg:
            return (
                "PROFIT MARGIN ANALYSIS"
                f"\nBilled Revenue: {billed_revenue:,.2f}"
                f"\nNet Profit/Loss: {net_profit:,.2f}"
                f"\nProfit Margin: {profit_margin:.2f}%"
            )

        if "profit" in msg or "loss" in msg:
            result = "Profit" if net_profit > 0 else (
                "Loss" if net_profit < 0 else "Break-even"
            )

            return (
                "NET PROFIT / LOSS ANALYSIS"
                f"\nBilled Revenue: {billed_revenue:,.2f}"
                f"\nTotal Expenses: {total_expenses:,.2f}"
                f"\nNet Result: {result}"
                f"\nNet Amount: {abs(net_profit):,.2f}"
                f"\nProfit Margin: {profit_margin:.2f}%"
            )

        return (
            "BUSINESS FINANCIAL SUMMARY"
            f"\nBilled Revenue: {billed_revenue:,.2f}"
            f"\nTotal Expenses: {total_expenses:,.2f}"
            f"\nNet Profit/Loss: {net_profit:,.2f}"
            f"\nProfit Margin: {profit_margin:.2f}%"
            f"\nPayments Received: {payments_received:,.2f}"
            f"\nPending Payments: {pending_payments:,.2f}"
            f"\nSales Revenue (separate): {sales_revenue:,.2f}"
            f"\nFood Order Value (separate): {food_order_value:,.2f}"
        )

    finally:
        connection.close()

# ---------------------------------
# AI BUSINESS PERFORMANCE INSIGHTS
# ---------------------------------

def get_business_performance_insights(message):
    connection = get_db_connection()

    try:
        msg = message.lower().strip()

        # ROOM PERFORMANCE
        room_data = connection.execute("""
            SELECT
                COUNT(*) AS total_rooms,
                SUM(CASE WHEN LOWER(status) = 'available' THEN 1 ELSE 0 END) AS available_rooms
            FROM rooms
        """).fetchone()

        total_rooms = room_data["total_rooms"] or 0
        available_rooms = room_data["available_rooms"] or 0
        occupied_rooms = total_rooms - available_rooms

        occupancy_rate = (
            occupied_rooms / total_rooms * 100
            if total_rooms > 0 else 0
        )

        # BOOKING PERFORMANCE
        total_bookings = connection.execute(
            "SELECT COUNT(*) FROM bookings"
        ).fetchone()[0]

        # CUSTOMER PERFORMANCE
        total_customers = connection.execute(
            "SELECT COUNT(*) FROM customers"
        ).fetchone()[0]

        # RESTAURANT PERFORMANCE
        total_food_orders = connection.execute(
            "SELECT COUNT(*) FROM food_orders"
        ).fetchone()[0]

        pending_food_orders = connection.execute("""
            SELECT COUNT(*)
            FROM food_orders
            WHERE LOWER(status) = 'pending'
        """).fetchone()[0]

        food_order_value = connection.execute("""
            SELECT COALESCE(SUM(quantity * price), 0)
            FROM food_orders
        """).fetchone()[0]

        # REVENUE AND EXPENSE PERFORMANCE
        billed_revenue = connection.execute("""
            SELECT COALESCE(SUM(total_amount), 0)
            FROM bills
        """).fetchone()[0]

        purchase_expense = connection.execute("""
            SELECT COALESCE(SUM(total_cost), 0)
            FROM purchases
        """).fetchone()[0]

        salary_expense = connection.execute("""
            SELECT COALESCE(SUM(salary), 0)
            FROM staff
        """).fetchone()[0]

        total_expenses = purchase_expense + salary_expense

        net_result = billed_revenue - total_expenses

        # OVERALL BUSINESS PERFORMANCE
        if "overall" in msg or "business performance" in msg:
            return (
                "OVERALL BUSINESS PERFORMANCE INSIGHTS"
                f"\nTotal Rooms: {total_rooms}"
                f"\nAvailable Rooms: {available_rooms}"
                f"\nOccupied Rooms: {occupied_rooms}"
                f"\nRoom Occupancy Rate: {occupancy_rate:.2f}%"
                f"\nTotal Bookings: {total_bookings}"
                f"\nTotal Customers: {total_customers}"
                f"\nTotal Food Orders: {total_food_orders}"
                f"\nBilled Revenue: {billed_revenue:,.2f}"
                f"\nTotal Expenses: {total_expenses:,.2f}"
                f"\nNet Result: {net_result:,.2f}"
            )

        # ROOM UTILIZATION INSIGHTS
        if "room" in msg or "occupancy" in msg:
            recommendation = (
                "Consider improving room promotions and booking visibility."
                if total_rooms > 0 and occupancy_rate == 0
                else "Continue monitoring room availability and occupancy."
            )

            return (
                "ROOM UTILIZATION INSIGHTS"
                f"\nTotal Rooms: {total_rooms}"
                f"\nAvailable Rooms: {available_rooms}"
                f"\nOccupied Rooms: {occupied_rooms}"
                f"\nOccupancy Rate: {occupancy_rate:.2f}%"
                f"\nInsight: {recommendation}"
            )

        # CUSTOMER AND BOOKING INSIGHTS
        if "customer" in msg or "booking" in msg:
            return (
                "CUSTOMER AND BOOKING PERFORMANCE"
                f"\nTotal Customers: {total_customers}"
                f"\nTotal Bookings: {total_bookings}"
                "\nInsight: Monitor booking activity and customer engagement."
            )

        # RESTAURANT INSIGHTS
        if "restaurant" in msg or "food order" in msg:
            return (
                "RESTAURANT PERFORMANCE INSIGHTS"
                f"\nTotal Food Orders: {total_food_orders}"
                f"\nPending Food Orders: {pending_food_orders}"
                f"\nFood Order Value: {food_order_value:,.2f}"
                "\nInsight: Monitor pending orders and order completion."
            )

        # EXPENSE CONTROL INSIGHTS
        if "expense" in msg or "cost control" in msg:
            return (
                "EXPENSE CONTROL INSIGHTS"
                f"\nPurchase Expense: {purchase_expense:,.2f}"
                f"\nStaff Salary Expense: {salary_expense:,.2f}"
                f"\nTotal Expenses: {total_expenses:,.2f}"
                "\nInsight: Review purchase costs and operational expenses."
            )

        # REVENUE PERFORMANCE INSIGHTS
        if "revenue" in msg or "income" in msg:
            return (
                "REVENUE PERFORMANCE INSIGHTS"
                f"\nBilled Revenue: {billed_revenue:,.2f}"
                f"\nFood Order Value (separate): {food_order_value:,.2f}"
                "\nInsight: Monitor billing activity and additional service revenue."
            )

        # BUSINESS IMPROVEMENT RECOMMENDATIONS
        if "recommendation" in msg or "improve" in msg:
            recommendations = []

            if total_bookings == 0:
                recommendations.append(
                    "Increase booking visibility and customer outreach."
                )

            if total_rooms > 0 and occupancy_rate == 0:
                recommendations.append(
                    "Promote available rooms to attract bookings."
                )

            if pending_food_orders > 0:
                recommendations.append(
                    "Review pending food orders and update their status."
                )

            if total_customers == 0:
                recommendations.append(
                    "Focus on customer acquisition."
                )

            if not recommendations:
                recommendations.append(
                    "Continue monitoring hotel operations and performance."
                )

            return (
                "BUSINESS IMPROVEMENT RECOMMENDATIONS\n"
                + "\n".join(
                    f"{index}. {item}"
                    for index, item in enumerate(recommendations, start=1)
                )
            )

        return (
            "Please ask about overall business performance, "
            "room utilization, bookings, restaurant performance, "
            "revenue, expenses, or business recommendations."
        )

    finally:
        connection.close()

def get_operational_alerts(message):

    connection = get_db_connection()

    try:
        msg = message.lower().strip()
        alerts = []

        # PENDING FOOD ORDERS
        pending_food = connection.execute("""
            SELECT COUNT(*)
            FROM food_orders
            WHERE LOWER(status) = 'pending'
        """).fetchone()[0]

        if pending_food > 0:
            alerts.append(
                f"Pending Food Orders: {pending_food}. "
                "Please review and process pending food orders."
            )

        # AVAILABLE ROOMS WITHOUT BOOKINGS
        available_rooms = connection.execute("""
            SELECT COUNT(*)
            FROM rooms
            WHERE LOWER(status) = 'available'
        """).fetchone()[0]

        total_bookings = connection.execute("""
            SELECT COUNT(*)
            FROM bookings
        """).fetchone()[0]

        if available_rooms > 0:
            alerts.append(
                f"Available Rooms: {available_rooms}. "
                "Consider promoting available rooms to increase bookings."
            )

        # PENDING PAYMENTS
        pending_payments = connection.execute("""
            SELECT COUNT(*)
            FROM payments
            WHERE LOWER(payment_status) = 'pending'
        """).fetchone()[0]

        pending_amount = connection.execute("""
            SELECT COALESCE(SUM(amount), 0)
            FROM payments
            WHERE LOWER(payment_status) = 'pending'
        """).fetchone()[0]

        if pending_payments > 0:
            alerts.append(
                f"Pending Payments: {pending_payments} payment(s), "
                f"total amount Rs. {pending_amount:.2f}. "
                "Please review pending payments."
            )

        # BOOKING ACTIVITY ALERT
        if total_bookings == 0:
            alerts.append(
                "Booking Alert: No bookings are currently recorded. "
                "Consider improving booking visibility."
            )

        # FINAL RESPONSE
        if not alerts:
            return (
                "Operational Status: No major operational alerts found. "
                "Hotel operations are running smoothly based on the "
                "available database records."
            )

        return (
            "AI Operational Efficiency & Smart Alerts:\n\n"
            + "\n\n".join(
                f"{index}. {alert}"
                for index, alert in enumerate(alerts, start=1)
            )
        )

    except Exception as e:
        print("Operational Alerts Error:", e)
        return "Unable to generate operational alerts right now."

    finally:
        connection.close()

def get_predictive_analytics(message):

    connection = get_db_connection()

    try:
        msg = message.lower().strip()

        # BOOKING HISTORY
        booking_data = connection.execute("""
            SELECT
                COUNT(*) AS total_bookings,
                MIN(check_in) AS first_booking,
                MAX(check_in) AS latest_booking
            FROM bookings
        """).fetchone()

        total_bookings = booking_data["total_bookings"]

        # SALES HISTORY
        sales_data = connection.execute("""
            SELECT
                COUNT(*) AS total_sales,
                COALESCE(SUM(total_amount), 0) AS total_revenue,
                MIN(sale_date) AS first_sale,
                MAX(sale_date) AS latest_sale
            FROM sales
        """).fetchone()

        total_sales = sales_data["total_sales"]
        total_revenue = sales_data["total_revenue"]

        # BILLING HISTORY
        billing_data = connection.execute("""
            SELECT
                COUNT(*) AS total_bills,
                COALESCE(SUM(total_amount), 0) AS billed_revenue
            FROM bills
        """).fetchone()

        total_bills = billing_data["total_bills"]
        billed_revenue = billing_data["billed_revenue"]

        # ROOM DATA
        room_data = connection.execute("""
            SELECT
                COUNT(*) AS total_rooms,
                SUM(
                    CASE
                        WHEN LOWER(status) = 'available'
                        THEN 1 ELSE 0
                    END
                ) AS available_rooms
            FROM rooms
        """).fetchone()

        total_rooms = room_data["total_rooms"]
        available_rooms = room_data["available_rooms"] or 0

        # FOOD ORDER HISTORY
        food_data = connection.execute("""
            SELECT
                COUNT(*) AS total_orders,
                COALESCE(SUM(quantity), 0) AS total_quantity
            FROM food_orders
        """).fetchone()

        total_food_orders = food_data["total_orders"]

        # FORECAST READINESS
        booking_ready = total_bookings >= 30
        revenue_ready = total_sales >= 30 or total_bills >= 30

        response = [
            "AI Predictive Analytics & Business Forecasting",
            "",
            "1. BOOKING DEMAND ANALYSIS",
            f"Total recorded bookings: {total_bookings}",
            f"Total hotel rooms: {total_rooms}",
        ]

        if booking_ready:
            response.append(
                "Historical booking data is available for further "
                "demand forecasting."
            )
        else:
            response.append(
                "Insufficient booking history for reliable demand "
                "forecasting. More historical booking records are needed."
            )

        response.extend([
            "",
            "2. REVENUE ANALYSIS",
            f"Recorded sales transactions: {total_sales}",
            f"Sales revenue: Rs. {total_revenue:.2f}",
            f"Recorded bills: {total_bills}",
            f"Billed revenue: Rs. {billed_revenue:.2f}",
        ])

        if revenue_ready:
            response.append(
                "Revenue history is available for further trend analysis."
            )
        else:
            response.append(
                "Insufficient revenue history for reliable future "
                "revenue forecasting."
            )

        response.extend([
            "",
            "3. ROOM DEMAND ANALYSIS",
            f"Available rooms: {available_rooms}",
            f"Total rooms: {total_rooms}",
            "Room availability is based on current database status.",
            "",
            "4. RESTAURANT DEMAND ANALYSIS",
            f"Recorded food orders: {total_food_orders}",
            "",
            "5. BUSINESS GROWTH INSIGHTS",
        ])

        if total_bookings == 0:
            response.append(
                "Recommendation: Start recording bookings to build "
                "a reliable demand history."
            )

        if total_sales < 30 and total_bills < 30:
            response.append(
                "Recommendation: Maintain regular sales and billing "
                "records to analyze revenue trends."
            )

        if total_food_orders < 30:
            response.append(
                "Recommendation: Record more food orders to understand "
                "restaurant demand patterns."
            )

        response.extend([
            "",
            "Forecasting Note: These are historical data insights, "
            "not confirmed future predictions. Reliable forecasts "
            "require sufficient dated historical records."
        ])

        return "\n".join(response)

    except Exception as e:
        print("Predictive Analytics Error:", e)
        return "Unable to generate predictive analytics right now."

    finally:
        connection.close()

def get_smart_hotel_recommendations(message):

    connection = get_db_connection()

    try:
        # ROOM PRICING ANALYSIS
        room_data = connection.execute("""
            SELECT
                COUNT(*) AS total_rooms,
                AVG(price) AS average_price,
                MIN(price) AS minimum_price,
                MAX(price) AS maximum_price,
                SUM(
                    CASE WHEN LOWER(status) = 'available'
                    THEN 1 ELSE 0 END
                ) AS available_rooms
            FROM rooms
        """).fetchone()

        total_rooms = room_data["total_rooms"] or 0
        average_price = room_data["average_price"] or 0
        available_rooms = room_data["available_rooms"] or 0

        # CUSTOMER ANALYSIS
        customer_count = connection.execute("""
            SELECT COUNT(*) FROM customers
        """).fetchone()[0]

        # RESTAURANT ANALYSIS
        food_data = connection.execute("""
            SELECT
                COUNT(*) AS total_orders,
                SUM(
                    CASE WHEN LOWER(status) = 'pending'
                    THEN 1 ELSE 0 END
                ) AS pending_orders,
                COALESCE(SUM(quantity * price), 0) AS food_revenue
            FROM food_orders
        """).fetchone()

        total_food_orders = food_data["total_orders"] or 0
        pending_orders = food_data["pending_orders"] or 0
        food_revenue = food_data["food_revenue"] or 0

        # EXPENSE ANALYSIS
        purchase_expense = connection.execute("""
            SELECT COALESCE(SUM(total_cost), 0)
            FROM purchases
        """).fetchone()[0]

        staff_salary = connection.execute("""
            SELECT COALESCE(SUM(salary), 0)
            FROM staff
        """).fetchone()[0]

        total_expenses = purchase_expense + staff_salary

        # SALES ANALYSIS
        sales_revenue = connection.execute("""
            SELECT COALESCE(SUM(total_amount), 0)
            FROM sales
        """).fetchone()[0]

        # RECOMMENDATIONS
        recommendations = []

        # ROOM PRICING
        if total_rooms > 0:
            recommendations.append(
                f"Room Pricing: Current average room price is "
                f"Rs. {average_price:.2f}. Review room-wise pricing "
                "and compare it with demand and operating costs "
                "before making changes."
            )

        if available_rooms > 0:
            recommendations.append(
                f"Room Occupancy: {available_rooms} rooms are "
                "currently available. Improve room visibility "
                "and booking promotions."
            )

        # CUSTOMER SERVICE
        if customer_count == 0:
            recommendations.append(
                "Customer Service: Start maintaining customer "
                "records to understand guest requirements."
            )
        else:
            recommendations.append(
                f"Customer Service: {customer_count} customer "
                "records are available. Collect feedback to "
                "identify service improvements."
            )

        # RESTAURANT
        if pending_orders > 0:
            recommendations.append(
                f"Restaurant: {pending_orders} food orders are "
                "pending. Review order processing and completion."
            )

        if total_food_orders == 0:
            recommendations.append(
                "Restaurant: No food orders recorded. Monitor "
                "restaurant activity and customer demand."
            )

        # EXPENSE OPTIMIZATION
        recommendations.append(
            f"Expense Control: Recorded purchase expenses are "
            f"Rs. {purchase_expense:.2f} and staff salaries are "
            f"Rs. {staff_salary:.2f}. Review expenses regularly."
        )

        # MANAGEMENT DECISION SUPPORT
        recommendations.append(
            f"Management: Recorded sales revenue is "
            f"Rs. {sales_revenue:.2f}. Compare revenue, expenses "
            "and operational performance before major decisions."
        )

        recommendations.append(
            "Decision Support: Use actual booking history, "
            "customer feedback and room demand before changing "
            "room prices or business policies."
        )

        response = [
            "AI Smart Hotel Recommendations & Decision Support",
            "",
            f"Total Rooms: {total_rooms}",
            f"Average Room Price: Rs. {average_price:.2f}",
            f"Available Rooms: {available_rooms}",
            f"Total Customers: {customer_count}",
            f"Food Orders: {total_food_orders}",
            f"Pending Food Orders: {pending_orders}",
            f"Food Order Value: Rs. {food_revenue:.2f}",
            f"Sales Revenue: Rs. {sales_revenue:.2f}",
            f"Total Recorded Expenses: Rs. {total_expenses:.2f}",
            "",
            "RECOMMENDATIONS:"
        ]

        response.extend(
            f"{index}. {item}"
            for index, item in enumerate(recommendations, start=1)
        )

        return "\n".join(response)

    except Exception as e:
        print("Smart Hotel Recommendations Error:", e)
        return "Unable to generate hotel recommendations right now."

    finally:
        connection.close()

# ---------------------------------
# AI CROSS-DEPARTMENT INTELLIGENCE
# GUEST AND REVENUE CONNECTION
# ---------------------------------

def get_guest_revenue_connection(message):
    connection = get_db_connection()

    try:
        customer_data = connection.execute("""
            SELECT
                COUNT(DISTINCT c.id) AS total_customers,
                COUNT(DISTINCT b.customer_id) AS customers_with_bookings,
                COUNT(b.id) AS total_bookings
            FROM customers c
            LEFT JOIN bookings b
                ON c.id = b.customer_id
        """).fetchone()

        repeat_data = connection.execute("""
            SELECT COUNT(*) FROM (
                SELECT customer_id
                FROM bookings
                GROUP BY customer_id
                HAVING COUNT(*) > 1
            )
        """).fetchone()[0]

        bill_data = connection.execute("""
            SELECT
                COALESCE(SUM(total_amount), 0) AS billed_revenue,
                COUNT(*) AS total_bills
            FROM bills
        """).fetchone()

        payment_data = connection.execute("""
            SELECT
                COALESCE(SUM(
                    CASE
                        WHEN LOWER(payment_status) = 'paid'
                        THEN amount ELSE 0
                    END
                ), 0) AS received,
                COALESCE(SUM(
                    CASE
                        WHEN LOWER(payment_status) = 'pending'
                        THEN amount ELSE 0
                    END
                ), 0) AS pending,
                COUNT(*) AS total_payments
            FROM payments
        """).fetchone()

        total_customers = customer_data["total_customers"] or 0
        customers_with_bookings = (
            customer_data["customers_with_bookings"] or 0
        )
        total_bookings = customer_data["total_bookings"] or 0

        billed_revenue = bill_data["billed_revenue"] or 0
        total_bills = bill_data["total_bills"] or 0

        received = payment_data["received"] or 0
        pending = payment_data["pending"] or 0
        total_payments = payment_data["total_payments"] or 0

        average_bookings = (
            total_bookings / customers_with_bookings
            if customers_with_bookings else 0
        )

        response = [
            "AI Cross-Department Intelligence",
            "GUEST AND REVENUE CONNECTION",
            "",
            f"Total Customers: {total_customers}",
            f"Customers With Bookings: {customers_with_bookings}",
            f"Total Bookings: {total_bookings}",
            f"Repeat Customers: {repeat_data}",
            f"Average Bookings Per Booking Customer: {average_bookings:.2f}",
            "",
            "FINANCIAL CONNECTION",
            f"Total Bills: {total_bills}",
            f"Total Billed Revenue: Rs. {billed_revenue:.2f}",
            f"Payments Received: Rs. {received:.2f}",
            f"Pending Payment Amount: Rs. {pending:.2f}",
            f"Payment Records: {total_payments}",
            "",
            "AI OBSERVATIONS:"
        ]

        observations = []

        if total_customers == 0:
            observations.append(
                "No customer records are available for analysis."
            )
        elif customers_with_bookings == 0:
            observations.append(
                "Customer records exist, but no bookings are recorded."
            )
        else:
            observations.append(
                f"{customers_with_bookings} customers have made bookings."
            )

        if repeat_data > 0:
            observations.append(
                f"{repeat_data} customers have booked more than once. "
                "Review their feedback and service experience."
            )
        elif customers_with_bookings > 0:
            observations.append(
                "No repeat booking customers are currently recorded."
            )

        if pending > 0:
            observations.append(
                f"Rs. {pending:.2f} is marked as pending. "
                "Review pending payment records."
            )

        if billed_revenue > received:
            observations.append(
                "Billed revenue is higher than payments received. "
                "Review bill and payment reconciliation."
            )

        if not observations:
            observations.append(
                "No significant guest and revenue observations found."
            )

        response.extend(
            f"{index}. {item}"
            for index, item in enumerate(observations, start=1)
        )

        return "\n".join(response)

    except Exception as e:
        print("Guest Revenue Connection Error:", e)
        return "Unable to generate guest and revenue analysis."

    finally:
        connection.close()

# ---------------------------------
# AI CROSS-DEPARTMENT INTELLIGENCE
# ROOM AND BOOKING EFFICIENCY
# ---------------------------------

def get_room_booking_efficiency(message):

    connection = get_db_connection()

    try:
        room_data = connection.execute("""
            SELECT
                COUNT(*) AS total_rooms,
                SUM(CASE
                    WHEN LOWER(status) = 'available'
                    THEN 1 ELSE 0
                END) AS available_rooms,
                SUM(CASE
                    WHEN LOWER(status) = 'occupied'
                    THEN 1 ELSE 0
                END) AS occupied_rooms
            FROM rooms
        """).fetchone()

        booking_data = connection.execute("""
            SELECT
                COUNT(*) AS total_bookings,
                SUM(CASE
                    WHEN LOWER(status) IN ('confirmed', 'checked-in')
                    THEN 1 ELSE 0
                END) AS active_bookings,
                SUM(CASE
                    WHEN LOWER(status) = 'cancelled'
                    THEN 1 ELSE 0
                END) AS cancelled_bookings
            FROM bookings
        """).fetchone()

        room_performance = connection.execute("""
            SELECT
                r.room_number,
                r.room_type,
                r.status,
                COUNT(b.id) AS total_bookings,
                SUM(CASE
                    WHEN LOWER(COALESCE(b.status, ''))
                    IN ('confirmed', 'checked-in')
                    THEN 1 ELSE 0
                END) AS active_bookings
            FROM rooms r
            LEFT JOIN bookings b
                ON r.id = b.room_id
            GROUP BY
                r.id, r.room_number, r.room_type, r.status
            ORDER BY total_bookings DESC, r.room_number
        """).fetchall()

        total_rooms = room_data["total_rooms"] or 0
        available = room_data["available_rooms"] or 0
        occupied = room_data["occupied_rooms"] or 0

        total_bookings = booking_data["total_bookings"] or 0
        active_bookings = booking_data["active_bookings"] or 0
        cancelled = booking_data["cancelled_bookings"] or 0

        occupancy = (
            (occupied / total_rooms) * 100
            if total_rooms > 0 else 0
        )

        average_bookings = (
            total_bookings / total_rooms
            if total_rooms > 0 else 0
        )

        reply = (
            "AI CROSS-DEPARTMENT INTELLIGENCE\n"
            "ROOM AND BOOKING EFFICIENCY\n\n"
            "ROOM STATUS:\n"
            f"Total Rooms: {total_rooms}\n"
            f"Available Rooms: {available}\n"
            f"Occupied Rooms: {occupied}\n"
            f"Room Occupancy: {occupancy:.2f}%\n\n"
            "BOOKING PERFORMANCE:\n"
            f"Total Bookings: {total_bookings}\n"
            f"Active Bookings: {active_bookings}\n"
            f"Cancelled Bookings: {cancelled}\n"
            f"Average Bookings Per Room: {average_bookings:.2f}\n\n"
            "ROOM-WISE PERFORMANCE:\n"
        )

        if room_performance:
            for room in room_performance:
                reply += (
                    f"\nRoom {room['room_number']} "
                    f"({room['room_type']}): "
                    f"Status: {room['status']}, "
                    f"Total Bookings: {room['total_bookings']}, "
                    f"Active Bookings: {room['active_bookings']}"
                )
        else:
            reply += "\nNo rooms are registered."

        observations = []

        if total_rooms == 0:
            observations.append(
                "No rooms are registered in the hotel database."
            )

        if total_rooms > 0 and total_bookings == 0:
            observations.append(
                "Rooms exist, but no bookings are recorded."
            )

        if available > 0:
            observations.append(
                f"{available} rooms are currently available."
            )

        if occupied > 0:
            observations.append(
                f"{occupied} rooms are currently occupied."
            )

        if cancelled > 0:
            observations.append(
                f"{cancelled} bookings have been cancelled."
            )

        if total_rooms > 0 and occupancy == 100:
            observations.append(
                "All registered rooms are currently occupied."
            )

        if not observations:
            observations.append(
                "Room and booking records are available for analysis."
            )

        reply += "\n\nAI OBSERVATIONS:\n"

        for index, observation in enumerate(observations, 1):
            reply += f"{index}. {observation}\n"

        return reply

    finally:
        connection.close()

# ---------------------------------
# AI CROSS-DEPARTMENT INTELLIGENCE
# RESTAURANT AND CUSTOMER INSIGHTS
# ---------------------------------

def get_restaurant_customer_insights(message):

    connection = get_db_connection()

    try:
        summary = connection.execute("""
            SELECT
                COUNT(DISTINCT c.id) AS total_customers,
                COUNT(DISTINCT f.customer_id) AS ordering_customers,
                COUNT(f.id) AS total_orders,
                COALESCE(SUM(f.quantity), 0) AS total_items,
                COALESCE(SUM(f.price * f.quantity), 0) AS order_value
            FROM customers c
            LEFT JOIN food_orders f
                ON c.id = f.customer_id
        """).fetchone()

        customer_performance = connection.execute("""
            SELECT
                c.id,
                c.name,
                COUNT(f.id) AS total_orders,
                COALESCE(SUM(f.quantity), 0) AS total_items,
                COALESCE(SUM(f.price * f.quantity), 0) AS order_value
            FROM customers c
            LEFT JOIN food_orders f
                ON c.id = f.customer_id
            GROUP BY c.id, c.name
            ORDER BY total_orders DESC, c.name
            LIMIT 10
        """).fetchall()

        item_performance = connection.execute("""
            SELECT
                item_name,
                SUM(quantity) AS total_quantity,
                SUM(price * quantity) AS total_value
            FROM food_orders
            GROUP BY item_name
            ORDER BY total_quantity DESC
            LIMIT 5
        """).fetchall()

        status_data = connection.execute("""
            SELECT
                status,
                COUNT(*) AS total
            FROM food_orders
            GROUP BY status
            ORDER BY total DESC
        """).fetchall()

        total_customers = summary["total_customers"] or 0
        ordering_customers = summary["ordering_customers"] or 0
        total_orders = summary["total_orders"] or 0
        total_items = summary["total_items"] or 0
        order_value = summary["order_value"] or 0

        non_ordering = total_customers - ordering_customers

        average_orders = (
            total_orders / ordering_customers
            if ordering_customers > 0 else 0
        )

        reply = (
            "AI CROSS-DEPARTMENT INTELLIGENCE\n"
            "RESTAURANT AND CUSTOMER INSIGHTS\n\n"
            "CUSTOMER FOOD ACTIVITY:\n"
            f"Total Customers: {total_customers}\n"
            f"Customers With Food Orders: {ordering_customers}\n"
            f"Customers Without Food Orders: {non_ordering}\n"
            f"Total Food Orders: {total_orders}\n"
            f"Total Food Items Ordered: {total_items}\n"
            f"Average Orders Per Ordering Customer: "
            f"{average_orders:.2f}\n\n"
            "RESTAURANT ORDER VALUE:\n"
            f"Total Recorded Order Value: Rs. {order_value:.2f}\n\n"
            "CUSTOMER-WISE FOOD PERFORMANCE:\n"
        )

        if customer_performance:
            for customer in customer_performance:
                reply += (
                    f"\nCustomer: {customer['name']}\n"
                    f"Food Orders: {customer['total_orders']}\n"
                    f"Items Ordered: {customer['total_items']}\n"
                    f"Recorded Order Value: "
                    f"Rs. {customer['order_value']:.2f}\n"
                )
        else:
            reply += "\nNo customer records found.\n"

        reply += "\nMOST ORDERED FOOD ITEMS:\n"

        if item_performance:
            for item in item_performance:
                reply += (
                    f"\nItem: {item['item_name']}\n"
                    f"Quantity Ordered: {item['total_quantity']}\n"
                    f"Recorded Order Value: "
                    f"Rs. {item['total_value']:.2f}\n"
                )
        else:
            reply += "\nNo food items have been ordered.\n"

        reply += "\nFOOD ORDER STATUS:\n"

        if status_data:
            for status in status_data:
                reply += (
                    f"\n{status['status']}: {status['total']}"
                )
        else:
            reply += "\nNo food order status records found."

        observations = []

        if total_customers > 0 and total_orders == 0:
            observations.append(
                "Customer records exist, but no food orders are recorded."
            )

        if non_ordering > 0:
            observations.append(
                f"{non_ordering} customers have not placed food orders."
            )

        if ordering_customers > 0:
            observations.append(
                f"{ordering_customers} customers have used restaurant services."
            )

        if total_orders > 0:
            observations.append(
                f"The restaurant has recorded {total_orders} food orders."
            )

        if not observations:
            observations.append(
                "No customer or restaurant activity is available for analysis."
            )

        reply += "\n\nAI OBSERVATIONS:\n"

        for index, observation in enumerate(observations, 1):
            reply += f"{index}. {observation}\n"

        return reply

    finally:
        connection.close()

def get_automated_hotel_report(message):
    connection = get_db_connection()

    try:
        msg = message.lower()

        # REPORT DATE RANGE
        today = datetime.now().strftime("%Y-%m-%d")

        if "yesterday" in msg:
            report_date = (
                datetime.now() - timedelta(days=1)
            ).strftime("%Y-%m-%d")
            start_date = report_date
            end_date = report_date
            report_type = "DAILY HOTEL REPORT"

        elif "weekly" in msg or "last 7 days" in msg:
            start_date = (
                datetime.now() - timedelta(days=6)
            ).strftime("%Y-%m-%d")
            end_date = today
            report_type = "WEEKLY HOTEL REPORT"

        elif "monthly" in msg or "this month" in msg:
            start_date = datetime.now().replace(day=1).strftime("%Y-%m-%d")
            end_date = today
            report_type = "MONTHLY HOTEL REPORT"

        else:
            start_date = today
            end_date = today
            report_type = "DAILY HOTEL REPORT"

        # BOOKING REPORT
        bookings = connection.execute(
            """
            SELECT COUNT(*) AS total,
                   COALESCE(SUM(guests), 0) AS guests
            FROM bookings
            WHERE DATE(created_at) BETWEEN ? AND ?
            """,
            (start_date, end_date)
        ).fetchone()

        # PAYMENT REVENUE
        payments = connection.execute(
            """
            SELECT COALESCE(SUM(amount), 0) AS revenue,
                   COUNT(*) AS total
            FROM payments
            WHERE payment_status = 'Paid'
            AND DATE(payment_date) BETWEEN ? AND ?
            """,
            (start_date, end_date)
        ).fetchone()

        # PURCHASE EXPENSES
        purchases = connection.execute(
            """
            SELECT COALESCE(SUM(total_cost), 0) AS expenses,
                   COUNT(*) AS total
            FROM purchases
            WHERE DATE(purchase_date) BETWEEN ? AND ?
            """,
            (start_date, end_date)
        ).fetchone()

        # SALES REPORT
        sales = connection.execute(
            """
            SELECT COALESCE(SUM(total_amount), 0) AS revenue,
                   COUNT(*) AS total
            FROM sales
            WHERE DATE(sale_date) BETWEEN ? AND ?
            """,
            (start_date, end_date)
        ).fetchone()

        # RESTAURANT REPORT
        food = connection.execute(
            """
            SELECT COUNT(*) AS total_orders,
                   COALESCE(SUM(quantity * price), 0) AS order_value,
                   SUM(CASE WHEN status = 'Pending' THEN 1 ELSE 0 END)
                   AS pending_orders
            FROM food_orders
            WHERE DATE(order_date) BETWEEN ? AND ?
            """,
            (start_date, end_date)
        ).fetchone()

        # BILLING REPORT
        bills = connection.execute(
            """
            SELECT COUNT(*) AS total_bills,
                   COALESCE(SUM(total_amount), 0) AS billed_revenue
            FROM bills
            WHERE DATE(bill_date) BETWEEN ? AND ?
            """,
            (start_date, end_date)
        ).fetchone()

        # STAFF TASK REPORT
        tasks = connection.execute(
            """
            SELECT COUNT(*) AS total_tasks,
                   SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END)
                   AS completed_tasks
            FROM staff_tasks
            WHERE DATE(assigned_date) BETWEEN ? AND ?
            """,
            (start_date, end_date)
        ).fetchone()

        total_expenses = purchases["expenses"]
        net_sales = sales["revenue"] - total_expenses

        report = f"""
AI AUTOMATED HOTEL REPORT
{report_type}

Report Period: {start_date} to {end_date}

BOOKING PERFORMANCE:
Total Bookings: {bookings['total']}
Total Guests: {bookings['guests']}

PAYMENT PERFORMANCE:
Payments Received: Rs. {payments['revenue']:.2f}
Paid Transactions: {payments['total']}

SALES PERFORMANCE:
Sales Revenue: Rs. {sales['revenue']:.2f}
Sales Transactions: {sales['total']}

PURCHASE & EXPENSE REPORT:
Purchase Expenses: Rs. {total_expenses:.2f}
Purchase Transactions: {purchases['total']}

RESTAURANT PERFORMANCE:
Food Orders: {food['total_orders']}
Food Order Value: Rs. {food['order_value']:.2f}
Pending Orders: {food['pending_orders'] or 0}

BILLING PERFORMANCE:
Total Bills: {bills['total_bills']}
Billed Revenue: Rs. {bills['billed_revenue']:.2f}

STAFF TASK PERFORMANCE:
Assigned Tasks: {tasks['total_tasks']}
Completed Tasks: {tasks['completed_tasks'] or 0}

SALES MINUS PURCHASE EXPENSES:
Rs. {net_sales:.2f}

NOTE:
This is a database-based operational summary.
Sales minus purchase expenses is not net profit.
Staff salaries and other operating costs are not included
in this calculation.
"""

        return report

    finally:
        connection.close()


# RUN APPLICATION
# ---------------------------------

if __name__ == "__main__":
    import webbrowser
    from threading import Timer

    Timer(1, lambda: webbrowser.open("http://127.0.0.1:5000")).start()

    app.run(debug=os.getenv("FLASK_DEBUG", "False").lower() == "true", use_reloader=False)
