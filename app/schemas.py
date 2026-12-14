from pydantic import BaseModel, Field, ConfigDict

class ProductIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    sku: str = Field(min_length=2, max_length=50)
    category: str = "General"
    stock_quantity: int = Field(ge=0)
    minimum_stock: int = Field(default=10, ge=0)
    unit: str = "units"
    unit_cost: float = Field(default=0, ge=0)
    brand: str = ""
    model: str = ""
    processor: str = ""
    ram_gb: int = Field(default=0, ge=0)
    storage_gb: int = Field(default=0, ge=0)
    storage_type: str = ""
    warranty_months: int = Field(default=0, ge=0)

class SupplierIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    email: str = ""
    phone: str = ""
    location: str = ""
    reliability_score: float = Field(default=4.5, ge=0, le=5)
    delivery_days: int = Field(default=7, ge=0)

class OfferIn(BaseModel):
    supplier_id: int
    product_id: int
    unit_price: float = Field(gt=0)
    available_quantity: int = Field(ge=0)
    supplier_sku: str = ""
    warranty_months: int = Field(default=0, ge=0)
    quote_notes: str = ""

class OrderItemIn(BaseModel):
    product_id: int
    quantity: int = Field(gt=0)
    unit_price: float = Field(gt=0)

class OrderIn(BaseModel):
    supplier_id: int
    expected_delivery: str = ""
    notes: str = ""
    items: list[OrderItemIn] = Field(min_length=1)
