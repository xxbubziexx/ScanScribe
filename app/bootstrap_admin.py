"""First-run state check: no credentials are seeded, the first registration claims admin."""
import logging

from .database import SessionLocal
from .models.user import User

logger = logging.getLogger(__name__)


def ensure_default_admin() -> None:
    """Report whether the install has been claimed yet.

    Nothing is created here. A fresh database is onboarded through the registration
    endpoint, which grants administrator rights to the first account and then closes
    public registration automatically unless auth.allow_public_registration is true.
    """
    db = SessionLocal()
    try:
        user_count = db.query(User).count()
    finally:
        db.close()

    if user_count == 0:
        logger.warning(
            "No user accounts exist yet. Open the web UI and register the first account; "
            "it is granted administrator privileges automatically. Public registration closes "
            "once that account exists unless auth.allow_public_registration is enabled."
        )
    else:
        logger.debug("User accounts present (%d); first-run onboarding already completed.", user_count)
