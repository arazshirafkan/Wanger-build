"""Operator commands for account recovery: ``python -m wanger.admin reset-mfa person@example.com``.

They need shell access to the installation. The person's identity must be checked by other means first; no web
request can do this, so a stolen administrator session cannot remove someone's second factor.
"""

import argparse
import datetime as dt
import sys

from sqlalchemy import select, update

from .core.db import new_session, set_system
from .models import SecurityEvent, User, UserSession
from .services.messages import compose
from .services.outbound import queue_email


def run(command: str, email: str) -> str:
    with new_session() as db:
        set_system(db)
        user = db.scalar(select(User).where(User.email == email.lower()))
        if user is None:
            return "No account has that address"
        db.execute(update(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
                   .values(revoked_at=dt.datetime.now(dt.UTC)))
        if command == "reset-mfa":
            user.totp_secret, user.totp_enabled_at, user.recovery_codes = None, None, []
            queue_email(db, user.email, *compose("mfa_disabled", user.locale, name=user.name, link=""))
        elif command in ("block", "unblock"):
            user.is_active = command == "unblock"
        db.add(SecurityEvent(user_id=user.id, kind=f"operator_{command.replace('-', '_')}"))
        db.commit()
    return f"Done: {command}. All sessions of this account were ended."


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m wanger.admin", description=__doc__)
    parser.add_argument("command", choices=["reset-mfa", "end-sessions", "block", "unblock"])
    parser.add_argument("email")
    args = parser.parse_args()
    message = run(args.command, args.email)
    print(message)
    sys.exit(0 if message.startswith("Done") else 1)
