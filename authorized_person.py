# authorized_person.py
from PyQt5 import uic, QtWidgets
from PyQt5.QtWidgets import QMessageBox
from functions import resource_path, _cfg, save_ini
import bcrypt


# --------------------------------------------------------------------------
# Login + add-data window
# --------------------------------------------------------------------------
class authorized_person(QtWidgets.QMainWindow):
    def __init__(self, on_success=None):
        super().__init__()
        uic.loadUi(resource_path("authorized_person_login.ui"), self)
        self.on_success = on_success
        self._locked = False
        self._logged_in_as = ""

        self.password.setEchoMode(QtWidgets.QLineEdit.Password)
        self.widget_3.setEnabled(False)  # product-entry section stays disabled until login

        self.employee_num.returnPressed.connect(self.try_login)
        self.password.returnPressed.connect(self.try_login)
        self.submit_to_add_data.clicked.connect(self.submit_data)

        self.lock_toolButton.setCheckable(True)
        self.lock_toolButton.clicked.connect(self.toggle_lock)

    # ---- login ------------------------------------------------------
    def try_login(self):
        emp = self.employee_num.text().strip()
        pw = self.password.text()
        if not emp or not pw:
            return
        if self._authenticate(emp, pw):
            self._logged_in_as = emp
            self.widget_3.setEnabled(True)
            self.employee_num.setEnabled(False)
            self.password.setEnabled(False)
        else:
            QMessageBox.warning(self, "Login failed", "Invalid employee number or password.")
            self.password.clear()

    @staticmethod
    def _authenticate(emp: str, pw: str) -> bool:
        if not _cfg.has_section("AUTHORIZED_PERSON"):
            return False
        for key, value in _cfg.items("AUTHORIZED_PERSON"):
            if key.endswith("_username") and value.strip() == emp:
                pw_key = key[: -len("_username")] + "_password"
                stored_hash = _cfg.get("AUTHORIZED_PERSON", pw_key, fallback=None)
                if not stored_hash:
                    return False
                try:
                    return bcrypt.checkpw(pw.encode("utf-8"), stored_hash.encode("utf-8"))
                except ValueError:
                    # stored value wasn't a valid bcrypt hash (e.g. still plaintext)
                    return False
        return False

    # ---- lock toggle --------------------------------------------------
    def toggle_lock(self):
        self._locked = self.lock_toolButton.isChecked()
        self.lock_toolButton.setText("🔒" if self._locked else "🔓")

    # ---- submit add data ------------------------------------------------
    def submit_data(self):
        product = self.product_name.text().strip()
        model = self.model_name.text().strip()
        code = self.model_code_name.text().strip()

        if not product or not model or not code:
            QMessageBox.warning(self, "Missing info", "Fill in product name, model name, and model code name.")
            return

        if not _cfg.has_section("CUSTOMER"):
            _cfg.add_section("CUSTOMER")
        existing = _cfg.get("CUSTOMER", product, fallback=None)
        if existing:
            models = [m.strip() for m in existing.split(",") if m.strip()]
            if model not in models:
                models.append(model)
            _cfg.set("CUSTOMER", product, ", ".join(models))
        else:
            _cfg.set("CUSTOMER", product, model)

        if not _cfg.has_section("MODEL_CODE_NAME"):
            _cfg.add_section("MODEL_CODE_NAME")
        _cfg.set("MODEL_CODE_NAME", model, code)

        save_ini()
        QMessageBox.information(self, "Saved", f"Added model '{model}' ({code}) under '{product}'.")

        if self.on_success:
            self.on_success()

        # Lock toolButton: product_name persists while locked, other
        # fields always clear so the next model can be entered quickly.
        if not self._locked:
            self.product_name.clear()
        self.model_name.clear()
        self.model_code_name.clear()

