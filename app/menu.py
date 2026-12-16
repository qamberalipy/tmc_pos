MENU = {
    "admin": [
        # --- BRANCH OPERATIONS (Top) ---
        {
            "section_heading": "Branch Operations",
            "label": "Dashboard", 
            "icon": "bi-house-door-fill", 
            "endpoint": "admin.view_admin_dashboard", 
            "css_class": "nav-group-dashboard"
        },
        {
            "label": "Booking", 
            "icon": "bi-calendar2-check", 
            "endpoint": None, 
            "css_class": "nav-group-booking",
            "children": [
                {"label": "Test Booking", "icon": "bi-clipboard-plus", "endpoint": "booking.view_test_booking"},
                {"label": "View Booking", "icon": "bi-list-check", "endpoint": "booking.view_view_booking"},
                {"label": "Appointments & Transfers", "icon": "bi-calendar2-range", "endpoint": "booking.view_appointments_transfers"},
                {"label": "Book Results", "icon": "bi-file-earmark-medical", "endpoint": "booking.view_booking_result"},
                {"label": "View Dues", "icon": "bi-cash-stack", "endpoint": "booking.view_dues"},
                {"label": "Technician Drive", "icon": "bi bi-folder2-open", "endpoint": "booking.view_technician_drive"}
            ]
        },
        {
            "label": "Films", 
            "icon": "bi bi-file-medical", 
            "endpoint": None, 
            "css_class": "nav-group-films",
            "children": [
                {"label": "Inventory Audit", "icon": "bi-file-earmark-post", "endpoint": "booking.view_films_inventory_audit"},
                {"label": "Films Usage", "icon": "bi-file-earmark-text", "endpoint": "booking.view_films_usage"}
            ]
        },
        {
            "label": "Transactions", 
            "icon": "bi-currency-exchange", 
            "endpoint": None, 
            "css_class": "nav-group-transactions",
            "children": [
                {"label": "Expense", "icon": "bi-wallet2", "endpoint": "transactions.view_expenses"},
                {"label": "Referral Share", "icon": "bi-cash-stack", "endpoint": "transactions.view_referral_share"},
                {"label": "Monthly Expense Log", "icon": "bi-journal-text", "endpoint": "transactions.view_monthly_expense_log"}
            ]
        },
        {
            "label": "Reports", 
            "icon": "bi-graph-up-arrow", 
            "endpoint": None, 
            "css_class": "nav-group-reports",
            "children": [
                {"label": "Daily Report", "icon": "bi-journal-text", "endpoint": "reports.view_daily_reports"},
                {"label": "Radiologist Logs", "icon": "bi-file-earmark-bar-graph", "endpoint": "reports.view_radiologist_logs"},
                {"label": "Internal Reporting Logs", "icon": "bi-file-earmark-bar-graph", "endpoint": "reports.view_doctor_reporting_logs"},
                {"label":"Commision Report", "icon":"bi-file-earmark-bar-graph", "endpoint":"reports.view_monthly_commission_sheet"},
                {"label": "Monthly Case Logs", "icon": "bi-file-earmark-bar-graph", "endpoint": "reports.view_monthly_case_logs"},
                {"label": "Film Usage Log", "icon": "bi-file-earmark-text", "endpoint": "booking.view_film_usage_log"},
                {"label": "Monthly Expense Log", "icon": "bi-journal-text", "endpoint": "transactions.view_monthly_expense_log"}
            ]
        },
        # --- ADMIN FEATURES (Bottom) ---
        {
            "section_heading": "Administration",
            "label": "Spotlight",
            "icon": "bi-brightness-high-fill",
            "endpoint": "admin.view_spotlight",
            "css_class": "nav-group-dashboard"
        },
        {
            "label": "Case Status", 
            "icon": "bi-clipboard2-pulse", 
            "endpoint": None, 
            "css_class": "nav-group-case-status",
            "children": [
                {"label": "All Cases Statuses", "icon": "bi-collection", "endpoint": "booking.view_case_statuses"},
                {"label": "Refunded Cases", "icon": "bi-arrow-counterclockwise text-danger", "endpoint": "booking.view_case_statuses_refunded"}
            ]
        },
        {
            "label": "Approvals",
            "icon": "bi-shield-check",
            "endpoint": "admin.view_approvals",
            "css_class": "nav-group-approvals"
        },
        {
            "label": "Emails & WhatsApp",
            "icon": "bi-envelope-check-fill",
            "endpoint": "admin.view_notification_flows",
            "css_class": "nav-group-approvals"
        },
        {
            "label": "Financials",
            "icon": "bi-bank",
            "endpoint": "admin.view_financials",
            "css_class": "nav-group-financials"
        },
        {
            "label": "Employees & Payroll",
            "icon": "bi-people-fill",
            "endpoint": "admin.view_payroll",
            "css_class": "nav-group-payroll"
        },
        {
            "label": "Inventory",
            "icon": "bi-box-seam-fill",
            "endpoint": "inventory.view_admin_inventory",
            "css_class": "nav-group-films"
        },
        {
            "label": "Registration", 
            "icon": "bi-clipboard-data", 
            "endpoint": None, 
            "css_class": "nav-group-registration",
            "children": [
                {"label": "Test Reg", "icon": "bi-bag-plus-fill", "endpoint": "registrations.test_registration"},
                {"label": "View Test", "icon": "bi bi-eye-fill", "endpoint": "registrations.view_test_registration"},
                {"label": "Referred Dr Reg", "icon": "bi-person-fill-add", "endpoint": "registrations.referred_registration"},
                {"label": "Expense Head Reg", "icon": "bi-house-add-fill", "endpoint": "registrations.expense_registration"},
            ]
        },
        {
            "label": "Department", 
            "icon": "bi-bank2", 
            "endpoint": None, 
            "css_class": "nav-group-department",
            "children": [
                {"label": "User", "icon": "bi-person-fill-add", "endpoint": "users.view_user"},
                {"label": "Branch", "icon": "bi-house-add-fill", "endpoint": "admin.view_branch"},
            ]
        },
        {
            "label": "Role Manuals",
            "icon": "bi-book-half",
            "endpoint": "admin.view_role_manuals",
            "css_class": "nav-group-dashboard"
        },
    ],
    
    "staff": [
        {
            "label": "Dashboard",
            "icon": "bi-house-door-fill",
            "endpoint": "admin.view_staff_dashboard",
            "css_class": "nav-group-dashboard"
        },
        {
            "label": "Booking", 
            "icon": "bi-calendar2-check", 
            "endpoint": None, 
            "css_class": "nav-group-booking",
            "children": [
                {"label": "Test Booking", "icon": "bi-clipboard-plus", "endpoint": "booking.view_test_booking"},
                {"label": "View Booking", "icon": "bi-list-check", "endpoint": "booking.view_view_booking"},
                {"label": "Appointments & Transfers", "icon": "bi-calendar2-range", "endpoint": "booking.view_appointments_transfers"},
                {"label": "Book Results", "icon": "bi-file-earmark-medical", "endpoint": "booking.view_booking_result"},
                {"label": "View Dues", "icon": "bi-cash-stack", "endpoint": "booking.view_dues"},
                {"label": "Technician Drive", "icon": "bi bi-folder2-open", "endpoint": "booking.view_technician_drive"}
            ]
        },
        {
            "label": "Films", 
            "icon": "bi bi-file-medical", 
            "endpoint": None, 
            "css_class": "nav-group-films",
            "children": [
                {"label": "Inventory Audit", "icon": "bi-file-earmark-post", "endpoint": "booking.view_films_inventory_audit"},
                {"label": "Films Usage", "icon": "bi-file-earmark-text", "endpoint": "booking.view_films_usage"}
            ]
        },
        {
            "label": "Transactions", 
            "icon": "bi-currency-exchange", 
            "endpoint": None, 
            "css_class": "nav-group-transactions",
            "children": [
                {"label": "Expense", "icon": "bi-wallet2", "endpoint": "transactions.view_expenses"},
                {"label": "Referral Share", "icon": "bi-cash-stack", "endpoint": "transactions.view_referral_share"}
            ]
        },
        {
            "label": "Reports", 
            "icon": "bi-graph-up-arrow", 
            "endpoint": None, 
            "css_class": "nav-group-reports",
            "children": [
                {"label": "Daily Report", "icon": "bi-journal-text", "endpoint": "reports.view_daily_reports"},
                {"label": "Radiologist Logs", "icon": "bi-file-earmark-bar-graph", "endpoint": "reports.view_radiologist_logs"},
                {"label": "Internal Reporting Logs", "icon": "bi-file-earmark-bar-graph", "endpoint": "reports.view_doctor_reporting_logs"},
                {"label":"Commision Report", "icon":"bi-file-earmark-bar-graph", "endpoint":"reports.view_monthly_commission_sheet"},
                {"label": "Monthly Case Logs", "icon": "bi-file-earmark-bar-graph", "endpoint": "reports.view_monthly_case_logs"},
                {"label": "Film Usage Log", "icon": "bi-file-earmark-text", "endpoint": "booking.view_film_usage_log"},
                {"label": "Monthly Expense Log", "icon": "bi-journal-text", "endpoint": "transactions.view_monthly_expense_log"}
            ]
        },
    ],
    
    "doctor": [
        {
            "label": "Doctor Portal", 
            "icon": "bi-columns-gap", 
            "endpoint": "reports.view_doctor_portal",
            "css_class": "nav-group-booking" 
        },
    ],
    "techician": [
        {
            "label": "Technician Workspace", 
            "icon": "bi-folder2-open", 
            "endpoint": "booking.view_technician_drive",
            "css_class": "nav-group-booking" 
        },
    ],
    
    "default": [
        {"label": "Dashboard", "icon": "bi-house-door", "endpoint": "main.home", "css_class": ""},
    ]
}