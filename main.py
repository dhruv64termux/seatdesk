import logging
import time
from datetime import datetime, timedelta

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db import get_db
from models import Booking, LedgerEntry, Route, Trip, User
from schemas import (BookingIn, BookingOut, BookingPage, CancelOut, LoginIn,
                     RegisterIn, ReleaseOut, StatusIn, TokenOut, TripOut,
                     TripPage, UserOut)
from security import (create_token, get_current_user, hash_password,
                      require_roles, verify_password)
from seed_data import DESK_NOW, FMT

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


# ---------- booking helpers ----------
ALLOWED_MOVES = {"confirmed": "boarded", "boarded": "completed"}


def hours_until(departure_at, now):
    return (datetime.strptime(departure_at, FMT) - datetime.strptime(now, FMT)).total_seconds() / 3600


def get_booking_or_404(db: Session, booking_id: int) -> Booking:
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    return booking


def own_booking_or_error(db: Session, booking_id: int, user: User) -> Booking:
    booking = get_booking_or_404(db, booking_id)
    if booking.passenger_id != user.id:
        raise HTTPException(status_code=403, detail="This is not your booking")
    return booking


def write_notification(booking_id: int, trip_id: int, seats: int):
    # runs AFTER the response has been sent
    with open("notifications.log", "a", encoding="utf-8") as f:
        f.write(f"booking {booking_id}: {seats} seat(s) held on trip {trip_id}\n")


# ---------- bookings ----------
@app.post("/bookings", response_model=BookingOut, status_code=201)
def create_booking(
    body: BookingIn,
    background_tasks: BackgroundTasks,
    user: User = Depends(require_roles("passenger")),
    db: Session = Depends(get_db),
):
    row = db.execute(trip_query().where(Trip.id == body.trip_id)).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Trip not found")
    if row.departure_at < DESK_NOW:
        raise HTTPException(status_code=400, detail="This trip has already departed")
    if body.seats > row.seats_left:
        raise HTTPException(status_code=400, detail=f"Only {row.seats_left} seats left on this trip")

    booking = Booking(
        trip_id=body.trip_id,
        passenger_id=user.id,
        seats=body.seats,
        amount_inr=body.seats * row.fare_inr,   # the server decides the price
        status="held",
        created_at=DESK_NOW,
    )
    db.add(booking)
    db.commit()
    db.refresh(booking)
    background_tasks.add_task(write_notification, booking.id, booking.trip_id, booking.seats)
    return booking


@app.get("/bookings", response_model=BookingPage)
def list_bookings(
    status: str | None = None,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=50),
    user: User = Depends(require_roles("passenger", "operator")),
    db: Session = Depends(get_db),
):
    conds = []
    if user.role == "passenger":
        conds.append(Booking.passenger_id == user.id)
    if status:
        conds.append(Booking.status == status)
    total = db.scalar(select(func.count(Booking.id)).where(*conds))
    items = db.scalars(
        select(Booking).where(*conds).order_by(Booking.id)
        .offset((page - 1) * limit).limit(limit)
    ).all()
    return {"items": items, "total": total, "page": page, "limit": limit}


@app.post("/bookings/{booking_id}/pay", response_model=BookingOut)
def pay_booking(
    booking_id: int,
    user: User = Depends(require_roles("passenger")),
    db: Session = Depends(get_db),
):
    booking = own_booking_or_error(db, booking_id, user)
    if booking.status != "held":
        raise HTTPException(status_code=400, detail="Only a held booking can be paid")
    booking.status = "confirmed"
    db.add(LedgerEntry(booking_id=booking.id, entry_type="charge", amount_inr=booking.amount_inr))
    db.commit()
    db.refresh(booking)
    return booking


@app.patch("/bookings/{booking_id}/status", response_model=BookingOut)
def change_status(
    booking_id: int,
    body: StatusIn,
    user: User = Depends(require_roles("operator", "conductor")),
    db: Session = Depends(get_db),
):
    booking = get_booking_or_404(db, booking_id)
    if ALLOWED_MOVES.get(booking.status) != body.status:
        raise HTTPException(status_code=400,
                            detail=f"Cannot move a {booking.status} booking to {body.status}")
    booking.status = body.status
    db.commit()
    db.refresh(booking)
    return booking


@app.post("/bookings/{booking_id}/cancel", response_model=CancelOut)
def cancel_booking(
    booking_id: int,
    user: User = Depends(require_roles("passenger")),
    db: Session = Depends(get_db),
):
    booking = own_booking_or_error(db, booking_id, user)
    if booking.status not in ("held", "confirmed"):
        raise HTTPException(status_code=400, detail="This booking cannot be cancelled")

    refund = 0
    if booking.status == "confirmed":
        h = hours_until(booking.trip.departure_at, DESK_NOW)
        pct = 90 if h >= 24 else (50 if h >= 12 else 0)
        refund = booking.amount_inr * pct // 100
        if refund > 0:
            db.add(LedgerEntry(booking_id=booking.id, entry_type="refund", amount_inr=refund))
    # a held booking was never charged: refund 0, no ledger row

    booking.status = "cancelled"
    db.commit()
    return {"id": booking.id, "status": "cancelled", "refund_inr": refund}


# ---------- operator ----------
@app.post("/operator/release-stale-holds", response_model=ReleaseOut)
def release_stale_holds(
    user: User = Depends(require_roles("operator")),
    db: Session = Depends(get_db),
):
    cutoff = (datetime.strptime(DESK_NOW, FMT) - timedelta(minutes=15)).strftime(FMT)
    stale = db.scalars(
        select(Booking)
        .where(Booking.status == "held", Booking.created_at < cutoff)
        .order_by(Booking.id)
    ).all()
    for b in stale:
        b.status = "cancelled"
    db.commit()
    return {"released": len(stale), "booking_ids": [b.id for b in stale]}