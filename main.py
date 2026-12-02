import logging
import time

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db import get_db
from models import Booking, Route, Trip, User
from schemas import LoginIn, RegisterIn, TokenOut, TripOut, TripPage, UserOut
from security import (create_token, get_current_user, hash_password,
                      require_roles, verify_password)
from seed_data import DESK_NOW

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("seatdesk")

app = FastAPI(title="SeatDesk API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5500"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def timing_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - start
    response.headers["X-Process-Time"] = f"{elapsed:.4f}"
    logger.info("%s %s -> %s (%.4fs)", request.method, request.url.path,
                response.status_code, elapsed)
    return response


# ---------- helpers ----------
ACTIVE_STATUSES = ("held", "confirmed", "boarded", "completed")

# seats already taken per trip (cancelled bookings free their seats)
taken_sq = (
    select(Booking.trip_id, func.sum(Booking.seats).label("taken"))
    .where(Booking.status.in_(ACTIVE_STATUSES))
    .group_by(Booking.trip_id)
    .subquery()
)


def trip_query():
    return (
        select(
            Trip.id, Route.origin, Route.destination, Trip.operator,
            Trip.departure_at, Trip.bus_type, Trip.fare_inr,
            (Trip.total_seats - func.coalesce(taken_sq.c.taken, 0)).label("seats_left"),
        )
        .join(Route, Trip.route_id == Route.id)
        .outerjoin(taken_sq, taken_sq.c.trip_id == Trip.id)
    )


# ---------- health ----------
@app.get("/health")
def health():
    return {"status": "ok"}


# ---------- auth ----------
@app.post("/auth/register", response_model=TokenOut, status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=400, detail="Email already registered")
    user = User(email=email, password_hash=hash_password(body.password),
                full_name=body.full_name, role="passenger")
    db.add(user)
    db.commit()
    db.refresh(user)
    return TokenOut(access_token=create_token(user))


@app.post("/auth/login", response_model=TokenOut)
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Wrong email or password")
    return TokenOut(access_token=create_token(user))


@app.get("/auth/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


# ---------- trips ----------
@app.get("/trips", response_model=TripPage)
def list_trips(
    origin: str | None = None,
    destination: str | None = None,
    bus_type: str | None = None,
    max_fare: int | None = Query(None, gt=0),
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    conds = [Trip.departure_at >= DESK_NOW]
    if origin:
        conds.append(func.lower(Route.origin) == origin.lower())
    if destination:
        conds.append(func.lower(Route.destination) == destination.lower())
    if bus_type:
        conds.append(func.lower(Trip.bus_type) == bus_type.lower())
    if max_fare is not None:
        conds.append(Trip.fare_inr <= max_fare)

    total = db.scalar(
        select(func.count(Trip.id)).join(Route, Trip.route_id == Route.id).where(*conds)
    )
    rows = db.execute(
        trip_query().where(*conds).order_by(Trip.id).offset((page - 1) * limit).limit(limit)
    ).all()
    return {"items": [dict(r._mapping) for r in rows], "total": total,
            "page": page, "limit": limit}


@app.get("/trips/{trip_id}", response_model=TripOut)
def get_trip(trip_id: int, db: Session = Depends(get_db)):
    row = db.execute(trip_query().where(Trip.id == trip_id)).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Trip not found")
    return dict(row._mapping)