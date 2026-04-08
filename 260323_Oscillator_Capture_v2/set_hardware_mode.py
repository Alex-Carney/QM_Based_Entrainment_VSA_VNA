from hardware import HardwareController, MeasurementMode

# ══════════════════════════════════════════════════════════════════════
# PICK YOUR MODE — uncomment one line, then run the script.
# Hardware stays configured until you press Enter to shut down.
# ══════════════════════════════════════════════════════════════════════
MODE = MeasurementMode.DRIVE_PINK
# MODE = MeasurementMode.DRIVE_BLUE
# MODE = MeasurementMode.BOTH_FREE_RUNNING

# ══════════════════════════════════════════════════════════════════════
# Apply and hold
# ══════════════════════════════════════════════════════════════════════
# NOTE: configure() only sets the drive switch and both LDAs. It does NOT
# touch phase shifters or the current source. If you need specific phase
# or current settings, import PinkHardwareSetpoints / BlueHardwareSetpoints
# and call controller.apply_pink_setpoints(...) /
# controller.apply_blue_setpoints(...) explicitly after configure().
controller = HardwareController()
controller.configure(MODE)

print("\nHardware is configured. Check your spectrum analyzer.")
print("Press Enter to shut down and release hardware...")
input()

controller.close()
print("Hardware released.")
