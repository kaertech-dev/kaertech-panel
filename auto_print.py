# auto_print.py
"""
smt_auto_print.py
------------------
SMT Auto Print dashboard.

Implements:
  - Print button: generates incrementing barcodes (K1 + model code + year
    digit + julian day + 4-digit running counter, model code looked up
    from smt.smt_board.model_code by product_name + model_name), writes a
    record row to data/main.csv (the master log) and to
    data/<customer>.csv (the per-customer log), and inserts one row per
    barcode into smt.smt_print_records.
  - Customer dropdown: loaded from projectsdb.projects where
    status = 'active' (see get_active_customers).
  - Model dropdown: loaded per-customer from smt.smt_board.model_name
    where product_name = customer (see get_models_for_customer).
  - tableWidget viewer: reloaded from data/main.csv, aggregated per model.
  - Add Data flow: opens the authorized_person login window; on successful
    bcrypt-checked login the product-entry fields unlock. NOTE: this flow
    still writes to settings.ini [CUSTOMER]/[MODEL_CODE_NAME], which are
    no longer read anywhere -- see the heads-up in chat about updating it
    to write to smt.smt_board instead, if that's still wanted.
  - Reprint button (v1.0.0.5): 1 click reprints the last full print job
    (unchanged behavior). A 2nd click, within the OS double-click
    interval, opens reprint_dialog.ui so the operator can type a
    starting and ending panel SN and reprint just that sub-range of the
    last job.

Run:  python smt_auto_print.py
Needs: PyQt5, bcrypt, pymysql, cryptography
       (pip install PyQt5 bcrypt pymysql cryptography --break-system-packages)
"""

import sys
import csv
from authorized_person import authorized_person
from reprint_dialog import reprint_dialog
from PyQt5 import uic, QtWidgets, QtGui
from PyQt5.QtCore import QDateTime, QTimer, Qt
from PyQt5.QtWidgets import QMessageBox
from db_utils import (
    get_active_customers, get_models_for_customer, get_model_code, get_panel_coding,
    insert_panel_rows, insert_rework_panel_row,
)
from functions import (
    ensure_csv_files, resource_path, reload_config, get_configured_printer_name,
    printer_exists, build_zpl_for_barcode, send_to_printer, _cfg, generate_barcodes,
    print_barcodes, append_row, MAIN_CSV, ensure_customer_csv,
    today_year_jday, get_used_increment_ranges, find_increment_conflicts,
)

# --------------------------------------------------------------------------
# Main dashboard window
# --------------------------------------------------------------------------
class auto_print(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        uic.loadUi(resource_path("smt_scanning_dashboard.ui"), self)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.set_datetime)
        self.timer.start(1000)
        self.set_datetime()

        self._logged_in_employee = ""
        self._last_printed_row = None

        self.customer.setEnabled(False)
        self.model.setEnabled(False)
        self.qty_spinBox.setEnabled(False)
        self.qty_spinBox.setMinimum(0)
        self.print.setEnabled(False)
        self.reprint.setEnabled(False)
        self.add_data.setEnabled(False)
        self.test_print.setEnabled(False)
        self.asm_code.setEnabled(False)
        self.so_number.setEnabled(False)
        self.remarks.setEnabled(False)
        self.total_piecess.setEnabled(False)
        self.line_one.setEnabled(False)
        self.line_two.setEnabled(False)
        self.line_rework.setEnabled(False)
        self._panel_prefix = "K1"
        self._dentalmonitoring_rework_dialog = None
        self.num_start.setEnabled(False)
        self._num_start_locked = True
        self.lock_unlock_num_start.setPixmap(QtGui.QPixmap())  # clear placeholder image
        self.lock_unlock_num_start.setText("🔒")
        self.lock_unlock_num_start.setCursor(Qt.PointingHandCursor)
        self.lock_unlock_num_start.mousePressEvent = self._toggle_num_start_lock
        # self.reprint.hide()
        self.add_data.hide()
        self.employee_num.setFocus()
        self._last_printed_row = None
        self._print_copies = 1 #default print

        # ---- reprint button click-count state (1 click vs 2 clicks) ----
        self._reprint_click_count = 0
        self._reprint_click_timer = QTimer(self)
        self._reprint_click_timer.setSingleShot(True)
        self._reprint_click_timer.timeout.connect(self._reprint_single_click)
        self._reprint_dialog_window = None

        self.customer.currentTextChanged.connect(self.customer_list)
        self.model.currentTextChanged.connect(self._update_print_enabled)
        self.qty_spinBox.valueChanged.connect(self._update_print_enabled)
        self.total_piecess.returnPressed.connect(self.total_pieces)
        self.employee_num.returnPressed.connect(self.enter_pressed)
        self.print.clicked.connect(self.do_print)
        self.reprint.clicked.connect(self._on_reprint_clicked)
        self.add_data.clicked.connect(self.open_authorized_person)
        self.asm_code.returnPressed.connect(self.get_asm_code)
        self.so_number.returnPressed.connect(self.get_so_number)
        self.remarks.returnPressed.connect(self.get_remarks)
        self.test_print.clicked.connect(self.test_printing)
        self.line_one.clicked.connect(self._clicked_line_one_to_print)
        self.line_two.clicked.connect(self._clicked_line_two_to_print)
        self.line_rework.clicked.connect(self._clicked_rework_to_print)

        self.load_customer()
        ensure_csv_files()
        self.refresh_table()

    # ---- clock -----------------------------------------------------
    def set_datetime(self):
        now = QDateTime.currentDateTime()
        self.dateTimeEdit.setText(now.toString("yyyy-MM-dd hh:mm:ss AP"))
    # ---- number start lock -------------------------------------------
    def _toggle_num_start_lock(self, event=None):
        self._set_num_start_locked(not self._num_start_locked)

    def _set_num_start_locked(self, locked: bool):
        self._num_start_locked = locked
        self.num_start.setEnabled(not locked)
        self.lock_unlock_num_start.setText("🔒" if locked else "🔓")
        if locked:
            self.num_start.clear()
    # ---- shift login -------------------------------------------------
    def enter_pressed(self):
        employee = self.employee_num.text().strip().upper()
        if not employee:
            return

        self._logged_in_employee = employee
        self.customer.setEnabled(True)
        self.model.setEnabled(True)
        self.add_data.setEnabled(True)
        self.test_print.setEnabled(True)
        self.print.setEnabled(True)
        self.asm_code.setEnabled(True)
        self.so_number.setEnabled(True)
        self.remarks.setEnabled(True)
        self.qty_spinBox.setEnabled(True)
        self.total_piecess.setEnabled(True)
        self.reprint.setEnabled(True)
        self.line_one.setEnabled(True)
        self.line_two.setEnabled(True)
        self.line_rework.setEnabled(True)
        self.employee_num.setEnabled(False)
        self.shift.setEnabled(False)
        self.customer.setFocus()

    # ---- customer / model comboboxes --------------------------------
    def load_customer(self):
        """
        Customers now come from projectsdb.projects (status='active'),
        not settings.ini [CUSTOMER]. See get_active_customers.
        """
        reload_config()
        self.customer.blockSignals(True)
        self.customer.clear()
        try:
            customers = get_active_customers()
        except Exception as e:
            QMessageBox.critical(
                self, "DB Error",
                f"Could not load active customers from projectsdb:\n{e}",
            )
            customers = []
        self.customer.addItems(customers)
        self.customer.blockSignals(False)
        self.customer_list()

    def customer_list(self):
        """
        Models now come from smt.smt_board.model_name where
        product_name = customer. See get_models_for_customer.
        """
        customer = self.customer.currentText().strip()
        self.model.clear()
        if customer:
            try:
                models = get_models_for_customer(customer)
            except Exception as e:
                QMessageBox.critical(
                    self, "DB Error",
                    f"Could not load models for '{customer}':\n{e}",
                )
                models = []
            self.model.addItems(models)
        self.qty_spinBox.setEnabled(bool(self.model.count()))
        self._update_print_enabled()

    def get_asm_code(self):
        asm_code = self.asm_code.text().strip().upper()
        if asm_code:
            print(f"asm code entered: {asm_code}")

    def get_so_number(self):
        so_number = self.so_number.text().strip().upper()
        if so_number:
            print(f"so number entered: {so_number}")

    def get_remarks(self):
        remarks = self.remarks.text().strip()
        print(f"remarks entered: {remarks}")

    def test_printing(self):
        try:
            test_barcode = _cfg.get("TEST_PRINT", "make_barcode", fallback=None)
            if not test_barcode:
                QMessageBox.warning(self, "Missing test barcode",
                                     "No [TEST_PRINT] make_barcode configured in settings.ini.")
                return

            printer_name = get_configured_printer_name()
            if not printer_exists(printer_name):
                QMessageBox.critical(self, "Printer not found",
                                      f"'{printer_name}' isn't available. Check the printer connection/name.")
                return

            zpl = build_zpl_for_barcode(test_barcode)
            send_to_printer(zpl, printer_name)
            QMessageBox.information(self, "Test print sent",
                                     f"Sent test label {test_barcode} to '{printer_name}'.")
        except Exception as e:
            QMessageBox.critical(self, "Test print failed", str(e))
        
    def _clicked_line_one_to_print(self):
        self._panel_prefix = "K1"
        self._print_copies = 1
        print("line one selected: K1 prefix, 1 copy printing")
        self.line_one.setEnabled(False)
        self.line_two.setEnabled(True)
        self.line_rework.setEnabled(True)

    def _clicked_line_two_to_print(self):
        self._panel_prefix = "K2"
        self._print_copies = 2
        print("line two selected: K2 prefix, 2 copies printing")
        self.line_one.setEnabled(True)
        self.line_two.setEnabled(False)
        self.line_rework.setEnabled(True)

    def _clicked_rework_to_print(self):
        customer = self.customer.currentText().strip()
        normalized_customer = "".join(ch for ch in customer.casefold() if ch.isalnum())
        if normalized_customer == "dentalmonitoring":
            if not self.model.currentText().strip():
                QMessageBox.warning(self, "Missing model", "Select a DentalMonitoring model before scanning.")
                return
            self.open_dentalmonitoring_rework_dialog()
            return

        self._panel_prefix = "KR"
        self._print_copies = 2
        print("rework selected: KR prefix, 2 copies printing")
        self.line_one.setEnabled(True)
        self.line_two.setEnabled(True)
        self.line_rework.setEnabled(False)

    def open_dentalmonitoring_rework_dialog(self):
        current_dialog = self._dentalmonitoring_rework_dialog
        if current_dialog is not None and current_dialog.isVisible():
            current_dialog.raise_()
            current_dialog.activateWindow()
            current_dialog.scan_panel_sn.setFocus()
            return

        dialog = QtWidgets.QWidget(self, Qt.Window)
        uic.loadUi(resource_path("rework.ui"), dialog)
        dialog.setWindowTitle("DentalMonitoring Rework")
        dialog.scan_panel_sn.returnPressed.connect(
            lambda: self.process_dentalmonitoring_rework(dialog)
        )
        self._dentalmonitoring_rework_dialog = dialog
        dialog.show()
        dialog.scan_panel_sn.setFocus()

    def process_dentalmonitoring_rework(self, dialog):
        old_panel_sn = dialog.scan_panel_sn.text().strip().upper()
        customer = self.customer.currentText().strip()
        model = self.model.currentText().strip()
        so_number = self.so_number.text().strip().upper()
        shift = self.shift.currentText().strip().upper()
        operator = self._logged_in_employee or self.employee_num.text().strip().upper()

        if not old_panel_sn:
            QMessageBox.warning(self, "Missing panel SN", "Scan the old panel serial first.")
            return
        if not so_number:
            QMessageBox.warning(self, "Missing SO Number", "Enter a SO Number before processing rework.")
            return

        try:
            model_code = get_model_code(customer, model)
            if not model_code or len(model_code) != 3:
                raise RuntimeError(
                    f"A valid 3-character model code was not found for '{model}'."
                )

            barcodes, now = generate_barcodes(model_code, 1, prefix="KR")
            new_panel_sn = barcodes[0]
            panel_config = get_panel_coding(customer, model) or {}
            print_copies = int(panel_config.get("Print Copy") or self._print_copies)

            source_was_inserted = insert_rework_panel_row(
                schema=customer,
                model=model,
                new_panel_sn=new_panel_sn,
                old_panel_sn=old_panel_sn,
                po_num=so_number,
                operator_en=operator,
                shift=shift,
                remarks="reworked",
                when=now,
            )
        except Exception as exc:
            QMessageBox.critical(
                self,
                "Rework database check failed",
                f"No label was printed because the database records could not be verified:\n{exc}",
            )
            return

        try:
            print_barcodes(barcodes, copies=print_copies)
        except Exception as exc:
            QMessageBox.critical(
                self,
                "Rework print failed",
                f"Both panel serials are recorded in the database, but the label was not printed.\n"
                f"Replacement panel SN: {new_panel_sn}\n{exc}",
            )
            return

        date_str = now.strftime("%Y-%m-%d %I:%M:%S %p")
        row = [
            self.asm_code.text().strip().upper(), so_number, 1,
            self.total_piecess.text().strip().upper(), customer, model,
            new_panel_sn, new_panel_sn, date_str, operator, "reworked",
        ]
        ensure_csv_files()
        append_row(MAIN_CSV, row)
        append_row(ensure_customer_csv(customer), row)
        self._last_printed_row = row
        self._last_printed_barcodes = barcodes
        self._print_copies_used_last = print_copies
        self.reprint.setEnabled(True)
        self.refresh_table()
        dialog.scan_panel_sn.clear()
        QMessageBox.information(
            self,
            "Rework complete",
            f"Replacement label printed: {new_panel_sn}\n"
            f"Old panel SN recorded: {old_panel_sn}"
            f"{' (added to the database)' if source_was_inserted else ''}",
        )
        dialog.scan_panel_sn.setFocus()

    def _update_print_enabled(self):
        ready = bool(
            self.customer.currentText().strip()
            and self.model.currentText().strip()
            and self.qty_spinBox.value() > 0
        )
        # employee_num = self.employee_num.text().strip()
        # if employee_num is not None:
        self.print.setEnabled(ready)

    def total_pieces(self):
        total = self.total_pieces.text().strip()
        print(f"total pieces entered is: {total}")

    # ---- print / reprint --------------------------------------------
    def do_print(self):
        customer = self.customer.currentText().strip()
        model = self.model.currentText().strip()
        qty = self.qty_spinBox.value()
        pieces = self.total_piecess.text().strip().upper()
        asm_code = self.asm_code.text().strip().upper()
        so_number = self.so_number.text().strip().upper()
        remarks = self.remarks.text().strip()
        shift = self.shift.currentText().strip().upper()

        if not customer or not model:
            QMessageBox.warning(self, "Missing info", "Select a customer and model first.")
            return
        if not so_number:
            QMessageBox.warning(self, "Missing SO Number", "Enter a SO Number first.")
            return
        if qty <= 0:
            QMessageBox.warning(self, "Invalid quantity", "Quantity must be greater than 0.")
            return

        try:
            model_code = get_model_code(customer, model)
        except Exception as e:
            QMessageBox.critical(
                self, "DB Error",
                f"Could not look up the barcode prefix for '{model}':\n{e}",
            )
            return
        if not model_code:
            QMessageBox.critical(
                self, "Missing model code",
                f"No Customer Code / Model Code entry found in smt.panel_coding for "
                f"Schema='{customer}', Model='{model}'.\n"
                "Ask an authorized person to add it there.",
            )
            return
        if len(model_code) != 3:
            QMessageBox.critical(
                self, "Invalid barcode prefix",
                f"The barcode prefix from panel_coding must be 3 characters, "
                f"but got '{model_code}'. Please fix panel_coding for "
                f"Schema='{customer}', Model='{model}'.",
            )
            return

        num_start_text = self.num_start.text().strip()
        start_override = None
        if num_start_text:
            if not num_start_text.isdigit():
                QMessageBox.warning(self, "Invalid Number Start", "Number Start must be numeric.")
                return
            start_override = int(num_start_text)
            if not (1 <= start_override <= 9999):
                QMessageBox.warning(self, "Invalid Number Start",
                                     "Number Start must be between 1 and 9999 (4-digit counter).")
                return
            if start_override + qty - 1 > 9999:
                QMessageBox.warning(
                    self, "Invalid Number Start",
                    f"Starting at {start_override} for {qty} pcs would pass 9999. "
                    "Lower the quantity or the start number.",
                )
                return

            year_digit, jday_str = today_year_jday()
            used_ranges = get_used_increment_ranges(year_digit, jday_str)
            conflicts = find_increment_conflicts(start_override, qty, used_ranges)
            if conflicts:
                shown = ", ".join(f"{c:04d}" for c in conflicts[:10])
                more = " ..." if len(conflicts) > 10 else ""
                QMessageBox.critical(
                    self, "Number already used",
                    f"These increment numbers were already printed today: {shown}{more}\n"
                    "Pick a different Number Start.",
                )
                return

        barcodes, now = generate_barcodes(
            model_code, qty, start_override=start_override, prefix=self._panel_prefix
        )
        first_bc, last_bc = barcodes[0], barcodes[-1]
        date_str = now.strftime("%Y-%m-%d %I:%M:%S %p")
        printed_by = self._logged_in_employee or self.employee_num.text().strip().upper()

        panel_config = get_panel_coding(customer, model) or {}
        print_copies = int(panel_config.get("Print Copy") or self._print_copies)

        try:
            insert_panel_rows(
                schema=customer,
                model=model,
                barcodes=barcodes,
                po_num=so_number,
                operator_en=printed_by,
                shift=shift,
                when=now,
                remarks=remarks,
            )
        except Exception as e:
            QMessageBox.critical(
                self,
                "Database check failed",
                f"No labels were printed because the panel serials could not be "
                f"recorded and verified in the database:\n{e}",
            )
            return

        try:
            print_barcodes(barcodes, copies=print_copies)
        except Exception as e:
            QMessageBox.critical(
                self,
                "Print failed",
                f"The panel serials are recorded in the database, but printing failed:\n{e}",
            )
            return
        # Row order MUST match CSV_HEADER exactly:
        # ASM Code, SO Number, Panel/Qty, Pieces, Customer, Model,
        # First Barcode, Last Barcode, Date Printed, Printed By, Remarks
        row = [
            asm_code, so_number, qty, pieces, customer, model,
            first_bc, last_bc, date_str, printed_by, remarks,
        ]

        ensure_csv_files()
        append_row(MAIN_CSV, row)
        append_row(ensure_customer_csv(customer), row)

        self._last_printed_row = row
        self._last_printed_barcodes = barcodes
        self._print_copies_used_last = print_copies
        self.reprint.setEnabled(True)
        self._set_num_start_locked(True)
        self.reprint.setEnabled(True)
        self.refresh_table()

        QMessageBox.information(
            self, "Printed",
            f"Printed {qty} pcs for {model}.\nBarcodes {first_bc} - {last_bc}",
        )

    def do_reprint(self):
        if not self._last_printed_row or not getattr(self, '_last_printed_barcodes', None):
            QMessageBox.information(self, "Nothing to reprint", "No job has been printed this session yet.")
            return

        try:
            print_barcodes(self._last_printed_barcodes, copies=self._print_copies)
        except Exception as e:
            QMessageBox.critical(self, "Reprint failed", str(e))
            return

        first_bc, last_bc = self._last_printed_row[6], self._last_printed_row[7]
        QMessageBox.information(self, "Reprint", f"Reprinted {first_bc} - {last_bc}")

    # ---- reprint button: 1 click = reprint last job, 2 clicks = custom range ----
    def _on_reprint_clicked(self):
        """
        QPushButton.clicked fires on every release, so a double-click on
        it looks like two separate clicked signals. We delay the
        single-click action by the OS double-click interval; if a 2nd
        click lands before that timer fires, we cancel the single-click
        action and open the custom-range dialog instead.
        """
        self._reprint_click_count += 1
        if self._reprint_click_count == 1:
            interval = QtWidgets.QApplication.instance().doubleClickInterval()
            self._reprint_click_timer.start(interval)
        else:
            self._reprint_click_timer.stop()
            self._reprint_click_count = 0
            self._open_reprint_dialog()

    def _reprint_single_click(self):
        self._reprint_click_count = 0
        self.do_reprint()

    def _open_reprint_dialog(self):
        """
        v1.0.0.6: the custom-range dialog is now fully dynamic -- it
        decodes whatever panel SNs the operator types (Customer Code /
        Model Code / year / jday / counter) and resolves the
        Schema/Model/Print Copy itself, so it no longer needs the last
        in-memory print job. We still pass along who's logged in and the
        current shift, since those get written for any newly-recorded
        panel SN.
        """
        operator = self._logged_in_employee or self.employee_num.text().strip().upper()
        shift = self.shift.currentText().strip().upper()
        so_number = self.so_number.text().strip().upper()
        self._reprint_dialog_window = reprint_dialog(
            operator=operator,
            shift=shift,
            po_num=so_number,
            parent=self,
        )
        self._reprint_dialog_window.show()

    # ---- table viewer --------------------------------------------------
    def refresh_table(self):
        ensure_csv_files()
        agg = {}  # model -> aggregated dict, insertion order = first-seen order
        with open(MAIN_CSV, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                model = (row.get("Model") or "").strip()
                if not model:
                    continue
                # try:
                #     pieces = int(row.get("Pieces") or 0)
                # except ValueError:
                #     pieces = 0

                entry = agg.setdefault(model, {
                    "asm_code": row.get("ASM Code", "").upper(),
                    "so_number": row.get("SO Number", "").upper(),
                    "panel_qty": 0,
                    "pieces": row.get("Pieces", "").upper(),
                    "first": row.get("First Barcode", "").upper(),
                    "last": "", "date": "", "printed_by": "",
                    "remarks": row.get("Remarks", "").upper(),
                })
                entry["asm_code"] = row.get("ASM Code", "").upper() or entry["asm_code"]
                entry["so_number"] = row.get("SO Number", "").upper() or entry["so_number"]

                try:
                    panel_qty = int(row.get("Panel/Qty") or 0)
                except ValueError:
                    panel_qty = 0
                entry["panel_qty"] += panel_qty

                entry["pieces"] = row.get("Pieces", "").upper() or entry["pieces"]  # fixed casing
                entry["last"] = row.get("Last Barcode", "").upper()
                entry["date"] = row.get("Date Printed", "").upper()
                entry["printed_by"] = row.get("Printed By", "")
                entry["remarks"] = row.get("Remarks", "") or entry["remarks"]

        # self.tableWidget.setRowCount(len(agg))
        # Column order matches the .ui tableWidget columns exactly:
        # 0 ASM Code, 1 SO Number, 2 Panel/Qty, 3 Pieces, 4 Model,
        # 5 First barcode, 6 Last barcode, 7 Date Printed, 8 Printed By, 9 Remarks
        for r, (model, data) in enumerate(agg.items()):
            self.tableWidget.setItem(r, 0, QtWidgets.QTableWidgetItem(str(data["asm_code"])))
            self.tableWidget.setItem(r, 1, QtWidgets.QTableWidgetItem(str(data["so_number"])))
            self.tableWidget.setItem(r, 2, QtWidgets.QTableWidgetItem(str(data["panel_qty"])))
            self.tableWidget.setItem(r, 3, QtWidgets.QTableWidgetItem(str(data["pieces"])))
            self.tableWidget.setItem(r, 4, QtWidgets.QTableWidgetItem(model))
            self.tableWidget.setItem(r, 5, QtWidgets.QTableWidgetItem(data["first"]))
            self.tableWidget.setItem(r, 6, QtWidgets.QTableWidgetItem(data["last"]))
            self.tableWidget.setItem(r, 7, QtWidgets.QTableWidgetItem(data["date"]))
            self.tableWidget.setItem(r, 8, QtWidgets.QTableWidgetItem(data["printed_by"]))
            self.tableWidget.setItem(r, 9, QtWidgets.QTableWidgetItem(str(data["remarks"])))

    # ---- add data ------------------------------------------------------
    def open_authorized_person(self):
        self.dialog = authorized_person(on_success=self.load_customer)
        self.dialog.show()

if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)
    window = auto_print()
    window.show()
    sys.exit(app.exec_())