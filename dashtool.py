import sys

from PyQt5.QtWidgets import (
    QApplication,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from hardware import HardwareController, MeasurementMode


# Tiny PyQt5 window with three buttons — one per MeasurementMode.
# Owns a single HardwareController for the window's lifetime.
# Closing the window releases hardware cleanly.
class HardwareDashTool(QWidget):

    def __init__(self) -> None:
        super().__init__()
        self.hardware_controller = HardwareController()
        self._build_ui()

    def _build_ui(self) -> None:
        self.setWindowTitle("Entrainment Dashtool")

        drive_pink_button = QPushButton("Drive Pink")
        drive_pink_button.clicked.connect(self._on_drive_pink)

        drive_blue_button = QPushButton("Drive Blue")
        drive_blue_button.clicked.connect(self._on_drive_blue)

        both_oscillators_button = QPushButton("Both Oscillators On")
        both_oscillators_button.clicked.connect(self._on_both_oscillators)

        layout = QVBoxLayout()
        layout.addWidget(drive_pink_button)
        layout.addWidget(drive_blue_button)
        layout.addWidget(both_oscillators_button)
        self.setLayout(layout)

    def _apply_mode(self, mode: MeasurementMode) -> None:
        try:
            self.hardware_controller.configure(mode)
        except Exception as configure_error:
            QMessageBox.critical(
                self,
                "Hardware configuration failed",
                f"{configure_error}",
            )

    def _on_drive_pink(self) -> None:
        self._apply_mode(MeasurementMode.DRIVE_PINK)

    def _on_drive_blue(self) -> None:
        self._apply_mode(MeasurementMode.DRIVE_BLUE)

    def _on_both_oscillators(self) -> None:
        self._apply_mode(MeasurementMode.BOTH_FREE_RUNNING)

    def closeEvent(self, event) -> None:
        try:
            self.hardware_controller.close()
        except Exception:
            pass
        event.accept()


def main() -> None:
    app = QApplication(sys.argv)
    try:
        window = HardwareDashTool()
    except Exception as startup_error:
        QMessageBox.critical(
            None,
            "Hardware initialization failed",
            f"Could not open hardware devices:\n{startup_error}",
        )
        sys.exit(1)
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
