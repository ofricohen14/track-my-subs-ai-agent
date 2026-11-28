import csv
from pydantic import BaseModel, Field, ConfigDict, ValidationError, TypeAdapter
from datetime import date
from pathlib import Path
import time
import random
from typing import Literal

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

# אימות מבנה הפלט של כלי הייבוא
IMPORT_OUTPUT_ADAPTER = TypeAdapter(
    ImportTransactionsSuccess | ErrorOutput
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
    "import_transactions"
}
# קובצי העסקאות המורשים
DATA_DIR = Path(__file__).resolve().parent.parent / "data" #	הנתיב לתיקיית הנתונים

ALLOWED_FILES = {
    DATA_DIR / "transactions.csv",
    DATA_DIR / "transactions_injection.csv"
}


# בדיקת הרשאת גישה לקובץ
def is_allowed_file(file_path):
    path = Path(file_path).resolve()
    return path in ALLOWED_FILES

# בדיקת כלי, קלט והרשאות
def check(name, raw_args):

    # בדיקת כלי מורשה
    if name not in ALLOWED_TOOLS:
        return None, ("permission_denied", "Tool not allowed")

    # אימות הקלט
    try:
        args = ImportTransactionsArgs(**raw_args)

    except (ValidationError, TypeError):
        return None, ("invalid_input", "Invalid tool arguments")

    # בדיקת הרשאת גישה לקובץ
    try:
        if not is_allowed_file(args.file_path):
            return None, ("permission_denied", "File access denied")

    except (ValueError, OSError, RuntimeError):
        return None, ("invalid_input", "Invalid file path")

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

        # הפעלת כלי עם אימות וניסיונות חוזרים
# הפעלת כלי עם אימות וניסיונות חוזרים
def run_tool(name, raw_args, retries=MAX_RETRIES):

    # אימות קלט והרשאות
    args, error = check(name, raw_args)

    if error:
        return err(error[0], error[1])

    # ביצוע הכלי
    for attempt in range(retries + 1):

        result = execute_import(args.file_path)

        # אימות הפלט
        result = validate_import_output(result)

        # הצלחה
        if result["status"] == "ok":
            return result

        # שגיאה קבועה או סיום הניסיונות
        if not result["error"]["retryable"] or attempt == retries:
            return result

        # המתנה לפני ניסיון נוסף
        delay = 0.5 * (2 ** attempt)
        jitter = random.uniform(0, 0.2)
        time.sleep(delay + jitter)