from flask import session
from app.extensions import db
from app.models import Expense_head, Branch, User ,Referred,Test_registration
from app.models.test_registration import CATEGORY_CHOICES
from werkzeug.security import generate_password_hash
from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError

# Helper: format expense head
def _format_expense_head(head, branch_name=None, created_by_name=None):
    return {
        "id": head.id,
        "name": head.name,
        "is_active": head.is_active,
        "branch_id": head.branch_id,
        "branch": branch_name,
        "created_by": created_by_name,
        "updated_by": head.updated_by,
        "created_at": head.created_at,
        "updated_at": head.updated_at
    }

# Create
def create_expense_head(data):
    try:
        if not data.get("name"):
            return {"error": "Name is required"}, 400
        if not data.get("branch_id"):
            return {"error": "Branch ID is required"}, 400
        if not data.get("created_by"):
            return {"error": "Created By (User ID) is required"}, 400

        head = Expense_head(
            name=data["name"],
            created_by=data["created_by"],
            updated_by=data["created_by"],
            branch_id=data["branch_id"]   # <-- assuming you add this field in model
        )
        db.session.add(head)
        db.session.commit()
        return {"message": "Expense Head created successfully", "id": head.id}, 201
    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": str(e.__dict__.get("orig", e))}, 500

# Read All (with joins)

def get_all_expense_heads(branch_id=None):
    try:
        query = (
            db.session.query(
                Expense_head,
                Branch.branch_name.label("branch_name"),
                User.name.label("created_by_name")
            )
            .outerjoin(Branch, Expense_head.branch_id == Branch.id)
            .outerjoin(User, Expense_head.created_by == User.id)
        )

        # Apply branch filter if provided
        if branch_id:
            query = query.filter(Expense_head.branch_id == branch_id)

        results = query.all()

        return [
            _format_expense_head(h, branch_name, created_by_name)
            for h, branch_name, created_by_name in results
        ], 200

    except SQLAlchemyError as e:
        db.session.rollback()  # rollback in case of exception
        return {"error": str(e.__dict__.get("orig", e))}, 500

# Read One
def get_expense_head_by_id(head_id):
    try:
        result = (
            db.session.query(
                Expense_head,
                Branch.branch_name.label("branch_name"),
                User.name.label("created_by_name")
            )
            .outerjoin(Branch, Expense_head.branch_id == Branch.id)
            .outerjoin(User, Expense_head.created_by == User.id)
            .filter(Expense_head.id == head_id)
            .first()
        )
        if not result:
            return {"error": "Expense Head not found"}, 404

        h, branch_name, created_by_name = result
        return _format_expense_head(h, branch_name, created_by_name), 200
    except SQLAlchemyError as e:
        return {"error": str(e.__dict__.get("orig", e))}, 500

# Update
def update_expense_head(head_id, data):
    try:
        head = Expense_head.query.get(head_id)
        if not head:
            return {"error": "Expense Head not found"}, 404

        if data.get("name"):
            head.name = data["name"]
        if data.get("branch_id"):
            head.branch_id = data["branch_id"]
        if "updated_by" in data:
            head.updated_by = data["updated_by"]

        db.session.commit()
        return {"message": "Expense Head updated successfully"}, 200
    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": str(e.__dict__.get("orig", e))}, 500

# Activate / Deactivate
def toggle_expense_head_status(head_id, is_active):
    try:
        head = Expense_head.query.get(head_id)
        if not head:
            return {"error": "Expense Head not found"}, 404

        head.is_active = bool(is_active)
        db.session.commit()
        return {"message": f"Expense Head {'activated' if head.is_active else 'deactivated'} successfully"}, 200
    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": str(e.__dict__.get("orig", e))}, 500

def _format_referred(r, branch_name=None, created_by_name=None):
    return {
        "id": r.id,
        "name": r.name,
        "contact_no": r.contact_no,
        "is_doctor": r.is_doctor,
        "location": r.location,
        "specialization": r.specialization,
        "branch": branch_name,
        "discount_to_patient": r.discount_to_patient,
        "is_active": r.is_active,
        "created_by": created_by_name,
        "updated_by": r.updated_by,
        "created_at": r.created_at,
        "updated_at": r.updated_at
    }

def get_all_expense_head_list(branch_id):
    try:
        heads = Expense_head.query.filter(Expense_head.is_active == True, Expense_head.branch_id == branch_id).all()
        return [
            {
                "id": heads.id,
                "name": heads.name
            }
            for heads in heads
        ]
    except SQLAlchemyError as e:
        print(f"Database error while fetching expense heads: {str(e)}")
        raise
    except Exception as e:
        print(f"Unexpected error in get_all_expense_head_list: {str(e)}")
        raise

# 🔹 Create
def create_referred(data):
    try:
        required = ["name", "created_by"]
        for field in required:
            if not data.get(field):
                return {"error": f"{field} is required"}, 400

        referred = Referred(
            name=data["name"],
            contact_no=data.get("contact_no"),
            is_doctor=data.get("is_doctor", False),
            location=data["location"],
            specialization=data["specialization"],
            branch_id=data.get("branch_id"),
            discount_to_patient=data.get("discount_to_patient", {"give_discount": False, "value": 0}),
            created_by=data["created_by"],
            updated_by=data["created_by"]
        )
        db.session.add(referred)
        db.session.commit()
        return {"message": "Referred created successfully", "id": referred.id}, 201

    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": str(e.__dict__.get("orig", e))}, 500

# 🔹 Read All (joins branch + user)
def get_all_referred(branch_id=None):
    try:
        query = (
            db.session.query(
                Referred,
                Branch.branch_name.label("branch_name"),
                User.name.label("created_by_name")
            )
            .outerjoin(Branch, Referred.branch_id == Branch.id)
            .outerjoin(User, Referred.created_by == User.id)
        )
        if branch_id:
            query = query.filter(Referred.branch_id == branch_id)

        results = query.order_by(Referred.name.asc()).all()
        return [_format_referred(r, branch_name, created_by_name) for r, branch_name, created_by_name in results], 200

    except SQLAlchemyError as e:
        return {"error": str(e.__dict__.get("orig", e))}, 500

# 🔹 Read One
def get_referred_by_id(referred_id):
    try:
        result = (
            db.session.query(
                Referred,
                Branch.branch_name.label("branch_name"),
                User.name.label("created_by_name")
            )
            .outerjoin(Branch, Referred.branch_id == Branch.id)
            .outerjoin(User, Referred.created_by == User.id)
            .filter(Referred.id == referred_id)
            .first()
        )
        if not result:
            return {"error": "Referred not found"}, 404

        r, branch_name, created_by_name = result
        return _format_referred(r, branch_name, created_by_name), 200

    except SQLAlchemyError as e:
        return {"error": str(e.__dict__.get("orig", e))}, 500

# 🔹 Update
def update_referred(referred_id, data):
    try:
        r = Referred.query.get(referred_id)
        if not r:
            return {"error": "Referred not found"}, 404

        if data.get("name"):
            r.name = data["name"]
        if data.get("contact_no"):
            r.contact_no = data["contact_no"]
        if "is_doctor" in data:
            r.is_doctor = data["is_doctor"]
        if data.get("location"):
            r.location = data["location"]
        if data.get("specialization"):
            r.specialization = data["specialization"]
        if data.get("branch_id"):
            r.branch_id = data["branch_id"]
        if data.get("discount_to_patient"):
            r.discount_to_patient = data["discount_to_patient"]
        if "updated_by" in data:
            r.updated_by = data["updated_by"]

        db.session.commit()
        return {"message": "Referred updated successfully"}, 200

    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": str(e.__dict__.get("orig", e))}, 500

# 🔹 Toggle Status
def toggle_referred_status(referred_id, is_active):
    try:
        r = Referred.query.get(referred_id)
        if not r:
            return {"error": "Referred not found"}, 404

        r.is_active = bool(is_active)
        db.session.commit()
        return {"message": f"Referred {'activated' if r.is_active else 'deactivated'} successfully"}, 200

    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": str(e.__dict__.get("orig", e))}, 500


# 🔹 Delete Referred (Admin only — enforced at route level)
def delete_referred(referred_id):
    try:
        r = Referred.query.get(referred_id)
        if not r:
            return {"error": "Referred person not found"}, 404

        name = r.name
        db.session.delete(r)
        db.session.commit()
        return {"message": f"Referred person '{name}' deleted successfully"}, 200

    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": str(e.__dict__.get("orig", e))}, 500
def get_all_referred_service(branch_id):
    try:
        referreds = Referred.query.filter(Referred.is_active == True, Referred.branch_id == branch_id).all()
        return [
            {
                "id": referreds.id,
                "name": referreds.name,
                "type": referreds.is_doctor
            }
            for referreds in referreds
        ]
    except SQLAlchemyError as e:
        print(f"Database error while fetching referreds: {str(e)}")
        raise
    except Exception as e:
        print(f"Unexpected error in get_all_referred_service: {str(e)}")
        raise

# 🔹 Helper
def _parse_max_discounted_price(raw_val, charges_val):
    """Validates optional max_discounted_price (minimum floor price after discount)."""
    if raw_val is None or str(raw_val).strip() == "":
        return None, None
    try:
        val = float(raw_val)
    except (TypeError, ValueError):
        return None, "Maximum discounted price must be a valid number."
    if val < 0:
        return None, "Maximum discounted price cannot be negative."
    try:
        chg = float(charges_val)
        if val > chg:
            return None, f"Maximum discounted price (Rs. {val:g}) cannot exceed the test charges (Rs. {chg:g})."
    except (TypeError, ValueError):
        pass
    return val, None


def _format_test_registration(t, branch_name=None, created_by_name=None):
    return {
        "id": t.id,
        "test_name": t.test_name,
        "sample_collection": t.sample_collection,
        "department_id": t.department_id,
        "category": t.category,
        "charges": t.charges,
        "max_discounted_price": t.max_discounted_price,
        "required_days": t.required_days,
        "sequence_no": t.sequence_no,
        "no_of_films": t.no_of_films,
        "description": t.description,
        "branch": branch_name,
        "is_active": t.is_active,
        "created_by": created_by_name,
        "updated_by": t.updated_by,
        "created_at": t.created_at,
        "updated_at": t.updated_at
    }

# 🔹 Create
def create_test_registration(data):
    try:
        # Note: branch_id is legacy; ensure a default integer exists so DB non-null column is satisfied
        if not data.get("branch_id"):
            data["branch_id"] = 1

        required = ["test_name", "charges", "required_days", "branch_id", "created_by"]
        for field in required:
            if not data.get(field):
                return {"error": f"{field} is required"}, 400

        test_name = str(data.get("test_name", "")).strip()
        if not test_name:
            return {"error": "test_name is required"}, 400

        max_disc_price, disc_err = _parse_max_discounted_price(data.get("max_discounted_price"), data.get("charges"))
        if disc_err:
            return {"error": disc_err}, 400

        # Step 5: Global case-insensitive uniqueness check across ALL branches
        existing = Test_registration.query.filter(
            func.lower(Test_registration.test_name) == func.lower(test_name)
        ).first()
        if existing:
            return {"error": f"A test with the name '{test_name}' already exists."}, 400

        test = Test_registration(
            test_name=test_name,
            sample_collection=data.get("sample_collection"),
            department_id=data.get("department_id"),
            category=data.get("category") if data.get("category") in CATEGORY_CHOICES else "Other",
            charges=data["charges"],
            max_discounted_price=max_disc_price,
            required_days=data["required_days"],
            sequence_no=data["sequence_no"],
            no_of_films=data.get("no_of_films"),
            description=data.get("description"),
            branch_id=data["branch_id"],  # Preserved as harmless legacy column
            created_by=data["created_by"],
            updated_by=data["created_by"]
        )
        db.session.add(test)
        db.session.commit()
        return {"message": "Test Registration created successfully", "id": test.id}, 201

    except SQLAlchemyError as e:
        db.session.rollback()
        print(f"Error creating test registration: {str(e)}")
        return {"error": str(e.__dict__.get("orig", e))}, 500
    
# 🔹 Get All
def get_all_test_registrations(branch_id=None):
    """
    Returns all registered tests across all branches (unified catalog).
    branch_id is accepted for backward-compatibility with existing callers,
    but filtering by branch_id is bypassed so all branches share one catalog.
    """
    try:
        query = (
            db.session.query(
                Test_registration,
                Branch.branch_name.label("branch_name"),
                User.name.label("created_by_name")   
            )
            .outerjoin(Branch, Test_registration.branch_id == Branch.id)
            .outerjoin(User, Test_registration.created_by == User.id)
            .order_by(Test_registration.test_name.asc())
        )
        # Bypassed: branch_id filter removed so all branches share one unified catalog

        results = query.all()
        return [_format_test_registration(t, branch_name, created_by_name) for t, branch_name, created_by_name in results], 200

    except SQLAlchemyError as e:
        print(f"Error fetching test registrations: {str(e)}")
        return {"error": str(e.__dict__.get("orig", e))}, 500

# 🔹 Get 
def get_test_registration_by_id(test_id):
    try:
        result = (
            db.session.query(
                Test_registration,
                Branch.branch_name.label("branch_name"),
                User.name.label("created_by_name")
            )
            .outerjoin(Branch, Test_registration.branch_id == Branch.id)
            .outerjoin(User, Test_registration.created_by == User.id)
            .filter(Test_registration.id == test_id)
            .first()
        )
        if not result:
            return {"error": "Test Registration not found"}, 404

        t, branch_name, created_by_name = result
        return _format_test_registration(t, branch_name, created_by_name), 200

    except SQLAlchemyError as e:
        return {"error": str(e.__dict__.get("orig", e))}, 500

def get_all_test_list(branch_id=None):
    """
    Returns active tests for dropdown population.
    branch_id is accepted for backward-compatibility, but filtering by branch_id
    is removed so all active tests are available across all branches.
    Note: 'Import Tests from Another Branch' is now redundant as all branches
    share one unified catalog.
    """
    try:
        tests = Test_registration.query.filter(
            Test_registration.is_active == True
        ).order_by(Test_registration.test_name.asc()).all()
        
        return [
            {
                "id": t.id,
                "test_name": t.test_name,
                "price": float(t.charges) if t.charges else 0.0,
                "max_discounted_price": float(t.max_discounted_price) if t.max_discounted_price is not None else None,
                "no_of_films": t.no_of_films if t.no_of_films else 0
            }
            for t in tests
        ]
    except SQLAlchemyError as e:
        print(f"Database error while fetching test registrations: {str(e)}")
        raise
    except Exception as e:
        print(f"Unexpected error in get_all_test_list: {str(e)}")
        raise

# 🔹 Update
def update_test_registration(test_id, data):
    try:
        t = Test_registration.query.get(test_id)
        if not t:
            return {"error": "Test Registration not found"}, 404
        print(f"Updating Test Registration ID {test_id} with data: {data}")
        if data.get("test_name"):
            new_name = str(data["test_name"]).strip()
            if not new_name:
                return {"error": "test_name cannot be empty"}, 400
            # Global uniqueness check across ALL branches (case-insensitive)
            existing = Test_registration.query.filter(
                func.lower(Test_registration.test_name) == func.lower(new_name),
                Test_registration.id != test_id
            ).first()
            if existing:
                return {"error": f"A test with the name '{new_name}' already exists."}, 400
            t.test_name = new_name
        if "sample_collection" in data:
            t.sample_collection = data["sample_collection"]
        if "department_id" in data:
            dept_val = data["department_id"]
            # Check if it has a real value (not empty string, not None)
            if dept_val and str(dept_val).strip():
                t.department_id = int(dept_val)
            else:
                # If empty string "", set to None (NULL in database)
                t.department_id = None
        if "category" in data:
            t.category = data["category"] if data["category"] in CATEGORY_CHOICES else "Other"
        if "charges" in data:
            t.charges = data["charges"]
        if "max_discounted_price" in data:
            effective_charges = data.get("charges") if "charges" in data and data.get("charges") not in (None, "") else t.charges
            max_disc_price, disc_err = _parse_max_discounted_price(data.get("max_discounted_price"), effective_charges)
            if disc_err:
                return {"error": disc_err}, 400
            t.max_discounted_price = max_disc_price
        if "required_days" in data:
            t.required_days = data["required_days"]
        if "sequence_no" in data:
            t.sequence_no = data["sequence_no"]
        if "no_of_films" in data:
            t.no_of_films = data["no_of_films"]
        if "description" in data:
            t.description = data["description"]
        if "branch_id" in data and data["branch_id"]:
            t.branch_id = data["branch_id"]
        if "updated_by" in data:
            t.updated_by = data["updated_by"]

        db.session.commit()
        return {"message": "Test Registration updated successfully"}, 200

    except SQLAlchemyError as e:
        print(f"Error updating test registration: {str(e)}")
        db.session.rollback()
        return {"error": str(e.__dict__.get("orig", e))}, 500
# 🔹 Toggle Status
def toggle_test_registration_status(test_id, is_active):
    try:
        t = Test_registration.query.get(test_id)
        if not t:
            return {"error": "Test Registration not found"}, 404

        t.is_active = bool(is_active)
        db.session.commit()
        return {"message": f"Test Registration {'activated' if t.is_active else 'deactivated'} successfully"}, 200

    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": str(e.__dict__.get("orig", e))}, 500


