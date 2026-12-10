# reprint_dialog.py
"""
reprint_dialog.py
------------------
"Custom range" reprint window, opened by double-clicking the Reprint
button on the main dashboard (a single click still reprints the whole
last batch from memory, unchanged).

v1.0.0.6 -- dynamic input:
The operator types a starting and ending panel SN directly, e.g.
  start_panel_sn = K1DPM62330001
  end_panel_sn   = K1DPM62330030

This dialog no longer needs to be handed the in-memory list from the
last print job. Instead it decodes each barcode itself:
  "K1" + Customer Code(2) + Model Code(1) + year(1) + jday(3) + incr(4)

For each panel SN in the [start, end] range it:
  1. Looks up the Customer Code + Model Code against smt.panel_coding
     to resolve which Schema (customer) / Model this barcode belongs to
     (db_utils.get_schema_model_by_code).
  2. Reads that Schema/Model's Print Copy setting
     (db_utils.get_panel_coding -- already used elsewhere in the app).
  3. Checks whether the panel SN already exists in that Schema's panel
     table (db_utils.panel_sn_exists).
  4. Prints every barcode in the range either way.
  5. For any panel SN that did NOT already exist, records it into the
     designated Schema/Table via db_utils.insert_panel_rows -- the same
     helper auto_print.do_print() already uses.

NOTE: db_utils.get_schema_model_by_code() and db_utils.panel_sn_exists()
are NEW functions this feature needs; see db_utils_additions.py for a
draft implementation that still needs to be confirmed against the real
smt.panel_coding / "<model>_panel" table and column names before use.
"""

from PyQt5 import uic, QtWidgets
from PyQt5.QtWidgets import QMessageBox
from datetime import datetime

import db_utils
from functions import resource_path, parse_barcode, make_barcode, print_barcodes


class reprint_dialog(QtWidgets.QMainWindow):
    def __init__(self, operator="", shift="", po_num="", parent=None):
        super().__init__(parent)
        uic.loadUi(resource_path("reprint_dialog.ui"), self)

        self._operator = operator
        self._shift = shift
        self._po_num = (po_num or "").strip().upper()

        self.start_panel_sn.setFocus()
        self.reprint.clicked.connect(self._on_reprint_clicked)

    def _on_reprint_clicked(self):
        start_raw = self.start_panel_sn.text().strip().upper()
        end_raw = self.end_panel_sn.text().strip().upper()

        if not self._po_num:
            QMessageBox.warning(
                self,
                "Missing SO Number",
                "Enter the SO Number on the main dashboard before reprinting.",
            )
            return

        if not start_raw or not end_raw:
            QMessageBox.warning(self, "Missing info", "Enter both a starting and ending panel SN.")
            return

        start = parse_barcode(start_raw)
        end = parse_barcode(end_raw)
        if not start or not end:
            QMessageBox.critical(
                self, "Invalid panel SN",
                "Panel SNs must be full barcodes starting with 'K1', 'K2', or 'KR', "
                "e.g. K1DPM62330001 or KRDPM62330001.",
            )
            return

        if (start["prefix"] != end["prefix"]
            or start["combined_code"] != end["combined_code"]
                or start["year_digit"] != end["year_digit"]
                or start["jday"] != end["jday"]):
            QMessageBox.critical(
                self, "Mismatched range",
                "Starting and ending panel SN must be from the same customer/model code, "
                "year, and julian day (i.e. the same batch).",
            )
            return

        start_incr, end_incr = start["incr"], end["incr"]
        if start_incr > end_incr:
            start_incr, end_incr = end_incr, start_incr
        qty = end_incr - start_incr + 1
        if qty > 9999:
            QMessageBox.critical(self, "Range too large", "That range spans more than 9999 panels.")
            return

        # ---- resolve Schema/Model from the Customer Code + Model Code ----
        try:
            schema, model = db_utils.get_schema_model_by_code(
                start["customer_code"], start["model_code_char"]
            )
        except Exception as e:
            QMessageBox.critical(
                self, "DB Error",
                f"Could not resolve customer/model for code '{start['combined_code']}':\n{e}",
            )
            return
        if not schema or not model:
            QMessageBox.critical(
                self, "Unknown code",
                f"No Schema/Model found in smt.panel_coding for "
                f"Customer Code='{start['customer_code']}', Model Code='{start['model_code_char']}'.",
            )
            return

        # ---- Print Copy behavior for this schema/model ----
        try:
            panel_config = db_utils.get_panel_coding(schema, model) or {}
        except Exception as e:
            QMessageBox.critical(self, "DB Error", f"Could not load Print Copy setting for '{model}':\n{e}")
            return
        try:
            print_copies = int(panel_config.get("Print Copy") or 1)
        except (TypeError, ValueError):
            print_copies = 1

        barcodes = [
            make_barcode(
                start["combined_code"], start["year_digit"], start["jday"], i,
                prefix=start["prefix"],
            )
            for i in range(start_incr, end_incr + 1)
        ]

        try:
            recovery = db_utils.ensure_panel_rows_recorded(
                schema=schema,
                model=model,
                barcodes=barcodes,
                po_num=self._po_num,
                operator_en=self._operator,
                shift=self._shift,
                when=datetime.now(),
            )
        except Exception as e:
            QMessageBox.critical(
                self,
                "Database check failed",
                f"No labels were printed because the panel serials could not be verified "
                f"or recorded in '{schema}' / '{model}':\n{e}",
            )
            return
        missing = recovery["inserted"]
        po_num_updated = recovery["po_num_updated"]

        try:
            print_barcodes(barcodes, copies=print_copies)
        except Exception as e:
            QMessageBox.critical(
                self,
                "Reprint failed",
                f"The panel serials are recorded in the database, but printing failed:\n{e}",
            )
            return

        msg = f"Printed {barcodes[0]} - {barcodes[-1]} ({len(barcodes)} label{'s' if len(barcodes) != 1 else ''})."
        if missing:
            msg += f"\n{len(missing)} panel SN(s) were new and have been recorded to {schema} / {model}."
        else:
            msg += "\nAll panel SN(s) already existed -- reprinted only."
        if po_num_updated:
            msg += f"\nSO Number updated on {len(po_num_updated)} existing panel SN(s)."
        QMessageBox.information(self, "Reprint", msg)
        self.close()