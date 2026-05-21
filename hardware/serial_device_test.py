# Default path to the instrument driver DLLs.
import sys


DRIVERS_PATH = "S:\\\\fitzlab\\\\code\\\\QM_fitzlab\\\\instrument_drivers"

# Inject driver path early
if DRIVERS_PATH not in sys.path:
    sys.path.append(DRIVERS_PATH)

from dc205 import SRSDC205 as dc  # type: ignore
from CS580 import CS580  # type: ignore

# Voltage/current controllers
VOLTAGE_CONTROLLER_PORT_1 = "COM3"
VOLTAGE_CONTROLLER_PORT_2 = "COM6"


VOLTAGE_CONTROLLER_BAUDRATE = 115200
CURRENT_CONTROLLER_RESOURCE = "ASRL4::INSTR"

voltage_source_1 = dc.open_serial(VOLTAGE_CONTROLLER_PORT_1, VOLTAGE_CONTROLLER_BAUDRATE)
voltage_source_2 = dc.open_serial(VOLTAGE_CONTROLLER_PORT_2, VOLTAGE_CONTROLLER_BAUDRATE)
# voltage_source_3 = dc.open_serial(VOLTAGE_CONTROLLER_PORT_3, VOLTAGE_CONTROLLER_BAUDRATE)
current_source = CS580("cs", CURRENT_CONTROLLER_RESOURCE)

# Test that all 3 change voltage independently, and that the current source can set a current.
# voltage_source_1.channel[0].voltage = -5
# voltage_source_2.channel[0].voltage = -5
#voltage_source_3.channel[0].voltage = -5

current_source.current.set(15e-3)