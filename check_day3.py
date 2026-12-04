import logging
import os

logging.disable(logging.INFO)

from fastapi.testclient import TestClient

from load_seed import load
from main import app

if os.path.exists("notifications.log"):
    os.remove("notifications.log")
load()
c = TestClient(app)
PW = "SeatDesk@2026"
_cache = {}


def auth(email):
    if email not in _cache:
        r = c.post("/auth/login", json={"email": email, "password": PW})
        _cache[email] = {"Authorization": "Bearer " + r.json()["access_token"]}
    return _cache[email]


AARAV, DIYA = auth("aarav@mail.test"), auth("diya@mail.test")
OPS, COND = auth("ops.manager@seatdesk.test"), auth("conductor.one@seatdesk.test")

# W17: release stale holds (needed before W21 onward)
r = c.post("/operator/release-stale-holds", headers=AARAV); assert r.status_code == 403
r = c.post("/operator/release-stale-holds", headers=OPS)
assert r.status_code == 200 and r.json() == {"released": 12, "booking_ids": [8, 11, 14, 25, 28, 58, 63, 78, 104, 105, 106, 107]}
print("W17:", r.status_code, r.json())
r = c.post("/operator/release-stale-holds", headers=OPS)
assert r.json()["released"] == 0; print("W17 again:", r.status_code, r.json())

# W19
r = c.post("/bookings", json={"trip_id": 22, "seats": 3}, headers=AARAV)
assert r.status_code == 201 and r.json() == {"id": 111, "trip_id": 22, "passenger_id": 5, "seats": 3,
                                             "amount_inr": 840, "status": "held", "created_at": "2026-12-01 09:00:00"}
assert "booking 111:" in open("notifications.log", encoding="utf-8").read()
r2 = c.get("/trips/22"); assert r2.json()["seats_left"] == 32
print("W19:", r.status_code, r.json(), "| log line written | seats_left", r2.json()["seats_left"])

# W20
res = [
    c.post("/bookings", json={"trip_id": 22, "seats": 0}, headers=AARAV).status_code,
    c.post("/bookings", json={"trip_id": 22, "seats": 7}, headers=AARAV).status_code,
    c.post("/bookings", json={"trip_id": 999, "seats": 1}, headers=AARAV).status_code,
    c.post("/bookings", json={"trip_id": 1, "seats": 1}, headers=AARAV).status_code,
    c.post("/bookings", json={"trip_id": 22, "seats": 1}, headers=OPS).status_code,
    c.post("/bookings", json={"trip_id": 22, "seats": 1}).status_code,
]
assert res == [422, 422, 404, 400, 403, 401]; print("W20:", res)

# W21
ids = []
for _ in range(4):
    r = c.post("/bookings", json={"trip_id": 15, "seats": 6}, headers=AARAV)
    assert r.status_code == 201 and r.json()["amount_inr"] == 8940
    ids.append(r.json()["id"])
assert ids == [112, 113, 114, 115]
assert c.get("/trips/15").json()["seats_left"] == 0
r = c.post("/bookings", json={"trip_id": 15, "seats": 1}, headers=AARAV)
assert r.status_code == 400 and "0 seats" in r.json()["detail"]
print("W21: 201 x4", ids, "seats_left 0, last:", r.status_code, r.json()["detail"])

# W22
a = c.post("/bookings/111/pay", headers=DIYA).status_code
r = c.post("/bookings/111/pay", headers=AARAV)
b = r.status_code; assert r.json()["status"] == "confirmed"
cc = c.post("/bookings/111/pay", headers=AARAV).status_code
assert (a, b, cc) == (403, 200, 400); print("W22:", a, b, cc)

# W24
out = []
out.append(c.patch("/bookings/111/status", json={"status": "boarded"}, headers=AARAV).status_code)
out.append(c.patch("/bookings/111/status", json={"status": "completed"}, headers=COND).status_code)
out.append(c.patch("/bookings/111/status", json={"status": "held"}, headers=COND).status_code)
r = c.patch("/bookings/111/status", json={"status": "boarded"}, headers=COND); out.append((r.status_code, r.json()["status"]))
out.append(c.patch("/bookings/111/status", json={"status": "boarded"}, headers=COND).status_code)
r = c.patch("/bookings/111/status", json={"status": "completed"}, headers=COND); out.append((r.status_code, r.json()["status"]))
out.append(c.post("/bookings/111/cancel", headers=AARAV).status_code)
assert out == [403, 400, 422, (200, "boarded"), 400, (200, "completed"), 400]; print("W24:", out)

# W25
DEV, ISH, ROH, KAB = (auth(e + "@mail.test") for e in ("dev", "ishaan", "rohan", "kabir"))
w25 = []
for bid, who in [(3, DEV), (18, ISH), (1, ROH), (1, ROH), (6, KAB), (2, ROH)]:
    r = c.post(f"/bookings/{bid}/cancel", headers=who)
    w25.append((r.status_code, r.json().get("refund_inr")))
assert w25 == [(200, 740), (200, 2034), (200, 0), (400, None), (200, 0), (403, None)]; print("W25:", w25)

# W26
r = c.get("/bookings?status=held", headers=OPS); j = r.json()
assert j["total"] == 5 and [b["id"] for b in j["items"]] == [38, 112, 113, 114, 115]
print("W26:", r.status_code, "total", j["total"], [b["id"] for b in j["items"]])

# W27
r = c.get("/bookings", headers=AARAV); j = r.json()
assert j["total"] == 15 and [b["id"] for b in j["items"]] == [22, 27, 28, 35, 41, 62, 72, 82, 91, 106]
r2 = c.get("/bookings", headers=COND); r3 = c.get("/bookings", headers=OPS)
assert r2.status_code == 403 and r3.json()["total"] == 115
print("W27:", r.status_code, "total", j["total"], "|", r2.status_code, "|", r3.status_code, "total", r3.json()["total"])

print("\nALL DAY 3 CHECKS PASSED")