"""Administrator password reset: python -m app.reset <username>"""
import getpass, sys
from sqlalchemy import delete, select
from .auth import ph
from .db import Session, User, UserSession

with Session.begin() as db:
    user = db.scalar(select(User).where(User.username == sys.argv[1].lower()))
    if not user:
        sys.exit("No such user")
    password = getpass.getpass("New password (10+ characters): ")
    if len(password) < 10:
        sys.exit("Too short")
    user.password_hash = ph.hash(password)
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
