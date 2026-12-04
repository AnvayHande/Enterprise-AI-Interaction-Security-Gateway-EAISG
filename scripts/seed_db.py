import argparse
import os
import secrets
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database.config import settings
from database.models import AIDestination, Base, Department, Policy, User
from database.session import SessionLocal, engine
from security.auth import get_password_hash, verify_password


def _ensure_department(db, name: str) -> Department:
    department = db.query(Department).filter_by(name=name).first()
    if not department:
        department = Department(name=name)
        db.add(department)
        db.commit()
        db.refresh(department)
        print(f"Created department: {name}")
    return department


def _ensure_user(db, username: str, email: str, password: str, role: str, department_id):
    user = db.query(User).filter_by(username=username).first()
    if user:
        return user, False
    user = User(
        username=username,
        email=email,
        hashed_password=get_password_hash(password),
        role=role,
        department_id=department_id,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    print(f"Created {role} user: {username}")
    return user, True


def _ensure_destination(db, name: str, provider: str, trust_level: str, base_url=None):
    destination = db.query(AIDestination).filter_by(name=name).first()
    if destination:
        return destination
    destination = AIDestination(
        name=name,
        provider=provider,
        trust_level=trust_level,
        base_url=base_url,
        is_active=True,
    )
    db.add(destination)
    db.commit()
    db.refresh(destination)
    print(f"Created destination: {name}")
    return destination


def seed(reset_admin_password: bool = False) -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()

    try:
        department = _ensure_department(db, "IT")

        admin_password = settings.seed_admin_password or secrets.token_urlsafe(18)
        admin, created = _ensure_user(
            db,
            settings.seed_admin_username,
            settings.seed_admin_email,
            admin_password,
            "ADMIN",
            department.id,
        )

        if created:
            print(
                "\n============================================================\n"
                f"Admin username: {admin.username}\n"
                f"Admin password: {admin_password}\n"
                "Store this password securely; it will not be shown again.\n"
                "Set SEED_ADMIN_PASSWORD to choose your own.\n"
                "============================================================\n"
            )
        elif reset_admin_password:
            new_password = settings.seed_admin_password or secrets.token_urlsafe(18)
            admin.hashed_password = get_password_hash(new_password)
            db.commit()
            print(
                f"\nAdmin password reset for '{admin.username}'.\n"
                f"New password: {new_password}\n"
            )
        elif verify_password("admin", admin.hashed_password):
            print(
                "\nWARNING: the admin account still uses the old default password.\n"
                "Run: python scripts/seed_db.py --reset-admin-password\n"
            )

        if settings.seed_employee_password:
            employee, employee_created = _ensure_user(
                db,
                settings.seed_employee_username,
                settings.seed_employee_email,
                settings.seed_employee_password,
                "EMPLOYEE",
                department.id,
            )
            if employee_created:
                print(f"Created employee user: {employee.username}")

        _ensure_destination(
            db, "Default Internal AI", "dummy", "INTERNAL", "http://dummy-internal"
        )
        platforms = [
            ("ChatGPT", "openai", "PUBLIC"),
            ("Claude", "anthropic", "PUBLIC"),
            ("Gemini", "google", "PUBLIC"),
            ("Copilot", "microsoft", "PUBLIC"),
            ("Perplexity", "perplexity", "PUBLIC"),
        ]
        for name, provider, trust_level in platforms:
            _ensure_destination(db, name, provider, trust_level)

        policy = db.query(Policy).filter_by(name="Global High Risk Block").first()
        if not policy:
            policy = Policy(
                name="Global High Risk Block",
                description=(
                    "Block any request with a detector finding at or above 0.7."
                ),
                priority=100,
                enabled=True,
                action="BLOCK",
                conditions={"min_confidence": 0.7},
            )
            db.add(policy)
            db.commit()
            print("Created default high-risk block policy.")

        print("\nDatabase seeding complete.")
        print(
            "Tip: set SEED_EMPLOYEE_PASSWORD before seeding if you want a "
            "ready-to-use employee account for the browser extension."
        )

    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed the EAISG development database")
    parser.add_argument(
        "--reset-admin-password",
        action="store_true",
        help="Generate (or apply SEED_ADMIN_PASSWORD) and print a new admin password",
    )
    args = parser.parse_args()
    seed(reset_admin_password=args.reset_admin_password)
