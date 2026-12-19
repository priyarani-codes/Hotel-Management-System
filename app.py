import os
import sqlite3
import math
from flask import Flask, render_template, request, redirect, url_for, session, flash
from functools import wraps
from datetime import datetime
from database.db import init_db

# ---------------------------------
# APP CONFIGURATION
# ---------------------------------

app = Flask(__name__)
app.secret_key = "hotel_management_secret_key"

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

@app.route("/dashboard")
@login_required
def dashboard():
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
@login_required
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
@login_required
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
@login_required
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
@login_required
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
@login_required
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
@login_required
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
@login_required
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
@login_required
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
@login_required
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
@login_required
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
# SUPPLIERS
# ---------------------------------

@app.route("/suppliers", methods=["GET", "POST"])
@login_required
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
@login_required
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
@login_required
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
@login_required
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
@login_required
def billing():
    connection = get_db_connection()

    if request.method == "POST":
        booking_id = request.form.get("booking_id")
        room_charges = request.form.get("room_charges", "0")
        food_charges = request.form.get("food_charges", "0")
        other_charges = request.form.get("other_charges", "0")
        payment_amount = request.form.get("payment_amount", "0")
        payment_method = request.form.get("payment_method", "Cash")

        try:
            room_charges = float(room_charges)
            food_charges = float(food_charges)
            other_charges = float(other_charges)
            payment_amount = float(payment_amount)

            amounts = [
                room_charges,
                food_charges,
                other_charges,
                payment_amount
            ]

            if any(
                value < 0 or not math.isfinite(value)
                for value in amounts
            ):
                raise ValueError

            booking_record = connection.execute(
                "SELECT * FROM bookings WHERE id = ?",
                (booking_id,)
            ).fetchone()

            if not booking_record:
                flash("Booking not found.", "danger")

            else:
                existing_bill = connection.execute(
                    "SELECT id FROM bills WHERE booking_id = ?",
                    (booking_id,)
                ).fetchone()

                if existing_bill:
                    flash("A bill already exists for this booking.", "warning")

                else:
                    total_amount = (
                        room_charges + food_charges + other_charges
                    )

                    if payment_amount > total_amount:
                        flash(
                            "Payment cannot exceed the bill amount.",
                            "danger"
                        )

                    else:
                        cursor = connection.execute(
                            """INSERT INTO bills
                            (booking_id, room_charges, food_charges,
                             other_charges, total_amount, bill_date)
                            VALUES (?, ?, ?, ?, ?, ?)""",
                            (
                                booking_id,
                                room_charges,
                                food_charges,
                                other_charges,
                                total_amount,
                                datetime.now().strftime("%Y-%m-%d")
                            )
                        )

                        bill_id = cursor.lastrowid

                        if payment_amount > 0:
                            payment_status = (
                                "Paid"
                                if payment_amount == total_amount
                                else "Pending"
                            )

                            connection.execute(
                                """INSERT INTO payments
                                (bill_id, amount, payment_method,
                                 payment_status, payment_date)
                                VALUES (?, ?, ?, ?, ?)""",
                                (
                                    bill_id,
                                    payment_amount,
                                    payment_method,
                                    payment_status,
                                    datetime.now().strftime("%Y-%m-%d")
                                )
                            )

                        connection.commit()
                        flash("Bill created successfully!", "success")

        except (ValueError, TypeError):
            flash("Please enter valid billing details.", "danger")

        connection.close()
        return redirect(url_for("billing"))

    bills = connection.execute(
        """SELECT bills.*, customers.name AS customer_name,
        bookings.check_in, bookings.check_out
        FROM bills
        JOIN bookings ON bills.booking_id = bookings.id
        JOIN customers ON bookings.customer_id = customers.id
        ORDER BY bills.id DESC"""
    ).fetchall()

    booking_list = connection.execute(
        """SELECT bookings.id, customers.name, rooms.room_number
        FROM bookings
        JOIN customers ON bookings.customer_id = customers.id
        JOIN rooms ON bookings.room_id = rooms.id
        WHERE bookings.id NOT IN (SELECT booking_id FROM bills)
        ORDER BY bookings.id DESC"""
    ).fetchall()

    payments = connection.execute(
        """SELECT payments.*, bills.total_amount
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


# ---------------------------------
# REPORTS
# ---------------------------------

@app.route("/reports")
@login_required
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

    connection.close()

    return render_template(
        "reports.html",
        total_rooms=total_rooms,
        total_customers=total_customers,
        total_bookings=total_bookings,
        total_staff=total_staff,
        revenue=revenue,
        purchase_cost=purchase_cost,
        sales_amount=sales_amount
    )


# ---------------------------------
# RUN APPLICATION
# ---------------------------------

if __name__ == "__main__":
    import webbrowser
    from threading import Timer

    # Use project folder as the working directory
    os.chdir(BASE_DIR)

    init_db()

    Timer(
        1.5,
        lambda: webbrowser.open("http://127.0.0.1:5000")
    ).start()

    app.run(debug=True, use_reloader=False)