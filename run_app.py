from PyQt5 import QtWidgets
import sys
from auto_print import auto_print

if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)
    window = auto_print()
    window.show()
    sys.exit(app.exec_())