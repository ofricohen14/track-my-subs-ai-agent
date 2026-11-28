import csv
from pydantic import BaseModel, Field, ConfigDict, ValidationError, TypeAdapter , model_validator, model_validator
from datetime import date
from pathlib import Path
import time
import random
from typing import Literal
from decimal import Decimal, ROUND_HALF_UP,InvalidOperation
from src import database
from src.state import consume_approval
import sqlite3
import json

# מגבלות ביצוע
MAX_RETRIES = 2
TIMEOUT = 5


# מבנה של עסקה תקינה
class Transaction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transaction_id: str = Field(min_length=1)
    date: date
    merchant: str = Field(min_length=1)
    amount: float = Field(gt=0, allow_inf_nan=False)

# סכמת קלט לייבוא עסקאות
class ImportTransactionsArgs(BaseModel):

    # מניעת שדות נוספים
    model_config = ConfigDict(extra="forbid")

    # נתיב לקובץ העסקאות
    file_path: str = Field(min_length=1)

# מבנה של מנוי פוטנציאלי
class SubscriptionCandidate(BaseModel):
    merchant: str #שם בית העסק 
    monthly_price: float     #מחיר חיוב אחרון 
    charge_count: int     # מספר החיובים שזוהו
    last_charge_date: str   # תאריך חיוב אחרון 
    price_changed: bool   # האם השתנה לאורך התקופה 


# סכמת פלט לייבוא עסקאות
class ImportTransactionsOutput(BaseModel):
    total_transactions: int      # מספר עסקאות מהקובץ
    candidates: list[SubscriptionCandidate]   # רשימת מנויים פוטנציאליים 

# מבנה פרטי השגיאה
class ErrorDetails(BaseModel):
    type: str
    message: str
    retryable: bool


# מבנה פלט במקרה של שגיאה
class ErrorOutput(BaseModel):
    status: Literal["error"]
    error: ErrorDetails


# מבנה פלט במקרה של הצלחה
class ImportTransactionsSuccess(BaseModel):
    status: Literal["ok"]
    data: ImportTransactionsOutput

# סכמת קלט לניהול מנויים
class ManageSubscriptionsArgs(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True
    )

    action: Literal["add", "update"]

    subscription_id: int | None = Field(default=None, gt=0)

    name: str | None = Field(default=None, min_length=1)

    category: str | None = Field(default=None, min_length=1)

    monthly_price: float | None = Field(
        default=None,
        gt=0,
        allow_inf_nan=False
    )

    # אימות בהתאם לסוג הפעולה
    @model_validator(mode="after")
    def validate_action(self):

        if self.action == "add":

            if self.subscription_id is not None:
                raise ValueError("Subscription ID is not allowed for add")

            if (self.name is None or
                self.category is None or
                self.monthly_price is None):

                raise ValueError("Missing required subscription details")

        elif self.action == "update":

            if self.subscription_id is None:
                raise ValueError("Subscription ID is required")

            if (self.name is None and
                self.category is None and
                self.monthly_price is None):

                raise ValueError("At least one field must be updated")

        return self

# מבנה מנוי שמור
class Subscription(BaseModel):
    subscription_id: int
    name: str
    category: str
    monthly_price: float


# נתוני הפעולה שבוצעה
class ManageSubscriptionsData(BaseModel):
    action: Literal["add", "update"]
    subscription: Subscription


# פלט הצלחה לניהול מנויים
class ManageSubscriptionsSuccess(BaseModel):
    status: Literal["ok"]
    data: ManageSubscriptionsData

# סכמת קלט לחישוב הוצאות וחיסכון
class CalculateExpensesArgs(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True
    )

    action: Literal["summary", "savings"]

    subscription_id: int | None = Field(
        default=None,
        gt=0
    )

    alternative_price: float | None = Field(
        default=None,
        ge=0,
        allow_inf_nan=False
    )

    @model_validator(mode="after")
    def validate_action(self):

        if self.action == "savings":
            if (self.subscription_id is None or
                self.alternative_price is None):

                raise ValueError(
                    "Subscription ID and alternative price are required"
                )

        elif self.action == "summary":
            if (self.subscription_id is not None or
                self.alternative_price is not None):

                raise ValueError(
                    "Summary does not require additional details"
                )

        return self
# פלט חישוב הוצאות
class ExpensesSummaryData(BaseModel):
    action: Literal["summary"]
    subscription_count: int
    monthly_total: float
    annual_total: float


# פלט חישוב חיסכון
class ExpensesSavingsData(BaseModel):
    action: Literal["savings"]
    subscription_id: int
    name: str
    current_price: float
    alternative_price: float
    monthly_savings: float
    annual_savings: float


# פלט הצלחה של כלי חישוב הוצאות
class CalculateExpensesSuccess(BaseModel):
    status: Literal["ok"]
    data: ExpensesSummaryData | ExpensesSavingsData

# סכמת קלט לחיפוש חלופות
class SearchAlternativesArgs(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True
    )

    category: str = Field(min_length=1)

    current_price: float = Field(
        gt=0,
        allow_inf_nan=False
    )


# מבנה חלופה בקטלוג
class Alternative(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True
    )

    alternative_id: int = Field(gt=0)
    name: str = Field(min_length=1)
    category: str = Field(min_length=1)
    monthly_price: float = Field(
        ge=0,
        allow_inf_nan=False
    )
    description: str = Field(min_length=1)
    source: str = Field(min_length=1)
    is_synthetic: bool


# נתוני תוצאות החיפוש
class SearchAlternativesData(BaseModel):
    category: str
    current_price: float
    alternatives: list[Alternative]


# פלט הצלחה של כלי חיפוש החלופות
class SearchAlternativesSuccess(BaseModel):
    status: Literal["ok"]
    data: SearchAlternativesData

# סכמת קלט למחיקת מנוי
class DeleteSubscriptionArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subscription_id: int = Field(gt=0, strict=True)


# נתוני המנוי שנמחק
class DeleteSubscriptionData(BaseModel):
    subscription_id: int
    name: str
    deleted: Literal[True]


# פלט הצלחה של כלי המחיקה
class DeleteSubscriptionSuccess(BaseModel):
    status: Literal["ok"]
    data: DeleteSubscriptionData

# סכמת קלט לשליפת מנויים
class GetSubscriptionsArgs(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True
    )

    name: str | None = Field(
        default=None,
        min_length=1
    )

    category: str | None = Field(
        default=None,
        min_length=1
    )


# נתוני המנויים שנמצאו
class GetSubscriptionsData(BaseModel):
    subscription_count: int
    subscriptions: list[Subscription]


# פלט הצלחה של כלי שליפת המנויים
class GetSubscriptionsSuccess(BaseModel):
    status: Literal["ok"]
    data: GetSubscriptionsData

# אימות מבנה הפלט של כלי הייבוא
IMPORT_OUTPUT_ADAPTER = TypeAdapter(
    ImportTransactionsSuccess | ErrorOutput
)
# אימות מבנה הפלט של כלי ניהול המנויים
MANAGE_OUTPUT_ADAPTER = TypeAdapter(
    ManageSubscriptionsSuccess | ErrorOutput
)
# אימות פלט כלי חישוב ההוצאות
EXPENSES_OUTPUT_ADAPTER = TypeAdapter(
    CalculateExpensesSuccess | ErrorOutput
)

# אימות פלט כלי חיפוש החלופות
ALTERNATIVES_OUTPUT_ADAPTER = TypeAdapter(
    SearchAlternativesSuccess | ErrorOutput
)

# אימות פלט כלי המחיקה
DELETE_OUTPUT_ADAPTER = TypeAdapter(
    DeleteSubscriptionSuccess | ErrorOutput
)

# אימות פלט כלי שליפת המנויים
GET_SUBSCRIPTIONS_OUTPUT_ADAPTER = TypeAdapter(
    GetSubscriptionsSuccess | ErrorOutput
)

# חוזה הכלי לייבוא עסקאות
IMPORT_TRANSACTIONS_CONTRACT = {
    "name": "import_transactions",
    "description": (
        "Read a CSV transaction file and identify potential "
        "recurring subscriptions. Does not save subscriptions."
    ),
    "input_schema": ImportTransactionsArgs.model_json_schema(),
    "output_schema": IMPORT_OUTPUT_ADAPTER.json_schema(),
    "requires_approval": False
}

# חוזה הכלי לניהול מנויים
MANAGE_SUBSCRIPTIONS_CONTRACT = {
    "name": "manage_subscriptions",

    "description": (
        "Add a new subscription or update an existing "
        "subscription. Requires explicit user approval."
    ),

    "input_schema": ManageSubscriptionsArgs.model_json_schema(),

    "output_schema": MANAGE_OUTPUT_ADAPTER.json_schema(),

    "requires_approval": True
}

# חוזה כלי חישוב ההוצאות
CALCULATE_EXPENSES_CONTRACT = {
    "name": "calculate_expenses",

    "description": (
        "Calculate monthly and annual subscription expenses "
        "or potential savings from an alternative subscription. "
        "Does not modify stored subscriptions."
    ),

    "input_schema": CalculateExpensesArgs.model_json_schema(),

    "output_schema": EXPENSES_OUTPUT_ADAPTER.json_schema(),

    "requires_approval": False
}

# חוזה כלי חיפוש החלופות
SEARCH_ALTERNATIVES_CONTRACT = {
    "name": "search_alternatives",

    "description": (
        "Search the internal demo catalog for cheaper "
        "subscription alternatives in the same category. "
        "Prices are synthetic and not verified market prices. "
        "Does not modify subscriptions."
    ),

    "input_schema": SearchAlternativesArgs.model_json_schema(),

    "output_schema": ALTERNATIVES_OUTPUT_ADAPTER.json_schema(),

    "requires_approval": False
}

# חוזה כלי מחיקת מנוי
DELETE_SUBSCRIPTION_CONTRACT = {
    "name": "delete_subscription",

    "description": (
        "Delete one stored subscription belonging to "
        "the current user. Requires explicit user approval. "
        "Does not cancel the actual subscription "
        "with the service provider."
    ),

    "input_schema": DeleteSubscriptionArgs.model_json_schema(),

    "output_schema": DELETE_OUTPUT_ADAPTER.json_schema(),

    "requires_approval": True
}

# חוזה כלי שליפת המנויים
GET_SUBSCRIPTIONS_CONTRACT = {
    "name": "get_subscriptions",

    "description": (
        "Retrieve stored subscriptions belonging to "
        "the current user. Supports optional filtering "
        "by subscription name and category. "
        "Does not modify stored data."
    ),

    "input_schema": GetSubscriptionsArgs.model_json_schema(),

    "output_schema": GET_SUBSCRIPTIONS_OUTPUT_ADAPTER.json_schema(),

    "requires_approval": False
}

# החזרת תוצאה תקינה
def ok(data):
    return {
        "status": "ok",
        "data": data
    }


# החזרת שגיאה
def err(kind, msg, retryable=False):
    return {
        "status": "error",
        "error": {
            "type": kind,
            "message": msg,
            "retryable": retryable
        }
    }

# רשימת הכלים המורשים
ALLOWED_TOOLS = {
    "import_transactions",
    "manage_subscriptions",
    "calculate_expenses",
    "search_alternatives",
    "delete_subscription",
    "get_subscriptions"
}


# התאמת סכמת קלט לכל כלי
INPUT_SCHEMAS = {
    "import_transactions": ImportTransactionsArgs,
    "manage_subscriptions": ManageSubscriptionsArgs,
    "calculate_expenses": CalculateExpensesArgs,
    "search_alternatives": SearchAlternativesArgs,
    "delete_subscription": DeleteSubscriptionArgs,
    "get_subscriptions": GetSubscriptionsArgs
}

# קובצי העסקאות המורשים
DATA_DIR = Path(__file__).resolve().parent.parent / "data" #	הנתיב לתיקיית הנתונים

ALTERNATIVES_PATH = DATA_DIR / "alternatives.json"

ALLOWED_FILES = {
    DATA_DIR / "transactions.csv",
    DATA_DIR / "transactions_injection.csv"
    
}


# בדיקת הרשאת גישה לקובץ
def is_allowed_file(file_path):
    path = Path(file_path).resolve()
    return path in ALLOWED_FILES

# אימות הרשאות וקלט של הכלים
def check(name, raw_args):

    if name not in ALLOWED_TOOLS:
        return None, ("permission_denied", "Tool not allowed")

    try:
        schema = INPUT_SCHEMAS[name]
        args = schema(**raw_args)

    except (ValidationError, TypeError):
        return None, ("invalid_input", "Invalid tool arguments")

    # בדיקת הרשאת גישה לקובץ עבור כלי הייבוא
    if name == "import_transactions":
        try:
            if not is_allowed_file(args.file_path):
                return None, (
                    "permission_denied",
                    "File access denied"
                )

        except (ValueError, OSError, RuntimeError):
            return None, (
                "invalid_input",
                "Invalid file path"
            )

    return args, None

# בדיקת חריגה ממגבלת הזמן
def check_timeout(start, timeout):
    elapsed = time.monotonic() - start

    if elapsed >= timeout:
        raise TimeoutError("Tool execution timed out")


# קריאת העסקאות עם מגבלת זמן
def read_transactions(file_path, timeout=TIMEOUT):
    start = time.monotonic() #מדידת זמן שחלף
    rows = []

    with open(file_path, "r", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)

        for row in reader:
            if time.monotonic() - start >= timeout:
                raise TimeoutError("File reading timed out") #	עצירת הפעולה כאשר הזמן שהוגדר חלף

            rows.append(row) #הוספת העסקה לרשימה

    return rows



# אימות וניקוי העסקאות
def validate_transactions(rows):
    transactions = []
    seen_ids = set()

    for row in rows:

        # הסרת רווחים מיותרים
        clean_row = {
            key: value.strip() if isinstance(value, str) else value
            for key, value in row.items()
        }

        # אימות לפי סכמת העסקה
        transaction = Transaction(**clean_row) #אימות הנתונים והמרתם לטיפוסים המתאימים

        # בדיקת מזהה עסקה כפול
        if transaction.transaction_id in seen_ids:
            raise ValueError("Duplicate transaction ID")  #עצירת הפעולה במקרה של מזהה כפול

        seen_ids.add(transaction.transaction_id)
        transactions.append(transaction) #הוספת עסקה תקינה לרשימה

    return transactions

    # קיבוץ עסקאות לפי בית עסק
def group_transactions(transactions):
    groups = {}

    for transaction in transactions:
        merchant = transaction.merchant.lower()

        if merchant not in groups:
            groups[merchant] = []

        groups[merchant].append(transaction)

    # מיון העסקאות לפי תאריך
    for merchant in groups:
        groups[merchant].sort(key=lambda t: t.date)

    return groups

    # זיהוי מנויים פוטנציאליים
def detect_subscriptions(groups):
    candidates = []    #  רשימת מנויים פוטנציאליים 

    for merchant, items in groups.items():

        # לפחות שני חיובים
        if len(items) < 2:
            continue

        # חישוב הפרשי ימים
        gaps = []

        for i in range(1, len(items)):
            days = (items[i].date - items[i - 1].date).days
            gaps.append(days)

        # בדיקת חיוב חודשי
        if all(25 <= gap <= 35 for gap in gaps):

            prices = [item.amount for item in items]

            candidate = SubscriptionCandidate(
                merchant=items[-1].merchant,
                monthly_price=items[-1].amount,
                charge_count=len(items),
                last_charge_date=items[-1].date.isoformat(),
                price_changed=len(set(prices)) > 1
            )

            candidates.append(candidate)

    return candidates


# ייבוא עסקאות וזיהוי מנויים
def import_transactions(file_path, timeout=TIMEOUT):
    start = time.monotonic()

    rows = read_transactions(file_path, timeout=timeout)#עסקאות גולמיות 
    check_timeout(start, timeout)

    transactions = validate_transactions(rows)#העסקאות לאחר אימות וניקוי
    check_timeout(start, timeout)

    groups = group_transactions(transactions)#העסקאות מקובצות לפי בית עסק
    check_timeout(start, timeout)

    candidates = detect_subscriptions(groups)#	המנויים הפוטנציאליים שזוהו
    check_timeout(start, timeout)

    # בניית הפלט
    result = ImportTransactionsOutput(
        total_transactions=len(transactions),
        candidates=candidates
    )

    output = result.model_dump(mode="json")#המרת pydantic למילון 
    check_timeout(start, timeout)

    return output

# ביצוע הכלי וטיפול בשגיאות
def execute_import(file_path):
    try:
        result = import_transactions(file_path)
        return ok(result)

    except FileNotFoundError:
        return err("file_not_found", "CSV file not found")

    except PermissionError:
        return err("permission_denied", "Cannot access file")

    except (ValueError, csv.Error):
        return err("invalid_input", "Invalid transaction data")

    except TimeoutError:
        return err("timeout", "File reading timed out", True) #עם ניסיון חוזר לכן TRUE

    except OSError:
        return err("file_error", "Unable to read file")

# אימות הפלט של הכלי
def validate_import_output(result):
    try:
        validated = IMPORT_OUTPUT_ADAPTER.validate_python(result)
        return validated.model_dump(mode="json")

    except ValidationError:
        return err(
            "invalid_output",
            "Invalid tool output"
        )

# חישוב הוצאות וחיסכון
def calculate_expenses(args, user_id):

    # חישוב סך ההוצאות
    if args.action == "summary":

        subscriptions = database.list_subscriptions(user_id)

        monthly_total = sum(
            sub["monthly_price"] for sub in subscriptions
        )

        return ok({
            "action": "summary",
            "subscription_count": len(subscriptions),
            "monthly_total": monthly_total / 100,
            "annual_total": (monthly_total * 12) / 100
        })

    # חישוב חיסכון בעקבות מעבר לחלופה
    subscription = database.get_subscription(
        user_id,
        args.subscription_id
    )

    if subscription is None:
        return err(
            "not_found",
            "Subscription not found"
        )

    current_price = subscription["monthly_price"]

    alternative_price = price_to_agorot(
        args.alternative_price
    )

    monthly_savings = current_price - alternative_price

    return ok({
        "action": "savings",
        "subscription_id": subscription["subscription_id"],
        "name": subscription["name"],
        "current_price": current_price / 100,
        "alternative_price": alternative_price / 100,
        "monthly_savings": monthly_savings / 100,
        "annual_savings": (monthly_savings * 12) / 100
    })

    # הפעלת כלי חישוב ההוצאות וטיפול בשגיאות
def execute_expenses(args, user_id):
    try:
        return calculate_expenses(args, user_id)

    except (InvalidOperation, OverflowError):
        return err(
            "invalid_input",
            "Invalid price value"
        )

    except sqlite3.OperationalError as error:
        if "locked" in str(error).lower():
            return err(
                "database_locked",
                "Database is temporarily locked",
                retryable=True
            )

        return err(
            "database_error",
            "Database operation failed"
        )

    except sqlite3.DatabaseError:
        return err(
            "database_error",
            "Unable to access database"
        )


# אימות הפלט של כלי חישוב ההוצאות
def validate_expenses_output(result):
    try:
        validated = EXPENSES_OUTPUT_ADAPTER.validate_python(result)

        return validated.model_dump(mode="json")

    except ValidationError:
        return err(
            "invalid_output",
            "Invalid tool output"
        )

# טעינת קטלוג החלופות ואימות הנתונים
def load_alternatives():
    with open(ALTERNATIVES_PATH, "r", encoding="utf-8") as file:
        raw_data = json.load(file)

    adapter = TypeAdapter(list[Alternative])

    alternatives = adapter.validate_python(raw_data)

    return alternatives

# חיפוש חלופות זולות באותה קטגוריה
def search_alternatives(args):

    alternatives = load_alternatives()

    current_price = price_to_agorot(args.current_price)

    matches = []

    for alternative in alternatives:

        same_category = (
            alternative.category.casefold()
            == args.category.casefold()
        )

        cheaper_price = (
            price_to_agorot(alternative.monthly_price)
            < current_price
        )

        if same_category and cheaper_price:
            matches.append(alternative)

    # מיון החלופות מהזולה ליקרה
    matches.sort(key=lambda item: item.monthly_price)

    return ok({
        "category": args.category,
        "current_price": args.current_price,
        "alternatives": [
            item.model_dump(mode="json")
            for item in matches
        ]
    })
# הפעלת כלי חיפוש החלופות וטיפול בשגיאות
def execute_alternatives(args):
    try:
        return search_alternatives(args)

    except FileNotFoundError:
        return err(
            "file_not_found",
            "Alternatives catalog not found"
        )

    except (json.JSONDecodeError, ValidationError, UnicodeError):
        return err(
            "invalid_catalog",
            "Invalid alternatives catalog"
        )

    except PermissionError:
        return err(
            "permission_denied",
            "Cannot access alternatives catalog"
        )

    except (InvalidOperation, OverflowError):
        return err(
            "invalid_input",
            "Invalid price value"
        )

    except TimeoutError:
        return err(
            "timeout",
            "Catalog reading timed out",
            retryable=True
        )

    except OSError:
        return err(
            "file_error",
            "Unable to read alternatives catalog"
        )


# אימות הפלט של כלי חיפוש החלופות
def validate_alternatives_output(result):
    try:
        validated = ALTERNATIVES_OUTPUT_ADAPTER.validate_python(result)

        return validated.model_dump(mode="json")

    except ValidationError:
        return err(
            "invalid_output",
            "Invalid tool output"
        )
# מחיקת מנוי לאחר אישור המשתמש
def delete_subscription(args, user_id, thread_id, approval):

    # בדיקה ומימוש האישור
    if not consume_approval(
        approval,
        user_id,
        thread_id,
        "delete_subscription",
        args.model_dump()
    ):
        return err(
            "approval_required",
            "Valid user approval is required"
        )

    # שליפת פרטי המנוי לפני המחיקה
    subscription = database.get_subscription(
        user_id,
        args.subscription_id
    )

    if subscription is None:
        return err(
            "not_found",
            "Subscription not found"
        )

    # מחיקת המנוי
    deleted = database.delete_subscription(
        user_id,
        args.subscription_id
    )

    if not deleted:
        return err(
            "not_found",
            "Subscription not found"
        )

    return ok({
        "subscription_id": args.subscription_id,
        "name": subscription["name"],
        "deleted": True
    })
# הפעלת כלי המחיקה וטיפול בשגיאות
def execute_delete(args, user_id, thread_id, approval):
    try:
        return delete_subscription(
            args,
            user_id,
            thread_id,
            approval
        )

    except sqlite3.OperationalError as error:
        if "locked" in str(error).lower():
            return err(
                "database_locked",
                "Database is temporarily locked",
                retryable=False
            )

        return err(
            "database_error",
            "Database operation failed"
        )

    except OverflowError:
        return err(
            "invalid_input",
            "Invalid subscription ID"
        )

    except sqlite3.DatabaseError:
        return err(
            "database_error",
            "Unable to access database"
        )


# אימות פלט כלי המחיקה
def validate_delete_output(result):
    try:
        validated = DELETE_OUTPUT_ADAPTER.validate_python(result)

        return validated.model_dump(mode="json")

    except ValidationError:
        return err(
            "invalid_output",
            "Invalid tool output"
        )
# שליפת מנויים וסינון לפי פרטי החיפוש
def get_subscriptions(args, user_id):

    subscriptions = database.list_subscriptions(user_id)

    matches = []

    for subscription in subscriptions:

        if args.name is not None:
            if args.name.casefold() not in subscription["name"].casefold():
                continue

        if args.category is not None:
            if args.category.casefold() != subscription["category"].casefold():
                continue

        subscription["monthly_price"] /= 100

        matches.append(subscription)

    return ok({
        "subscription_count": len(matches),
        "subscriptions": matches
    })

# הפעלת כלי שליפת המנויים וטיפול בשגיאות
def execute_get_subscriptions(args, user_id):
    try:
        return get_subscriptions(args, user_id)

    except sqlite3.OperationalError as error:
        if "locked" in str(error).lower():
            return err(
                "database_locked",
                "Database is temporarily locked",
                retryable=True
            )

        return err(
            "database_error",
            "Database operation failed"
        )

    except sqlite3.DatabaseError:
        return err(
            "database_error",
            "Unable to access database"
        )


# אימות פלט כלי שליפת המנויים
def validate_get_subscriptions_output(result):
    try:
        validated = GET_SUBSCRIPTIONS_OUTPUT_ADAPTER.validate_python(
            result
        )

        return validated.model_dump(mode="json")

    except ValidationError:
        return err(
            "invalid_output",
            "Invalid tool output"
        )

    
        
# מנגנון הפעלת הכלים
def run_tool(
    name,
    raw_args,
    retries=MAX_RETRIES,
    user_id=None,
    thread_id=None,
    approval=None
):
    args, error = check(name, raw_args)

    if error:
        return err(error[0], error[1])

    # כלים שדורשים זיהוי משתמש ושיחה
    if name in {
        "manage_subscriptions",
        "calculate_expenses",
        "delete_subscription",
        "get_subscriptions"
    }:
        if not user_id or not thread_id:
            return err(
                "permission_denied",
                "User and thread identity are required"
            )

    # הפעלת כלי ניהול המנויים
    if name == "manage_subscriptions":
        result = execute_manage(
            args,
            user_id,
            thread_id,
            approval
        )

        return validate_manage_output(result)

    # הפעלת כלי המחיקה
    if name == "delete_subscription":
        result = execute_delete(
            args,
            user_id,
            thread_id,
            approval
        )

        return validate_delete_output(result)

    # הפעלת כלי קריאה עם אפשרות לניסיון חוזר
    for attempt in range(retries + 1):

        if name == "import_transactions":
            result = execute_import(args.file_path)
            result = validate_import_output(result)

        elif name == "calculate_expenses":
            result = execute_expenses(args, user_id)
            result = validate_expenses_output(result)

        elif name == "search_alternatives":
            result = execute_alternatives(args)
            result = validate_alternatives_output(result)

        elif name == "get_subscriptions":
            result = execute_get_subscriptions(args, user_id)
            result = validate_get_subscriptions_output(result)

        else:
            return err(
                "permission_denied",
                "Tool execution is not supported"
            )

        if result["status"] == "ok":
            return result

        if not result["error"]["retryable"] or attempt == retries:
            return result

        delay = 0.5 * (2 ** attempt)
        jitter = random.uniform(0, 0.2)

        time.sleep(delay + jitter)
        
                
# המרת מחיר משקלים לאגורות
def price_to_agorot(price):
    if price is None:
        return None

    return int(
        (Decimal(str(price)) * 100).quantize(
            Decimal("1"),
            rounding=ROUND_HALF_UP
        )
    )

# ניהול מנויים לאחר אישור המשתמש
def manage_subscriptions(args, user_id, thread_id, approval):

    monthly_price = price_to_agorot(args.monthly_price)

    if monthly_price is not None and monthly_price <= 0:
        return err("invalid_input", "Invalid monthly price")

    # בדיקה ומימוש האישור
    if not consume_approval(
        approval,
        user_id,
        thread_id,
        "manage_subscriptions",
        args.model_dump(exclude_none=True)
    ):
        return err(
            "approval_required",
            "Valid user approval is required"
        )

    # הוספת מנוי
    if args.action == "add":
        subscription_id = database.add_subscription(
            user_id,
            args.name,
            args.category,
            monthly_price
        )

    # עדכון מנוי
    else:
        subscription_id = args.subscription_id

        updated = database.update_subscription(
            user_id,
            subscription_id,
            name=args.name,
            category=args.category,
            monthly_price=monthly_price
        )

        if not updated:
            return err(
                "not_found",
                "Subscription not found"
            )

    # שליפת פרטי המנוי לאחר הפעולה
    subscription = database.get_subscription(
        user_id,
        subscription_id
    )

    if subscription is None:
        return err(
            "not_found",
            "Unable to retrieve subscription"
        )

    # המרת המחיר בחזרה לשקלים
    subscription["monthly_price"] /= 100

    return ok({
        "action": args.action,
        "subscription": subscription
    })

# הפעלת כלי ניהול המנויים וטיפול בשגיאות
def execute_manage(args, user_id, thread_id, approval):

    try:
        return manage_subscriptions(
            args,
            user_id,
            thread_id,
            approval
        )

    except (InvalidOperation, OverflowError):
        return err(
            "invalid_input",
            "Invalid subscription value"
        )

    except sqlite3.IntegrityError:
        return err(
            "integrity_error",
            "Database constraint violation"
        )

    except sqlite3.OperationalError as error:

        if "locked" in str(error).lower():
            return err(
                "database_locked",
                "Database is temporarily locked",
                retryable=False
            )

        return err(
            "database_error",
            "Database operation failed"
        )

    except sqlite3.DatabaseError:
        return err(
            "database_error",
            "Unable to access database"
        )

# אימות הפלט של כלי ניהול המנויים
def validate_manage_output(result):
    try:
        validated = MANAGE_OUTPUT_ADAPTER.validate_python(result)

        return validated.model_dump(mode="json")

    except ValidationError:
        return err(
            "invalid_output",
            "Invalid tool output"
        )