# functions.py
import win32print
import sys
import os
import configparser
from PyQt5.QtWidgets import QMessageBox
import csv
import time
from datetime import datetime

# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------
def resource_path(filename: str) -> str:
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, filename)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)

def exe_dir_path(filename: str) -> str:
    if getattr(sys, "frozen", False):
        return os.path.join(os.path.dirname(sys.executable), filename)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)

INI_FILE = exe_dir_path("settings.ini")
DATA_DIR = exe_dir_path("data")
MAIN_CSV = os.path.join(DATA_DIR, "main.csv")

# Header order intentionally matches the tableWidget columns 1:1
# (ASM Code, SO Number, Panel/Qty, Pieces, Model, First barcode,
# Last barcode, Date Printed, Printed By, Remarks). "Customer" is kept as
# an extra column (not shown in the table) so records can still be routed
# into per-customer CSVs ("the tab that is based on product selected").
CSV_HEADER = [
    "ASM Code", "SO Number", "Panel/Qty", "Pieces", "Customer", "Model",
    "First Barcode", "Last Barcode", "Date Printed", "Printed By", "Remarks",
]

_cfg = configparser.ConfigParser()
_cfg.optionxform = str  # keep option names case-sensitive / as written

if not _cfg.read(INI_FILE):
    print(f"[WARNING] settings.ini not found at {INI_FILE}. Using built-in defaults.")


def save_ini() -> None:
    with open(INI_FILE, "w", encoding="utf-8") as f:
        _cfg.write(f)

def reload_config() -> bool:
    """
    Re-reads settings.ini fresh from disk so edits made to it while the exe
    is running (e.g. tweaking the ZPL barcode template) take effect
    immediately, without restarting the exe.
    """
    global _cfg
    fresh = configparser.ConfigParser()
    fresh.optionxform = str
    if not fresh.read(INI_FILE):
        print(f"[WARNING] settings.ini not found at {INI_FILE} during reload.")
        return False
    _cfg = fresh
    return True

# --------------------------------------------------------------------------
# CSV helpers
# --------------------------------------------------------------------------
def ensure_csv_files() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(MAIN_CSV):
        with open(MAIN_CSV, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(CSV_HEADER)


def customer_csv_path(customer: str) -> str:
    safe = "".join(c if c.isalnum() else "_" for c in customer).strip("_")
    return os.path.join(DATA_DIR, f"{safe}.csv")

def ensure_customer_csv(customer: str) -> str:
    os.makedirs(DATA_DIR, exist_ok=True)
    path = customer_csv_path(customer)
    if not os.path.exists(path):
        with open(path, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(CSV_HEADER)
    return path

max_entries = 2
retry_delay = 5
def append_row(path: str, row: list) -> None:
    for attempt in range(max_entries):
        try:
            with open(path, "a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(row)
            return
        except PermissionError:
            print(f"attempt {attempt + 1}/{max_entries}cannot write to {path}")

            if attempt < max_entries - 1:
                QMessageBox.warning(None, "warning", "please close your file kasi hindi maka update ngani")
                print(f"please close the file, retrying in {retry_delay}")
                time.sleep(retry_delay)
            else:
                print("failed to saved data")

        except Exception as e:
            print(f"unexpected error occured{e}")
            continue

# --------------------------------------------------------------------------
# Barcode logic
#   K1 + model_code_name(3) + year(last digit, 1) + julian_day(3) + incr(4)
#   Example: K1 VVJ 6 054 0001  ->  K1VVJ6054000
#
#   The 3-char model_code itself is Customer Code (2 chars) + Model Code
#   (1 char), as stored in smt.panel_coding. So the full breakdown of a
#   barcode is:
#     "K1"(2) + Customer Code(2) + Model Code(1) + year(1) + jday(3) + incr(4)
# --------------------------------------------------------------------------
BARCODE_LEN = 13  # "K1"(2) + code(3) + year(1) + jday(3) + incr(4)

def make_barcode(
    model_code: str, year_digit: str, jday_str: str, incr: int, prefix: str = "K1"
) -> str:
    if prefix not in ("K1", "K2", "KR"):
        raise ValueError("Barcode prefix must be K1, K2, or KR.")
    return f"{prefix}{model_code}{year_digit}{jday_str}{incr:04d}"

def parse_barcode(barcode: str):
    """
    Splits a full BARCODE_LEN-char barcode into its parts. Returns None if
    it doesn't look like a valid barcode (wrong length / doesn't start
    with "K1").

    Returned dict:
      customer_code   - 2-char Customer Code (e.g. "DP")
      model_code_char - 1-char Model Code (e.g. "M")
      combined_code   - the 3-char code as stored/looked-up in
                         smt.panel_coding (customer_code + model_code_char)
      year_digit      - 1-char year digit
      jday            - 3-char julian day string
      incr            - int running counter (0001 -> 1)
      barcode         - the normalized (upper, stripped) input barcode
    """
    bc = (barcode or "").strip().upper()
    if len(bc) != BARCODE_LEN or bc[:2] not in ("K1", "K2", "KR"):
        return None
    incr_str = bc[9:13]
    if not incr_str.isdigit():
        return None
    return {
        "prefix": bc[:2],
        "customer_code": bc[2:4],
        "model_code_char": bc[4:5],
        "combined_code": bc[2:5],
        "year_digit": bc[5:6],
        "jday": bc[6:9],
        "incr": int(incr_str),
        "barcode": bc,
    }

def compute_next_increment(year_digit: str, jday_str: str) -> int:
    """
    The running counter is GLOBAL for the day (shared across every
    product/model printed that day) and must never restart at 0 just
    because the user switches customer or model. It only resets when the
    julian day (i.e. the date component of the barcode) changes.
    """
    ensure_csv_files()
    max_incr = 0
    with open(MAIN_CSV, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            for col in ("First Barcode", "Last Barcode"):
                bc = (row.get(col) or "").strip()
                if len(bc) != BARCODE_LEN or bc[:2] not in ("K1", "K2", "KR"):
                    continue
                bc_year = bc[5:6]
                bc_jday = bc[6:9]
                bc_incr = bc[9:13]
                if bc_year == year_digit and bc_jday == jday_str:
                    try:
                        max_incr = max(max_incr, int(bc_incr))
                    except ValueError:
                        pass
    return max_incr + 1

def generate_barcodes(
    model_code: str, qty: int, start_override: int = None, prefix: str = "K1"
):
    now = datetime.now()
    year_digit = str(now.year)[-1]
    jday_str = f"{now.timetuple().tm_yday:03d}"
    start = start_override if start_override is not None else compute_next_increment(year_digit, jday_str)
    barcodes = [
        make_barcode(model_code, year_digit, jday_str, start + i, prefix=prefix)
        for i in range(qty)
    ]
    return barcodes, now

# ─────────────────────────────────────────────
# PRINTER
# ─────────────────────────────────────────────

def load_zpl(path: str) -> str:
    if not os.path.exists(path):
        raise FileNotFoundError(f"ZPL file not found: {path}")
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()
    
def printer_exists(name: str) -> bool:
    printers = win32print.EnumPrinters(
        win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    )
    return name in {p[2] for p in printers}

def send_to_printer(zpl: str, printer_name: str) -> None:
    hp = win32print.OpenPrinter(printer_name)
    try:
        win32print.StartDocPrinter(hp, 1, ("ZPL Label", None, "RAW"))
        win32print.StartPagePrinter(hp)
        win32print.WritePrinter(hp, zpl.encode("utf-8"))
        win32print.EndPagePrinter(hp)
        win32print.EndDocPrinter(hp)
    finally:
        win32print.ClosePrinter(hp)
        
# --------------------------------------------------------------------------
# ZPL barcode printing (qty-driven)
# --------------------------------------------------------------------------

def get_zpl_template() -> str:
    reload_config()
    """Reads the [BARCODE_ZPL_CODE] barcode template from settings.ini."""
    template = _cfg.get("BARCODE_ZPL_CODE", "barcode", fallback=None)
    if not template:
        raise ValueError("No [BARCODE_ZPL_CODE] 'barcode' entry found in settings.ini.")
    return template.strip()

def build_zpl_for_barcode(barcode: str) -> str:
    """Fills the {make_barcode} placeholder in the ZPL template with a real barcode value."""
    return get_zpl_template().replace("{make_barcode}", barcode)

def get_configured_printer_name() -> str:
    printer_name = _cfg.get("PRINTER", "printer_name", fallback=None)
    if not printer_name:
        raise ValueError("No [PRINTER] printer_name configured in settings.ini.")
    return printer_name

def print_barcodes(barcodes: list, printer_name: str = None, copies: int=1) -> None:
    """
    Sends ONE ZPL label per barcode in `barcodes` to the printer.
    Since `barcodes` comes from generate_barcodes(model_code, qty),
    the number of labels printed always equals qty_spinBox's value —
    e.g. qty=10 -> 10 labels, each with its own incrementing barcode.
    """
    printer_name = printer_name or get_configured_printer_name()

    if not printer_exists(printer_name):
        raise RuntimeError(f"Printer '{printer_name}' not found.")

    for barcode in barcodes:
        zpl = build_zpl_for_barcode(barcode)
        for i in range(copies):
            send_to_printer(zpl, printer_name)

def today_year_jday():
    now = datetime.now()
    return str(now.year)[-1], f"{now.timetuple().tm_yday:03d}"

def get_used_increment_ranges(year_digit: str, jday_str: str):
    """
    Returns [(start_incr, end_incr), ...] inclusive ranges already printed
    today (same year_digit/jday_str), derived from each row's First/Last
    Barcode pair in MAIN_CSV.
    """
    ensure_csv_files()
    ranges = []
    with open(MAIN_CSV, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            first = (row.get("First Barcode") or "").strip()
            last = (row.get("Last Barcode") or "").strip()
            if len(first) != BARCODE_LEN or len(last) != BARCODE_LEN:
                continue
            if first[:2] not in ("K1", "K2", "KR") or last[:2] not in ("K1", "K2", "KR"):
                continue
            if first[5:6] != year_digit or first[6:9] != jday_str:
                continue
            try:
                start_incr = int(first[9:13])
                end_incr = int(last[9:13])
            except ValueError:
                continue
            if end_incr < start_incr:
                start_incr, end_incr = end_incr, start_incr
            ranges.append((start_incr, end_incr))
    return ranges


def find_increment_conflicts(start: int, qty: int, ranges) -> list:
    """Returns the sorted increment numbers in [start, start+qty-1] that
    overlap an already-used range. Empty list = no conflicts."""
    wanted = set(range(start, start + qty))
    conflicts = set()
    for r_start, r_end in ranges:
        conflicts |= wanted & set(range(r_start, r_end + 1))
    return sorted(conflicts)