# Hotel Management System

A Full-Stack Hotel Management System developed using Python Flask, SQLite, HTML, CSS, JavaScript, and AI integration.

## Project Overview

This application manages daily hotel operations through a centralized system with role-based access control, staff task management, billing, reports, and AI-powered hotel intelligence.

## Features

- User Authentication and Role-Based Access Control (RBAC)
- Manager Dashboard
- Room Management
- Customer Management
- Booking Management
- Check-in and Check-out
- Staff Management
- Staff Task Assignment and Tracking
- Restaurant and Food Order Management
- Supplier Management
- Sales and Purchase Management
- Billing and Payment Management
- Reports and Data Visualization
- Excel and PDF Report Downloads
- AI Hotel Assistant
- AI Business Insights and Operational Intelligence

## Role-Based Access Control

The application supports four user roles. Each user must log in using their own account.

| Role | Accessible Modules |
|---|---|
| Manager | All modules, dashboard, user management, staff management, and all staff tasks |
| Receptionist | Rooms, customers, bookings, check-in/check-out, and restaurant |
| Accountant | Suppliers, sales, purchases, billing, payments, and reports |
| Staff | Staff Tasks page and tasks assigned to their linked employee account |

### Manager

- Has access to all hotel management modules.
- Can create and manage user accounts.
- Can add, edit, and delete staff members.
- Can assign tasks to staff members.
- Can view and manage all assigned staff tasks.
- Can access AI Assistant and hotel reports.

### Receptionist

- Can manage rooms and customers.
- Can manage bookings and cancellations.
- Can perform check-in and check-out operations.
- Can manage restaurant orders.
- Cannot access Manager-only or Accountant-only modules.

### Accountant

- Can manage suppliers.
- Can access sales and purchase operations.
- Can manage billing and payments.
- Can view and download reports.
- Cannot access Receptionist-only or Staff-only modules.

### Staff

- Can access the Staff Tasks page.
- Can view only tasks assigned to their linked employee account.
- Can update the status of their own assigned tasks.
- Cannot assign tasks to other employees.
- Cannot manage staff members or access other departments.

## Demo Accounts

The local demo database is configured with four role-based accounts.

| Role | Username | Linked Employee |
|---|---|---|
| Manager | `admin` | - |
| Receptionist | `receptionist` | - |
| Accountant | `accountant` | - |
| Staff | `staff` | Rahul Sharma |

The Staff login is linked to Rahul Sharma's employee record. Staff users can access their own assigned tasks.

### Demo Login Passwords

Demo passwords are configured locally and are not published in this README. Change demo passwords before public deployment. Never commit passwords, secret keys, or private database files to GitHub.
## Technologies Used

| Technology | Purpose |
|---|---|
| Python | Backend Programming |
| Flask | Web Framework |
| SQLite | Database |
| HTML5 | Page Structure |
| CSS3 | Styling |
| JavaScript | Frontend Interaction |
| Bootstrap | Responsive UI |
| Jinja2 | Dynamic Templates |
| AI Integration | Hotel Intelligence |
| Git & GitHub | Version Control |

## Project Structure

```text
Hotel-Management-System/
|
|-- app.py
|-- requirements.txt
|-- .gitignore
|-- database/
|   |-- db.py
|-- static/
|   |-- css/
|   |   |-- style.css
|   |-- js/
|       |-- script.js
|-- templates/
|   |-- billing.html
|   |-- booking.html
|   |-- checkin.html
|   |-- customers.html
|   |-- dashboard.html
|   |-- login.html
|   |-- reports.html
|   |-- restaurant.html
|   |-- rooms.html
|   |-- sales.html
|   |-- staff.html
|   |-- staff_tasks.html
|   |-- suppliers.html
|   |-- manage_users.html
```

## Installation and Setup

### Requirements

- Python 3
- Visual Studio Code (recommended)
- PowerShell terminal
- Git

### Step 1: Clone the Repository

```powershell
git clone https://github.com/priyarani-codes/Hotel-Management-System.git
```

### Step 2: Open the Project Folder

```powershell
cd Hotel-Management-System
```

### Step 3: Create a Virtual Environment

```powershell
python -m venv .venv
```

### Step 4: Activate the Virtual Environment

```powershell
.venv\Scripts\Activate.ps1
```

### Step 5: Install Required Libraries

```powershell
pip install -r requirements.txt
```

### Step 6: Run the Application

```powershell
python app.py
```

### Step 7: Open in Browser

Visit:

```text
http://127.0.0.1:5000
```

## How to Run the Project Again

If the project is already installed:

1. Open the project folder in VS Code.
2. Open the PowerShell terminal.
3. Activate the virtual environment:

```powershell
.venv\Scripts\Activate.ps1
```

4. Start the application:

```powershell
python app.py
```

5. Open `http://127.0.0.1:5000` in your browser.

Keep the terminal running while using the application. Press `Ctrl + C` to stop the Flask server.

## Database

The project uses SQLite to store hotel management records.

The database is initialized through the application's database module. The local database file is not included in this GitHub repository.

## Security

- Login is required to access protected modules.
- Role-based permissions restrict access to unauthorized pages and actions.
- Staff accounts are linked to individual employee records.
- Staff members can access only their own assigned tasks.
- Manager-only operations are protected.
- Passwords and secret keys must remain private.

## Future Enhancements

- MySQL Database Integration
- Online Booking Functionality
- Cloud Deployment
- Additional AI-Powered Hotel Automation

## Project Objective

To develop a practical Full-Stack Hotel Management System demonstrating Python programming, web development, database management, authentication, role-based authorization, and AI integration.

## Developer

**Full-Stack Development Project**

GitHub: https://github.com/priyarani-codes

Repository: https://github.com/priyarani-codes/Hotel-Management-System

---

Thank you for visiting this project!
