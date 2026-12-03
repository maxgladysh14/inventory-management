from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
import math
from fastapi.middleware.cors import CORSMiddleware
from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator
from datetime import date, datetime, timedelta
from mock_data import inventory_items, orders, demand_forecasts, backlog_items, spending_summary, monthly_spending, category_spending, recent_transactions, purchase_orders, tasks, restock_orders

app = FastAPI(title="Factory Inventory Management System")

# Quarter mapping for date filtering
QUARTER_MAP = {
    'Q1-2025': ['2025-01', '2025-02', '2025-03'],
    'Q2-2025': ['2025-04', '2025-05', '2025-06'],
    'Q3-2025': ['2025-07', '2025-08', '2025-09'],
    'Q4-2025': ['2025-10', '2025-11', '2025-12']
}

def filter_by_month(items: list, month: Optional[str]) -> list:
    """Filter items by month/quarter based on order_date field"""
    if not month or month == 'all':
        return items

    if month.startswith('Q'):
        # Handle quarters
        if month in QUARTER_MAP:
            months = QUARTER_MAP[month]
            return [item for item in items if any(m in item.get('order_date', '') for m in months)]
    else:
        # Direct month match
        return [item for item in items if month in item.get('order_date', '')]

    return items

def apply_filters(items: list, warehouse: Optional[str] = None, category: Optional[str] = None,
                 status: Optional[str] = None) -> list:
    """Apply common filters to a list of items"""
    filtered = items

    if warehouse and warehouse != 'all':
        filtered = [item for item in filtered if item.get('warehouse') == warehouse]

    if category and category != 'all':
        filtered = [item for item in filtered if item.get('category', '').lower() == category.lower()]

    if status and status != 'all':
        filtered = [item for item in filtered if item.get('status', '').lower() == status.lower()]

    return filtered

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def _json_safe(value):
    """Replace Infinity/NaN with strings so a validation error can be serialized."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value

@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    # FastAPI's default 422 echoes the rejected input. When that input is 1e400
    # (parsed as Infinity), JSON encoding fails and the client gets a 500 instead.
    return JSONResponse(status_code=422, content={"detail": _json_safe(jsonable_encoder(exc.errors()))})

# Data models
class InventoryItem(BaseModel):
    id: str
    sku: str
    name: str
    category: str
    warehouse: str
    quantity_on_hand: int
    reorder_point: int
    unit_cost: float
    location: str
    last_updated: str

class Order(BaseModel):
    id: str
    order_number: str
    customer: str
    items: List[dict]
    status: str
    order_date: str
    expected_delivery: str
    total_value: float
    actual_delivery: Optional[str] = None
    warehouse: Optional[str] = None
    category: Optional[str] = None

class DemandForecast(BaseModel):
    id: str
    item_sku: str
    item_name: str
    current_demand: int
    forecasted_demand: int
    trend: str
    period: str
    unit_cost: float
    quantity_on_hand: int
    category: str

class BacklogItem(BaseModel):
    id: str
    order_id: str
    item_sku: str
    item_name: str
    quantity_needed: int
    quantity_available: int
    days_delayed: int
    priority: str
    has_purchase_order: Optional[bool] = False
    purchase_order_id: Optional[str] = None

class PurchaseOrder(BaseModel):
    id: str
    backlog_item_id: str
    supplier_name: str
    quantity: int
    unit_cost: float
    expected_delivery_date: str
    status: str
    created_date: str
    notes: Optional[str] = None

class CreatePurchaseOrderRequest(BaseModel):
    backlog_item_id: str = Field(min_length=1)
    supplier_name: str = Field(min_length=1, max_length=120)
    quantity: int = Field(gt=0)
    # allow_inf_nan=False: JSON like 1e400 parses to Infinity, which would be stored
    # and later serialized as null.
    unit_cost: float = Field(gt=0, allow_inf_nan=False)
    expected_delivery_date: str
    notes: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("supplier_name")
    @classmethod
    def supplier_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("supplier_name must not be blank")
        return value

    @field_validator("expected_delivery_date")
    @classmethod
    def delivery_date_valid(cls, value: str) -> str:
        # Date-only ISO string (YYYY-MM-DD), the format <input type="date"> sends.
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            raise ValueError("expected_delivery_date must be YYYY-MM-DD")
        if parsed < date.today():
            raise ValueError("expected_delivery_date cannot be in the past")
        return parsed.isoformat()

class Task(BaseModel):
    """A user task. Field names match the client contract in client/src/api.js."""
    id: str
    title: str
    priority: Literal["high", "medium", "low"]
    dueDate: str  # ISO date, YYYY-MM-DD
    status: Literal["pending", "completed"] = "pending"

class CreateTaskRequest(BaseModel):
    title: str = Field(min_length=1)
    priority: Literal["high", "medium", "low"] = "medium"
    dueDate: str

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("title must not be blank")
        return value

    @field_validator("dueDate")
    @classmethod
    def due_date_must_be_iso(cls, value: str) -> str:
        try:
            datetime.strptime(value, "%Y-%m-%d")
        except ValueError:
            raise ValueError("dueDate must be an ISO date in YYYY-MM-DD format")
        return value

# Supplier lead time in days per category, used for restocking ETAs.
# Values sit in the 7-14 day range that orders.json shows (order_date to expected_delivery).
CATEGORY_LEAD_DAYS = {
    "Power Supplies": 7,
    "Mechanical Components": 9,
    "Sensors": 10,
    "Circuit Boards": 11,
    "Actuators": 12,
    "Controllers": 14,
}
DEFAULT_LEAD_DAYS = 10

class RestockRecommendation(BaseModel):
    sku: str
    name: str
    category: str
    trend: str
    forecasted_demand: int
    quantity_on_hand: int
    quantity_on_order: int
    shortfall: int
    unit_cost: float
    recommended_quantity: int
    line_total: float
    lead_time_days: int
    partial: bool

class RestockRecommendations(BaseModel):
    budget: float
    items: List[RestockRecommendation]
    total_cost: float
    remaining_budget: float
    full_cost: float

class RestockLine(BaseModel):
    sku: str
    name: str
    category: str
    quantity: int
    unit_cost: float
    line_total: float
    lead_time_days: int

class RestockOrder(BaseModel):
    id: str
    order_number: str
    created_date: str  # ISO date, YYYY-MM-DD
    status: Literal["Submitted"] = "Submitted"
    budget: float
    total_cost: float
    lead_time_days: int
    expected_delivery: str  # ISO date, YYYY-MM-DD
    lines: List[RestockLine]

class RestockItemRequest(BaseModel):
    sku: str = Field(min_length=1)
    quantity: int = Field(gt=0)

class CreateRestockOrderRequest(BaseModel):
    # Finite only: to_cents(inf) raises OverflowError, which would surface as a 500.
    budget: float = Field(gt=0, allow_inf_nan=False)
    items: List[RestockItemRequest] = Field(min_length=1)

    @field_validator("items")
    @classmethod
    def skus_must_be_unique(cls, items: List[RestockItemRequest]) -> List[RestockItemRequest]:
        skus = [item.sku for item in items]
        if len(skus) != len(set(skus)):
            raise ValueError("each sku may appear only once per order")
        return items

# API endpoints
@app.get("/")
def root():
    return {"message": "Factory Inventory Management System API", "version": "1.0.0"}

@app.get("/api/inventory", response_model=List[InventoryItem])
def get_inventory(
    warehouse: Optional[str] = None,
    category: Optional[str] = None
):
    """Get all inventory items with optional filtering"""
    return apply_filters(inventory_items, warehouse, category)

@app.get("/api/inventory/{item_id}", response_model=InventoryItem)
def get_inventory_item(item_id: str):
    """Get a specific inventory item"""
    item = next((item for item in inventory_items if item["id"] == item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    return item

@app.get("/api/orders", response_model=List[Order])
def get_orders(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get all orders with optional filtering"""
    filtered_orders = apply_filters(orders, warehouse, category, status)
    filtered_orders = filter_by_month(filtered_orders, month)
    return filtered_orders

@app.get("/api/orders/{order_id}", response_model=Order)
def get_order(order_id: str):
    """Get a specific order"""
    order = next((order for order in orders if order["id"] == order_id), None)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order

@app.get("/api/demand", response_model=List[DemandForecast])
def get_demand_forecasts():
    """Get demand forecasts"""
    return demand_forecasts

@app.get("/api/backlog", response_model=List[BacklogItem])
def get_backlog():
    """Get backlog items with purchase order status"""
    # Add has_purchase_order flag to each backlog item
    result = []
    for item in backlog_items:
        item_dict = dict(item)
        # Check if this backlog item has a purchase order
        po = next((po for po in purchase_orders if po["backlog_item_id"] == item["id"]), None)
        item_dict["has_purchase_order"] = po is not None
        # The dashboard switches "Create PO" to "View PO" on this id, so it must
        # survive a reload rather than live only in client state.
        item_dict["purchase_order_id"] = po["id"] if po else None
        result.append(item_dict)
    return result

@app.get("/api/dashboard/summary")
def get_dashboard_summary(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get summary statistics for dashboard with optional filtering"""
    # Filter inventory
    filtered_inventory = apply_filters(inventory_items, warehouse, category)

    # Filter orders
    filtered_orders = apply_filters(orders, warehouse, category, status)
    filtered_orders = filter_by_month(filtered_orders, month)

    total_inventory_value = sum(item["quantity_on_hand"] * item["unit_cost"] for item in filtered_inventory)
    low_stock_items = len([item for item in filtered_inventory if item["quantity_on_hand"] <= item["reorder_point"]])
    pending_orders = len([order for order in filtered_orders if order["status"] in ["Processing", "Backordered"]])
    total_backlog_items = len(backlog_items)

    return {
        "total_inventory_value": round(total_inventory_value, 2),
        "low_stock_items": low_stock_items,
        "pending_orders": pending_orders,
        "total_backlog_items": total_backlog_items,
        "total_orders_value": sum(order["total_value"] for order in filtered_orders)
    }

@app.get("/api/spending/summary")
def get_spending_summary():
    """Get spending summary statistics"""
    return spending_summary

@app.get("/api/spending/monthly")
def get_monthly_spending():
    """Get monthly spending breakdown"""
    return monthly_spending

@app.get("/api/spending/categories")
def get_category_spending():
    """Get spending by category"""
    return category_spending

@app.get("/api/spending/transactions")
def get_recent_transactions():
    """Get recent transactions"""
    return recent_transactions

class QuarterlyReport(BaseModel):
    quarter: str  # e.g. "Q1-2025"
    total_orders: int
    total_revenue: float
    delivered_orders: int
    avg_order_value: float
    fulfillment_rate: float  # percent of orders delivered

class MonthlyTrend(BaseModel):
    month: str  # YYYY-MM
    order_count: int
    revenue: float
    delivered_count: int

def order_year_month(order: dict) -> Optional[tuple]:
    """(year, month) from an order's ISO order_date, or None if it is missing or malformed."""
    order_date = order.get('order_date') or ''
    try:
        year, month = int(order_date[0:4]), int(order_date[5:7])
    except ValueError:
        return None
    return (year, month) if 1 <= month <= 12 else None

def filtered_report_orders(warehouse, category, status, month) -> list:
    """Orders narrowed by the global filter bar, same rules as /api/orders."""
    return filter_by_month(apply_filters(orders, warehouse, category, status), month)

@app.get("/api/reports/quarterly", response_model=List[QuarterlyReport])
def get_quarterly_reports(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Quarterly performance from orders, honoring the global filters."""
    quarters = {}
    for order in filtered_report_orders(warehouse, category, status, month):
        year_month = order_year_month(order)
        if year_month is None:
            continue
        year, month_number = year_month
        # Derive the quarter from the date instead of hard-coding 2025 months,
        # so orders from any year are counted. The key sorts chronologically;
        # sorting the "Qn-YYYY" label would put Q1-2026 before Q2-2025.
        key = (year, (month_number - 1) // 3 + 1)
        data = quarters.setdefault(key, {
            'quarter': f"Q{key[1]}-{year}",
            'total_orders': 0,
            'total_revenue': 0.0,
            'delivered_orders': 0,
        })
        data['total_orders'] += 1
        data['total_revenue'] += order.get('total_value', 0)
        if order.get('status') == 'Delivered':
            data['delivered_orders'] += 1

    result = []
    for key in sorted(quarters):
        data = quarters[key]
        # Round money once here so float sums (7551977.410000001) never reach the UI.
        data['avg_order_value'] = round(data['total_revenue'] / data['total_orders'], 2)
        data['total_revenue'] = round(data['total_revenue'], 2)
        data['fulfillment_rate'] = round(data['delivered_orders'] / data['total_orders'] * 100, 1)
        result.append(data)
    return result

@app.get("/api/reports/monthly-trends", response_model=List[MonthlyTrend])
def get_monthly_trends(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Month-over-month order count and revenue, honoring the global filters."""
    months = {}
    for order in filtered_report_orders(warehouse, category, status, month):
        year_month = order_year_month(order)
        if year_month is None:
            continue
        key = f"{year_month[0]:04d}-{year_month[1]:02d}"
        data = months.setdefault(key, {'month': key, 'order_count': 0, 'revenue': 0.0, 'delivered_count': 0})
        data['order_count'] += 1
        data['revenue'] += order.get('total_value', 0)
        if order.get('status') == 'Delivered':
            data['delivered_count'] += 1

    result = [months[key] for key in sorted(months)]
    for data in result:
        data['revenue'] = round(data['revenue'], 2)
    return result

# Tasks: in-memory, user-created (same lifecycle as purchase orders).
# Ids are prefixed strings so they never collide with the numeric ids of the
# mock profile tasks the client merges into the same list.
def next_task_id() -> str:
    numbers = []
    for task in tasks:
        prefix, _, number = str(task["id"]).partition("-")
        if prefix == "task" and number.isdigit():
            numbers.append(int(number))
    return f"task-{max(numbers, default=0) + 1}"

def find_task(task_id: str) -> dict:
    for task in tasks:
        if task["id"] == task_id:
            return task
    raise HTTPException(status_code=404, detail=f"Task {task_id} not found")

@app.get("/api/tasks", response_model=List[Task])
def get_tasks():
    """Get all tasks, newest first."""
    return tasks

@app.post("/api/tasks", response_model=Task, status_code=201)
def create_task(request: CreateTaskRequest):
    """Create a task. New tasks go to the front so the list stays newest first."""
    task = Task(id=next_task_id(), status="pending", **request.model_dump())
    tasks.insert(0, task.model_dump())
    return task

@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: str):
    """Delete a task by id."""
    tasks.remove(find_task(task_id))
    return {"message": f"Task {task_id} deleted"}

@app.patch("/api/tasks/{task_id}", response_model=Task)
def toggle_task(task_id: str):
    """Toggle a task between pending and completed."""
    task = find_task(task_id)
    task["status"] = "completed" if task["status"] == "pending" else "pending"
    return task

# Restocking: recommendations from the demand forecast plus in-memory submitted orders.
# Money is handled in integer cents so budget checks and partial fills never drift
# on floating-point rounding (e.g. 0.3 / 0.1 == 2.999...).
def to_cents(amount: float) -> int:
    return int(round(amount * 100))

def lead_days_for(category: str) -> int:
    return CATEGORY_LEAD_DAYS.get(category, DEFAULT_LEAD_DAYS)

def quantities_on_order() -> dict:
    """Units per SKU already covered by submitted restock orders.

    Submitted orders don't change quantity_on_hand (nothing has been received yet),
    so without this the same shortfall would be recommended, and ordered, again.
    """
    on_order = {}
    for order in restock_orders:
        for line in order["lines"]:
            on_order[line["sku"]] = on_order.get(line["sku"], 0) + line["quantity"]
    return on_order

def shortfall_of(forecast: dict, on_order: dict) -> int:
    covered = forecast["quantity_on_hand"] + on_order.get(forecast["item_sku"], 0)
    return max(0, forecast["forecasted_demand"] - covered)

def next_restock_number() -> int:
    numbers = []
    for order in restock_orders:
        prefix, _, number = str(order["id"]).partition("-")
        if prefix == "restock" and number.isdigit():
            numbers.append(int(number))
    return max(numbers, default=0) + 1

@app.get("/api/restock/recommendations", response_model=RestockRecommendations)
def get_restock_recommendations(budget: float = Query(0, ge=0, allow_inf_nan=False)):
    """Recommend forecast items to restock within a budget.

    Ranking: items whose demand trend is increasing come first, then everything else;
    within each group the largest shortfall (forecasted demand minus stock on hand
    minus units already on order from submitted restock orders) comes first. The budget is filled greedily down that list: a line is funded in
    full if it fits, otherwise with as many whole units as the remaining budget buys
    (flagged partial). Lines the budget never reaches are returned with quantity 0.
    """
    on_order = quantities_on_order()
    candidates = [f for f in demand_forecasts if shortfall_of(f, on_order) > 0]
    candidates.sort(key=lambda f: (f["trend"].lower() != "increasing", -shortfall_of(f, on_order)))

    remaining = to_cents(budget)
    full_cost = 0
    total = 0
    items = []
    for forecast in candidates:
        shortfall = shortfall_of(forecast, on_order)
        unit = to_cents(forecast["unit_cost"])
        full_cost += unit * shortfall
        quantity = min(shortfall, remaining // unit) if unit > 0 else shortfall
        line = unit * quantity
        remaining -= line
        total += line
        items.append(RestockRecommendation(
            sku=forecast["item_sku"],
            name=forecast["item_name"],
            category=forecast["category"],
            trend=forecast["trend"],
            forecasted_demand=forecast["forecasted_demand"],
            quantity_on_hand=forecast["quantity_on_hand"],
            quantity_on_order=on_order.get(forecast["item_sku"], 0),
            shortfall=shortfall,
            unit_cost=forecast["unit_cost"],
            recommended_quantity=quantity,
            line_total=line / 100,
            lead_time_days=lead_days_for(forecast["category"]),
            partial=0 < quantity < shortfall,
        ))

    return RestockRecommendations(
        budget=budget,
        items=items,
        total_cost=total / 100,
        remaining_budget=remaining / 100,
        full_cost=full_cost / 100,
    )

@app.get("/api/restock-orders", response_model=List[RestockOrder])
def get_restock_orders():
    """Get submitted restocking orders, newest first."""
    return restock_orders

@app.post("/api/restock-orders", response_model=RestockOrder, status_code=201)
def create_restock_order(request: CreateRestockOrderRequest):
    """Submit a restocking order.

    The server is the source of truth for pricing: the client sends only sku and
    quantity, and unit cost, totals, and lead time come from the forecast data.
    The order's lead time is its slowest line's category lead time.
    """
    forecasts_by_sku = {f["item_sku"]: f for f in demand_forecasts}
    unknown = [item.sku for item in request.items if item.sku not in forecasts_by_sku]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown SKU(s): {', '.join(unknown)}")

    lines = []
    total = 0
    for item in request.items:
        forecast = forecasts_by_sku[item.sku]
        line_cents = to_cents(forecast["unit_cost"]) * item.quantity
        total += line_cents
        lines.append(RestockLine(
            sku=item.sku,
            name=forecast["item_name"],
            category=forecast["category"],
            quantity=item.quantity,
            unit_cost=forecast["unit_cost"],
            line_total=line_cents / 100,
            lead_time_days=lead_days_for(forecast["category"]),
        ))

    if total > to_cents(request.budget):
        raise HTTPException(
            status_code=400,
            detail=f"Order total {total / 100:.2f} exceeds budget {request.budget:.2f}",
        )

    number = next_restock_number()
    today = date.today()
    lead_time = max(line.lead_time_days for line in lines)
    order = RestockOrder(
        id=f"restock-{number}",
        order_number=f"RST-{number:04d}",
        created_date=today.isoformat(),
        budget=request.budget,
        total_cost=total / 100,
        lead_time_days=lead_time,
        expected_delivery=(today + timedelta(days=lead_time)).isoformat(),
        lines=lines,
    )
    restock_orders.insert(0, order.model_dump())
    return order

# Purchase orders: one per backlog (shortage) item, created from the dashboard's
# "Create PO" button. In-memory like tasks and restock orders.
def find_backlog_item(backlog_item_id: str) -> dict:
    item = next((b for b in backlog_items if b["id"] == backlog_item_id), None)
    if item is None:
        raise HTTPException(status_code=404, detail="Backlog item not found")
    return item

def next_purchase_order_number() -> int:
    numbers = [int(po["id"].split("-")[1]) for po in purchase_orders
               if po["id"].startswith("po-") and po["id"].split("-")[1].isdigit()]
    return max(numbers, default=0) + 1

@app.post("/api/purchase-orders", response_model=PurchaseOrder, status_code=201)
def create_purchase_order(request: CreatePurchaseOrderRequest):
    find_backlog_item(request.backlog_item_id)
    # One PO per shortage: a second one would double-order the same gap.
    if any(po["backlog_item_id"] == request.backlog_item_id for po in purchase_orders):
        raise HTTPException(status_code=409, detail="A purchase order already exists for this backlog item")
    purchase_order = {
        "id": f"po-{next_purchase_order_number()}",
        "backlog_item_id": request.backlog_item_id,
        "supplier_name": request.supplier_name,
        "quantity": request.quantity,
        "unit_cost": request.unit_cost,
        "expected_delivery_date": request.expected_delivery_date,
        "status": "Pending",
        "created_date": date.today().isoformat(),
        "notes": request.notes.strip() if request.notes and request.notes.strip() else None,
    }
    purchase_orders.append(purchase_order)
    return purchase_order

@app.get("/api/purchase-orders/{backlog_item_id}", response_model=PurchaseOrder)
def get_purchase_order_by_backlog_item(backlog_item_id: str):
    """Look up a PO by the backlog item it covers (the path the client already calls)."""
    po = next((po for po in purchase_orders if po["backlog_item_id"] == backlog_item_id), None)
    if po is None:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    return po

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
