import bcrypt
from db import engine, SessionLocal, Base
import models
from models import User, Route, Trip, Booking, LedgerEntry
import seed_data


def load():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    data = seed_data.build()

    # hash the demo password once (bcrypt is slow on purpose); never store the plain text
    pw_hash = bcrypt.hashpw(data["demo_password"].encode(), bcrypt.gensalt()).decode()

    with SessionLocal() as db:
        # parents first, then children
        db.add_all([User(password_hash=pw_hash, **u) for u in data["users"]])
        db.add_all([Route(**r) for r in data["routes"]])
        db.add_all([Trip(**t) for t in data["trips"]])
        db.commit()
        db.add_all([Booking(**b) for b in data["bookings"]])
        db.commit()
        db.add_all([LedgerEntry(**e) for e in data["ledger"]])
        db.commit()

    return {k: len(data[k]) for k in ("users", "routes", "trips", "bookings", "ledger")}


if __name__ == "__main__":
    c = load()
    print(f"loaded: users={c['users']} routes={c['routes']} trips={c['trips']} "
          f"bookings={c['bookings']} ledger={c['ledger']}")