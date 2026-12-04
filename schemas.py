from typing import Literal

from pydantic import BaseModel, Field, field_validator


class RegisterIn(BaseModel):
    email: str
    password: str = Field(min_length=8)
    full_name: str = Field(min_length=1, max_length=100)

    @field_validator("password")
    @classmethod
    def password_max_72_bytes(cls, v):
        if len(v.encode("utf-8")) > 72:
            raise ValueError("password must be at most 72 bytes")
        return v


class LoginIn(BaseModel):
    email: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    id: int
    email: str
    full_name: str
    role: str

    model_config = {"from_attributes": True}


class TripOut(BaseModel):
    id: int
    origin: str
    destination: str
    operator: str
    departure_at: str
    bus_type: str
    fare_inr: int
    seats_left: int


class TripPage(BaseModel):
    items: list[TripOut]
    total: int
    page: int
    limit: int



class BookingIn(BaseModel):
    trip_id: int
    seats: int = Field(ge=1, le=6)


class BookingOut(BaseModel):
    id: int
    trip_id: int
    passenger_id: int
    seats: int
    amount_inr: int
    status: str
    created_at: str

    model_config = {"from_attributes": True}


class BookingPage(BaseModel):
    items: list[BookingOut]
    total: int
    page: int
    limit: int


class StatusIn(BaseModel):
    status: Literal["boarded", "completed"]  # anything else gives 422


class CancelOut(BaseModel):
    id: int
    status: str
    refund_inr: int


class ReleaseOut(BaseModel):
    released: int
    booking_ids: list[int]