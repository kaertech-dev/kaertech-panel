# db_utils.py
"""
Database access layer for SMT Auto Print.

Centralizes:
  - Connecting to MySQL using credentials from settings.ini [DB_CONFIG].
  - Loading active customers from projectsdb.projects.
  - Loading models (and their barcode model_code) for a customer from
    smt.smt_board, keyed by product_name.
  - Inserting printed panel serials into smt.smt_print_records.

All SQL lives in settings.ini under [QUERIES] so it can be changed
without touching code. See encrypt_db_password.py for how DB_PASSWORD
is stored (NOT bcrypt -- bcrypt can't be reversed to log in with, so we
use reversible Fernet encryption with a key kept in a separate file).

Needs: pymysql, cryptography   (pip install pymysql cryptography --break-system-packages)
"""

import os
import re
import sys
import configparser
from datetime import datetime

import pymysql
from cryptography.fernet import Fernet


# --------------------------------------------------------------------------
# Paths (mirrors the same convention used elsewhere in the app so this
# module works standalone regardless of which other module imports it)
# --------------------------------------------------------------------------
def exe_dir_path(filename: str) -> str:
    if getattr(sys, "frozen", False):
        return os.path.join(os.path.dirname(sys.executable), filename)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)


INI_FILE = exe_dir_path("settings.ini")
KEY_FILE = exe_dir_path("db_secret.key")

# interpolation=None is essential here: ConfigParser's default
# (Basic)Interpolation treats a bare "%" specially (it wants "%%" or
# "%(name)s"), so any query in [QUERIES] containing a plain "%s" MySQL
# placeholder would raise
#   InterpolationSyntaxError: '%' must be followed by '%' or '(', found: '%'
# the moment it's read. Turning interpolation off makes "%" just a
# character again, which is what SQL needs it to be.
_cfg = configparser.ConfigParser(interpolation=None)
_cfg.optionxform = str
if not _cfg.read(INI_FILE):
    print(f"[WARNING] settings.ini not found at {INI_FILE}. db_utils has no config.")


def reload_config() -> bool:
    """Re-reads settings.ini so edits to [QUERIES] / [DB_CONFIG] take effect
    immediately, without restarting the exe."""
    global _cfg
    fresh = configparser.ConfigParser(interpolation=None)
    fresh.optionxform = str
    if not fresh.read(INI_FILE):
        print(f"[WARNING] settings.ini not found at {INI_FILE} during reload.")
        return False
    _cfg = fresh
    return True


# --------------------------------------------------------------------------
# Credentials
# --------------------------------------------------------------------------
def _load_fernet() -> Fernet:
    try:
        with open(KEY_FILE, "rb") as f:
            key = f.read().strip()
    except FileNotFoundError:
        raise RuntimeError(
            f"Missing {KEY_FILE}. Run encrypt_db_password.py once to generate "
            "the key and store the encrypted DB password in settings.ini."
        )
    return Fernet(key)


def _get_db_password() -> str:
    enc = _cfg.get("DB_CONFIG", "DB_PASSWORD_ENC", fallback=None)
    if not enc:
        raise RuntimeError(
            "No [DB_CONFIG] DB_PASSWORD_ENC entry in settings.ini. "
            "Run encrypt_db_password.py to set it."
        )
    fernet = _load_fernet()
    return fernet.decrypt(enc.encode("utf-8")).decode("utf-8")


def _get_query(name: str) -> str:
    q = _cfg.get("QUERIES", name, fallback=None)
    if not q:
        raise RuntimeError(f"No [QUERIES] '{name}' entry configured in settings.ini.")
    return q.strip()


# --------------------------------------------------------------------------
# Connection
# --------------------------------------------------------------------------
def get_connection(database: str = None):
    reload_config()
    host = _cfg.get("DB_CONFIG", "DB_HOST", fallback=None)
    port = _cfg.getint("DB_CONFIG", "DB_PORT", fallback=3306)
    user = _cfg.get("DB_CONFIG", "DB_USER", fallback=None)
    if not host or not user:
        raise RuntimeError("Incomplete [DB_CONFIG] in settings.ini (need DB_HOST / DB_USER).")
    password = _get_db_password()
    return pymysql.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        database=database,
        connect_timeout=5,
        cursorclass=pymysql.cursors.DictCursor,
    )


# --------------------------------------------------------------------------
# Active customers
# --------------------------------------------------------------------------
def get_active_customers() -> list:
    """
    Returns schema names from projectsdb.projects where status='active'.
    Query text lives in settings.ini [QUERIES] active_customers, e.g.:
        SELECT schemadb FROM projectsdb.projects WHERE status = 'active'
    """
    query = _get_query("active_customers")
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(query)
            rows = cur.fetchall()
        return [row["schemadb"] for row in rows if row.get("schemadb")]
    finally:
        conn.close()


# --------------------------------------------------------------------------
# Models for a customer (from smt.panel_coding, keyed by schema)
# --------------------------------------------------------------------------
def get_models_for_customer(customer: str) -> list:
    """
    Returns the Model values in smt.panel_coding where
    Schema = `customer`. `customer` is whatever came out of
    projectsdb.projects.schemadb (get_active_customers).
    """
    query = _get_query("models_for_customer")
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(query, (customer,))
            rows = cur.fetchall()
    finally:
        conn.close()

    return [row["Model"] for row in rows if row.get("Model")]


# --------------------------------------------------------------------------
# Recording a print job into <schema>.<model>_panel
# --------------------------------------------------------------------------
def get_model_code(customer: str, model: str):
    """
    Builds the barcode prefix for `model` under `customer` from
    smt.panel_coding. This returns the 3-character string that follows
    "K1" in the panel barcode: Customer Code + Model Code.
    """
    query = _get_query("model_code_lookup")
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(query, (customer, model))
            row = cur.fetchone()
    finally:
        conn.close()

    if not row:
        return None

    customer_code = (row.get("Customer Code") or "").strip()
    model_code = (row.get("Model Code") or "").strip()
    if not customer_code or not model_code:
        return None

    prefix = f"{customer_code}{model_code}"
    if len(prefix) != 3:
        raise ValueError(
            f"Expected a 3-character barcode prefix from panel_coding, got '{prefix}' "
            f"for customer='{customer}', model='{model}'."
        )
    return prefix


def get_panel_coding(customer: str, model: str) -> dict:
    query = _get_query("panel_coding")
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(query, (customer, model))
            return cur.fetchone() or {}
    finally:
        conn.close()


def derive_panel_table(table_name: str) -> str:
    table_name = (table_name or "").strip()
    if not table_name:
        raise ValueError("Missing table name from panel_coding row.")
    if table_name.endswith("_panel"):
        return table_name
    if table_name.endswith("_depanel"):
        return table_name[: -len("_depanel")] + "_panel"
    return f"{table_name}_panel"


def get_last_panel_series_num(product_schema: str, panel_table: str) -> int:
    query = _get_query("last_panel_series_num").format(table=panel_table)
    conn = get_connection(product_schema)
    try:
        with conn.cursor() as cur:
            cur.execute(query)
            row = cur.fetchone()
        max_num = row.get("max_series_num") if row else None
        return int(max_num) if max_num is not None else 0
    finally:
        conn.close()


# --------------------------------------------------------------------------
# Dynamic reprint support (v1.0.0.6): resolve Schema/Model from a
# barcode's Customer Code + Model Code, and check whether a given panel
# SN already has a row in that schema/model's <table>_panel table.
# --------------------------------------------------------------------------
def get_schema_model_by_code(customer_code: str, model_code: str):
    """
    Reverse lookup: given the 2-char Customer Code and 1-char Model Code
    decoded from a barcode (see functions.parse_barcode), returns
    (schema, model) from smt.panel_coding, or (None, None) if no row
    matches.

    Needs a [QUERIES] "schema_model_by_code" entry in settings.ini, e.g.:
        schema_model_by_code = SELECT `Schema`, `Model` FROM smt.panel_coding WHERE `Customer Code` = %s AND `Model Code` = %s LIMIT 1
    """
    query = _get_query("schema_model_by_code")
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(query, (customer_code, model_code))
            row = cur.fetchone()
    finally:
        conn.close()

    if not row:
        return None, None
    return row.get("Schema"), row.get("Model")


def panel_sn_exists(schema: str, model: str, barcode: str) -> bool:
    """
    Checks whether `barcode` already has a row in the schema-specific
    <table>_panel table for `model` -- the same table insert_panel_rows()
    writes into, and the same panel_sn column it inserts the barcode
    into. Reuses the existing "panel_already_processed" query (already
    in settings.ini [QUERIES]):
        panel_already_processed = SELECT 1 FROM `{table}` WHERE panel_sn = %s LIMIT 1
    """
    coding = get_panel_coding(schema, model)
    if not coding:
        raise RuntimeError(
            f"No panel_coding entry found for Schema='{schema}', Model='{model}'."
        )
    panel_table = derive_panel_table(coding.get("Table") or model)
    query = _get_query("panel_already_processed").format(table=panel_table)

    conn = get_connection(schema)
    try:
        with conn.cursor() as cur:
            cur.execute(query, (barcode,))
            row = cur.fetchone()
        return row is not None
    finally:
        conn.close()


def ensure_panel_rows_recorded(
    schema: str,
    model: str,
    barcodes: list,
    po_num: str,
    operator_en: str,
    shift: str,
    when: datetime = None,
) -> dict:
    """Record and verify every panel SN before a reprint job is sent."""
    if not barcodes:
        return {"inserted": [], "po_num_updated": []}
    po_num = (po_num or "").strip()
    if not po_num:
        raise ValueError("An SO Number is required to record reprint serials.")

    coding = get_panel_coding(schema, model)
    if not coding:
        raise RuntimeError(
            f"No panel_coding entry found for Schema='{schema}', Model='{model}'."
        )

    panel_table = derive_panel_table(coding.get("Table") or model)
    if not re.fullmatch(r"[A-Za-z0-9_]+", panel_table):
        raise RuntimeError(f"Invalid panel table name '{panel_table}'.")

    exists_sql = _get_query("panel_already_processed").format(table=panel_table)
    series_sql = _get_query("last_panel_series_num").format(table=panel_table)
    columns_sql = _get_query("panel_table_columns")
    update_po_sql = _get_query("update_blank_po_num").format(table=panel_table)
    panel_po_sql = _get_query("panel_po_num").format(table=panel_table)
    date_str = (when or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
    base_columns = [
        "panel_sn", "po_num", "operator_en", "shift", "date_time", "series_num"
    ]
    missing = []
    po_num_updated = []

    conn = get_connection(schema)
    try:
        with conn.cursor() as cur:
            cur.execute(columns_sql, (schema, panel_table))
            metadata = {row["COLUMN_NAME"]: row for row in cur.fetchall()}
            if not metadata:
                raise RuntimeError(f"Panel table '{schema}.{panel_table}' was not found.")

            insert_columns = list(base_columns)
            for optional_column in ("old_sn", "remarks"):
                if optional_column in metadata:
                    insert_columns.append(optional_column)

            unhandled_required = []
            for column, details in metadata.items():
                extra = (details.get("EXTRA") or "").lower()
                required = (
                    details.get("IS_NULLABLE") == "NO"
                    and details.get("COLUMN_DEFAULT") is None
                    and "auto_increment" not in extra
                    and "generated" not in extra
                )
                if required and column not in insert_columns:
                    unhandled_required.append(column)
            if unhandled_required:
                raise RuntimeError(
                    f"Panel table '{panel_table}' has required columns the reprint "
                    f"cannot populate: {', '.join(sorted(unhandled_required))}."
                )

            quoted_columns = ", ".join(f"`{column}`" for column in insert_columns)
            placeholders = ", ".join(["%s"] * len(insert_columns))
            insert_sql = (
                f"INSERT INTO `{panel_table}` ({quoted_columns}) "
                f"VALUES ({placeholders})"
            )

            cur.execute(series_sql)
            series_row = cur.fetchone()
            next_series_num = int(series_row["max_series_num"] or 0) + 1

            for barcode in barcodes:
                cur.execute(exists_sql, (barcode,))
                already_recorded = cur.fetchone() is not None
                if already_recorded:
                    cur.execute(update_po_sql, (po_num, barcode))
                    if cur.rowcount:
                        po_num_updated.append(barcode)
                    continue

                values = {
                    "panel_sn": barcode,
                    "po_num": po_num,
                    "operator_en": operator_en or "",
                    "shift": shift or "",
                    "date_time": date_str,
                    "series_num": next_series_num,
                    "old_sn": (
                        None
                        if metadata.get("old_sn", {}).get("IS_NULLABLE") == "YES"
                        else ""
                    ),
                    "remarks": "reprint recovery",
                }
                cur.execute(insert_sql, tuple(values[column] for column in insert_columns))
                next_series_num += 1
                missing.append(barcode)

            for barcode in barcodes:
                cur.execute(exists_sql, (barcode,))
                if cur.fetchone() is None:
                    raise RuntimeError(
                        f"Panel SN '{barcode}' could not be verified after database insert."
                    )
                cur.execute(panel_po_sql, (barcode,))
                panel_row = cur.fetchone()
                if panel_row is None or not (panel_row.get("po_num") or "").strip():
                    raise RuntimeError(
                        f"SO Number could not be verified for panel SN '{barcode}'."
                    )

        conn.commit()
        return {"inserted": missing, "po_num_updated": po_num_updated}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def insert_rework_panel_row(
    schema: str,
    model: str,
    new_panel_sn: str,
    old_panel_sn: str,
    po_num: str,
    operator_en: str,
    shift: str,
    remarks: str = "reworked",
    when: datetime = None,
) -> bool:
    """Ensure the scanned serial and its replacement are recorded atomically.

    Returns True when the scanned source serial had to be inserted.
    """
    coding = get_panel_coding(schema, model)
    if not coding:
        raise RuntimeError(
            f"No panel_coding entry found for Schema='{schema}', Model='{model}'."
        )

    panel_table = derive_panel_table(coding.get("Table") or model)
    exists_sql = _get_query("panel_already_processed").format(table=panel_table)
    series_sql = _get_query("last_panel_series_num").format(table=panel_table)
    insert_sql = _get_query("insert_rework_panel_record").format(table=panel_table)
    date_str = (when or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")

    conn = get_connection(schema)
    try:
        with conn.cursor() as cur:
            cur.execute(exists_sql, (old_panel_sn,))
            source_exists = cur.fetchone() is not None

            cur.execute(exists_sql, (new_panel_sn,))
            if cur.fetchone() is not None:
                raise RuntimeError(
                    f"Generated replacement panel SN '{new_panel_sn}' already exists."
                )

            cur.execute(series_sql)
            row = cur.fetchone()
            next_series_num = int(row["max_series_num"] or 0) + 1

            if not source_exists:
                cur.execute(
                    insert_sql,
                    (
                        old_panel_sn,
                        "",
                        po_num,
                        operator_en,
                        shift,
                        date_str,
                        next_series_num,
                        "rework source",
                    ),
                )
                next_series_num += 1

            cur.execute(
                insert_sql,
                (
                    new_panel_sn,
                    old_panel_sn,
                    po_num,
                    operator_en,
                    shift,
                    date_str,
                    next_series_num,
                    remarks,
                ),
            )

            for panel_sn in (old_panel_sn, new_panel_sn):
                cur.execute(exists_sql, (panel_sn,))
                if cur.fetchone() is None:
                    raise RuntimeError(
                        f"Panel SN '{panel_sn}' could not be verified after insert."
                    )
        conn.commit()
        return not source_exists
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def insert_panel_rows(schema: str, model: str, barcodes: list,
                       po_num: str, operator_en: str, shift: str,
                       when: datetime = None, remarks: str = "") -> None:
    """
    Inserts and verifies one row per panel barcode into the model's
    schema-specific <table>_panel table in a single transaction.
    """
    if not barcodes:
        return
    coding = get_panel_coding(schema, model)
    if not coding:
        raise RuntimeError(
            f"No panel_coding entry found for Schema='{schema}', Model='{model}'."
        )

    panel_table = derive_panel_table(coding.get("Table") or model)
    if not re.fullmatch(r"[A-Za-z0-9_]+", panel_table):
        raise RuntimeError(f"Invalid panel table name '{panel_table}'.")

    exists_sql = _get_query("panel_already_processed").format(table=panel_table)
    series_sql = _get_query("last_panel_series_num").format(table=panel_table)
    columns_sql = _get_query("panel_table_columns")
    when = when or datetime.now()
    date_str = when.strftime("%Y-%m-%d %H:%M:%S")
    base_columns = [
        "panel_sn", "po_num", "operator_en", "shift", "date_time", "series_num"
    ]

    conn = get_connection(schema)
    try:
        with conn.cursor() as cur:
            cur.execute(columns_sql, (schema, panel_table))
            metadata = {row["COLUMN_NAME"]: row for row in cur.fetchall()}
            if not metadata:
                raise RuntimeError(f"Panel table '{schema}.{panel_table}' was not found.")

            insert_columns = list(base_columns)
            for optional_column in ("old_sn", "remarks"):
                if optional_column in metadata:
                    insert_columns.append(optional_column)

            unhandled_required = []
            for column, details in metadata.items():
                extra = (details.get("EXTRA") or "").lower()
                required = (
                    details.get("IS_NULLABLE") == "NO"
                    and details.get("COLUMN_DEFAULT") is None
                    and "auto_increment" not in extra
                    and "generated" not in extra
                )
                if required and column not in insert_columns:
                    unhandled_required.append(column)
            if unhandled_required:
                raise RuntimeError(
                    f"Panel table '{panel_table}' has required columns the print "
                    f"cannot populate: {', '.join(sorted(unhandled_required))}."
                )

            quoted_columns = ", ".join(f"`{column}`" for column in insert_columns)
            placeholders = ", ".join(["%s"] * len(insert_columns))
            insert_sql = (
                f"INSERT INTO `{panel_table}` ({quoted_columns}) "
                f"VALUES ({placeholders})"
            )

            for barcode in barcodes:
                cur.execute(exists_sql, (barcode,))
                if cur.fetchone() is not None:
                    raise RuntimeError(
                        f"Panel SN '{barcode}' is already recorded; no labels were printed."
                    )

            cur.execute(series_sql)
            series_row = cur.fetchone()
            next_series_num = int(series_row["max_series_num"] or 0) + 1
            params = []
            for barcode in barcodes:
                values = {
                    "panel_sn": barcode,
                    "po_num": po_num,
                    "operator_en": operator_en or "",
                    "shift": shift or "",
                    "date_time": date_str,
                    "series_num": next_series_num,
                    "old_sn": (
                        None
                        if metadata.get("old_sn", {}).get("IS_NULLABLE") == "YES"
                        else ""
                    ),
                    "remarks": remarks or "",
                }
                params.append(tuple(values[column] for column in insert_columns))
                next_series_num += 1

            cur.executemany(insert_sql, params)

            for barcode in barcodes:
                cur.execute(exists_sql, (barcode,))
                if cur.fetchone() is None:
                    raise RuntimeError(
                        f"Panel SN '{barcode}' could not be verified after database insert."
                    )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()