from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

Name = Annotated[str, Field(min_length=1, max_length=100)]
Money = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]
Stock = Annotated[int, Field(ge=0, le=1_000_000_000)]
Quantity = Annotated[int, Field(gt=0, le=10_000)]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ReadModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CustomerCreate(InputModel):
    name: Name
    email: EmailStr

    @field_validator("email")
    @classmethod
    def normalize_email(cls, email):
        return email.lower()


class CustomerPatch(InputModel):
    name: Name | None = None
    active: bool | None = None

    @model_validator(mode="after")
    def nonempty(self):
        if not self.model_fields_set or any(getattr(self, f) is None for f in self.model_fields_set):
            raise ValueError("Provide at least one non-null field")
        return self


class CustomerRead(ReadModel):
    id: int
    name: str
    email: str
    active: bool
    created_at: datetime


class ProductCreate(InputModel):
    sku: Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")]
    name: Annotated[str, Field(min_length=1, max_length=120)]
    price: Money
    stock: Stock = 0

    @field_validator("sku")
    @classmethod
    def normalize_sku(cls, sku: str):
        return sku.upper()


class ProductPatch(InputModel):
    name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    price: Money | None = None
    active: bool | None = None

    @model_validator(mode="after")
    def nonempty(self):
        if not self.model_fields_set or any(getattr(self, f) is None for f in self.model_fields_set):
            raise ValueError("Provide at least one non-null field")
        return self


class StockAdjustment(InputModel):
    delta: Annotated[int, Field(ge=-1_000_000_000, le=1_000_000_000)]

    @field_validator("delta")
    @classmethod
    def nonzero(cls, value):
        if value == 0:
            raise ValueError("delta must be non-zero")
        return value


class ProductRead(ReadModel):
    id: int
    sku: str
    name: str
    price: Decimal
    stock: int
    active: bool
    created_at: datetime


class OrderLineCreate(InputModel):
    product_id: Annotated[int, Field(gt=0)]
    quantity: Quantity


class OrderCreate(InputModel):
    customer_id: Annotated[int, Field(gt=0)]
    postal_code: Annotated[str, Field(pattern=r"^[1-9][0-9]{5}$")]
    items: Annotated[list[OrderLineCreate], Field(min_length=1, max_length=50)]

    @model_validator(mode="after")
    def unique_products(self):
        ids = [line.product_id for line in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Each product_id must appear only once")
        return self


class OrderLineRead(ReadModel):
    id: int
    product_id: int
    quantity: int
    unit_price: Decimal


class OrderRead(ReadModel):
    id: int
    customer_id: int
    postal_code: str
    status: Literal["CONFIRMED", "CANCELLED"]
    subtotal: Decimal
    shipping_fee: Decimal
    total: Decimal
    created_at: datetime
    cancelled_at: datetime | None
    items: list[OrderLineRead]


class Quote(InputModel):
    fee: Annotated[Decimal, Field(ge=0, max_digits=8, decimal_places=2)]
    currency: Literal["INR"]
