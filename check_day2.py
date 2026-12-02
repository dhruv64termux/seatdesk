import logging
logging.disable(logging.INFO)

from fastapi.testclient import TestClient

from load_seed import load
from main import app

load()
c = TestClient(app)
PW = "SeatDesk@2026"


def login(email, password=PW):
    return c.post("/auth/login", json={"email": email, "password": password})


def auth(email):
    return {"Authorization": "Bearer " + login(email).json()["access_token"]}


def show(step, r, note=""):
    print(f"{step}: {r.status_code} {note}")


r = c.get("/health"); assert r.status_code == 200 and r.json() == {"status": "ok"}; show("W01", r, r.json())
r = login("aarav@mail.test", "wrong"); assert r.status_code == 401; show("W02", r, r.json())
r = c.get("/auth/me", headers=auth("aarav@mail.test"))
assert r.status_code == 200 and r.json() == {"id": 5, "email": "aarav@mail.test", "full_name": "Aarav Rao", "role": "passenger"}
show("W03", r, r.json())
r = c.get("/auth/me"); assert r.status_code == 401; show("W04", r)
reg = {"email": "new.user@mail.test", "password": "Passw0rd!", "full_name": "New User"}
r = c.post("/auth/register", json=reg); assert r.status_code == 201 and "access_token" in r.json(); show("W05", r, list(r.json()))
r = c.post("/auth/register", json=reg); assert r.status_code == 400; show("W06", r)
r = c.post("/auth/register", json={**reg, "email": "x@mail.test", "password": "short"}); assert r.status_code == 422; show("W07", r)

r = c.get("/trips"); j = r.json()
assert j["total"] == 40 and j["page"] == 1 and j["limit"] == 10
assert [t["id"] for t in j["items"]] == [2, 3, 4, 5, 7, 8, 9, 10, 12, 13]
assert j["items"][0] == {"id": 2, "origin": "Bengaluru", "destination": "Chennai", "operator": "Highway Kings",
                         "departure_at": "2026-12-01 18:00:00", "bus_type": "AC Sleeper", "fare_inr": 920, "seats_left": 26}
assert "x-process-time" in r.headers
show("W08", r, f"total={j['total']} ids={[t['id'] for t in j['items']]} X-Process-Time={r.headers['x-process-time']}")

r = c.get("/trips?origin=Pune&destination=Goa"); j = r.json()
assert j["total"] == 4 and [t["id"] for t in j["items"]] == [42, 43, 44, 45]; show("W09", r, f"total={j['total']}")
r = c.get("/trips?max_fare=600"); j = r.json()
assert j["total"] == 12 and [t["id"] for t in j["items"]] == [5, 8, 9, 10, 22, 23, 24, 25, 27, 28]; show("W10", r, f"total={j['total']}")
r = c.get("/trips?origin=pune&destination=goa&max_fare=800"); j = r.json()
assert j["total"] == 2 and [t["id"] for t in j["items"]] == [42, 43]; show("W11", r, f"total={j['total']}")
r = c.get("/trips?page=2&limit=15"); j = r.json()
assert j["total"] == 40 and j["page"] == 2 and j["limit"] == 15
assert [t["id"] for t in j["items"]] == [20, 22, 23, 24, 25, 27, 28, 29, 30, 32, 33, 34, 35, 37, 38]
show("W12", r, f"total={j['total']} page=2 limit=15")
r1 = c.get("/trips?max_fare=0"); r2 = c.get("/trips?limit=51")
assert r1.status_code == 422 and r2.status_code == 422; print("W13:", r1.status_code, r2.status_code)
r = c.get("/trips/22"); j = r.json()
assert (j["origin"], j["destination"], j["departure_at"], j["bus_type"], j["fare_inr"], j["seats_left"]) == \
       ("Pune", "Mumbai", "2026-12-01 18:00:00", "AC Seater", 280, 35)
r2 = c.get("/trips/999"); assert r2.status_code == 404; print("W14:", r.status_code, j, r2.status_code)

# tampered token must be rejected (needed for the README)
tok = login("aarav@mail.test").json()["access_token"]
h, p, s = tok.split(".")
p = p[:5] + ("A" if p[5] != "A" else "B") + p[6:]
r = c.get("/auth/me", headers={"Authorization": f"Bearer {h}.{p}.{s}"})
assert r.status_code == 401; print("Tampered token:", r.status_code)
print("\nALL W01-W14 CHECKS PASSED")