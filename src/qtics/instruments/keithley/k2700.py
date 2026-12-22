"""
Controller of the Keithley 2700 Multimeter/Switch System.

.. module:: k2700.py

Commands from the Model 2700 User's Manual, 2700-900-01 rev. K (2016).
"""

import math
import re
from typing import Dict, Iterable, List, Optional, Tuple, Union

from qtics.instruments.base import SCPIInstrument
from qtics.instruments.utils import to_bool
from qtics.transport import GPIBTransport, Transport

#: Reading returned for an overflow or an invalid measurement.
OVERFLOW = 9.9e37

#: Measurement functions, as accepted by :attr:`Keithley2700.function`.
FUNCTIONS = (
    "VOLT",
    "VOLT:AC",
    "CURR",
    "CURR:AC",
    "RES",
    "FRES",
    "TEMP",
    "FREQ",
    "PER",
    "CONT",
)

# Functions lacking a setting (SENSe tables, manual sections 3-4), others have it
_UNSUPPORTED = {
    "RANG": ("TEMP", "FREQ", "PER", "CONT"),
    "NPLC": ("FREQ", "PER", "CONT"),
    "DIG": ("CONT",),
    "AVER": ("FREQ", "PER", "CONT"),
}

_NUMBER = re.compile(r"\s*([-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?)")


def _bool_cmd(value: bool) -> str:
    return "ON" if value else "OFF"


class Keithley2700(SCPIInstrument):
    """Keithley Model 2700 Multimeter/Switch System by Keithley Instruments.

    The transport is a :class:`~qtics.transport.gpib.GPIBTransport`: pass the GPIB
    primary address (factory default 16), a "GPIBn::m::INSTR" string or a ready
    transport.

    Range, NPLC, digits and filter act on the present :attr:`function`, as on the
    front panel. Settings that the function lacks (e.g. range for TEMP) raise
    ValueError. Channels of the switching modules are numbered SCH, S being the
    slot (1 or 2) and CH the module channel, e.g. 219 is channel 19 of slot 2.
    Closing a channel opens the previous one. For 4-wire functions the paired
    channel closes too: on a 7700 channels 1-10 pair with 11-20, which then cannot
    be closed on their own.

    On connect the instrument is set for one reading per ``READ?``: ASCII bare
    readings, no scan, immediate trigger, one sample, continuous triggering off.
    These settings stay after disconnecting, so the front panel no longer updates
    by itself. :meth:`reset` (``*RST``) opens all the channels.
    """

    default_transport = GPIBTransport
    transport_defaults = {"delay": 0.05}

    #: Factory-default GPIB address.
    DEFAULT_ADDRESS: int = 16

    def __init__(
        self,
        transport: Union[Transport, str, int] = DEFAULT_ADDRESS,
        name: str = "Keithley2700",
        **transport_kwargs,
    ):
        """Initialize."""
        if isinstance(transport, int):
            transport = str(transport)
        super().__init__(transport, name, **transport_kwargs)

    def _after_connect(self):
        """Clear the status and set one bare ASCII reading per READ?."""
        self.clear()
        for cmd in (
            "FORM:DATA ASC",
            "FORM:ELEM READ",
            "ROUT:SCAN:LSEL NONE",
            "TRIG:SOUR IMM",
            "TRIG:COUN 1",
            "SAMP:COUN 1",
            "INIT:CONT OFF",
        ):
            self.write(cmd)

    # ------------------------------------------------------------------
    # Measurement
    # ------------------------------------------------------------------

    @property
    def function(self) -> str:
        """Measurement function, one of :data:`FUNCTIONS`."""
        answer = self.query("FUNC?").strip().strip("\"'")
        return answer[: -len(":DC")] if answer.endswith(":DC") else answer

    @function.setter
    def function(self, value: str):
        if value in ("VOLT:DC", "CURR:DC"):
            value = value[: -len(":DC")]
        self.validate_opt(value, FUNCTIONS)
        self.write(f"FUNC '{value}'")

    @staticmethod
    def parse_reading(answer: str) -> float:
        """Value of a reading, ignoring units and other data elements."""
        match = _NUMBER.match(answer.split(",")[0])
        if match is None:
            raise ValueError(f"Cannot parse the reading {answer!r}")
        return float(match.group(1))

    @staticmethod
    def is_overflow(value: float) -> bool:
        """Whether ``value`` is an overflow or invalid reading (+9.9E37 or NaN)."""
        return math.isnan(value) or abs(value) >= OVERFLOW / 10

    def measure(self, channel: Optional[int] = None) -> float:
        """Trigger and return one reading, closing ``channel`` first if given.

        The channel is not closed again if it is already. Overflows return
        :data:`OVERFLOW`, see :meth:`is_overflow`. A reading lasts about
        NPLC/line frequency times the filter count: the transport timeout must be
        longer.
        """
        if channel is not None and self.channel != channel:
            self.channel = channel
        return self.parse_reading(self.query("READ?"))

    def scan(self, channels: Iterable[int]) -> Dict[int, float]:
        """Close each channel in turn and return its reading."""
        return {ch: self.measure(ch) for ch in channels}

    # ------------------------------------------------------------------
    # Channels
    # ------------------------------------------------------------------

    @staticmethod
    def validate_channel(channel: int) -> int:
        """Check that ``channel`` is a valid SCH number and return it."""
        if isinstance(channel, bool) or int(channel) != channel:
            raise ValueError(f"Invalid channel {channel}: it must be an integer.")
        slot, module_channel = divmod(int(channel), 100)
        if slot not in (1, 2) or module_channel == 0:
            raise ValueError(
                f"Invalid channel {channel}: use SCH, slot 1 or 2 and channel 01-99."
            )
        return int(channel)

    @property
    def channel(self) -> Optional[int]:
        """Closed measurement channel, None if all are open.

        Setting None opens all the channels.
        """
        numbers = re.findall(r"\d+", self.query("ROUT:CLOS?"))
        return int(numbers[0]) if numbers else None

    @channel.setter
    def channel(self, value: Optional[int]):
        if value is None:
            self.open_all()
        else:
            self.write(f"ROUT:CLOS (@{self.validate_channel(value)})")

    def open_all(self):
        """Open all the channels of the switching modules."""
        self.write("ROUT:OPEN:ALL")

    # ------------------------------------------------------------------
    # Settings of the present function
    # ------------------------------------------------------------------

    def _root(self, setting: str) -> str:
        """Command root of the present function, checking it has ``setting``."""
        function = self.function
        if function in _UNSUPPORTED[setting]:
            raise ValueError(f"The {function} function has no {setting} setting.")
        return function

    @property
    def range(self) -> float:
        """Measurement range, in the units of the function (e.g. Ohm, V).

        Setting it turns auto range off.
        """
        return float(self.query(f"{self._root('RANG')}:RANG?"))

    @range.setter
    def range(self, value: float):
        self.write(f"{self._root('RANG')}:RANG {float(value)}")

    @property
    def auto_range(self) -> bool:
        """Whether auto range is on."""
        return to_bool(self.query(f"{self._root('RANG')}:RANG:AUTO?"))

    @auto_range.setter
    def auto_range(self, value: bool):
        self.write(f"{self._root('RANG')}:RANG:AUTO {_bool_cmd(value)}")

    @property
    def nplc(self) -> float:
        """Integration time in power line cycles, 0.01 to the line frequency."""
        return float(self.query(f"{self._root('NPLC')}:NPLC?"))

    @nplc.setter
    def nplc(self, value: float):
        root = self._root("NPLC")
        value = self.validate_range(value, 0.01, self.line_frequency)
        self.write(f"{root}:NPLC {value}")

    @property
    def digits(self) -> int:
        """Display resolution, 4 to 7 (i.e. 3½ to 6½ digits)."""
        return int(float(self.query(f"{self._root('DIG')}:DIG?")))

    @digits.setter
    def digits(self, value: int):
        self.write(f"{self._root('DIG')}:DIG {self.validate_range(int(value), 4, 7)}")

    @property
    def averaging(self) -> bool:
        """Whether the digital filter is on."""
        return to_bool(self.query(f"{self._root('AVER')}:AVER:STAT?"))

    @averaging.setter
    def averaging(self, value: bool):
        self.write(f"{self._root('AVER')}:AVER:STAT {_bool_cmd(value)}")

    @property
    def averaging_count(self) -> int:
        """Number of readings averaged by the filter, 1 to 100."""
        return int(float(self.query(f"{self._root('AVER')}:AVER:COUN?")))

    @averaging_count.setter
    def averaging_count(self, value: int):
        value = self.validate_range(int(value), 1, 100)
        self.write(f"{self._root('AVER')}:AVER:COUN {value}")

    @property
    def averaging_type(self) -> str:
        """Filter type: "MOV" (moving) or "REP" (repeating)."""
        return self.query(f"{self._root('AVER')}:AVER:TCON?").strip()[:3].upper()

    @averaging_type.setter
    def averaging_type(self, value: str):
        self.validate_opt(value, ("MOV", "REP"))
        self.write(f"{self._root('AVER')}:AVER:TCON {value}")

    @property
    def offset_compensation(self) -> bool:
        """Offset-compensated ohms (4-wire, 100 Ohm to 10 kOhm ranges)."""
        return to_bool(self.query("FRES:OCOM?"))

    @offset_compensation.setter
    def offset_compensation(self, value: bool):
        self.write(f"FRES:OCOM {_bool_cmd(value)}")

    # ------------------------------------------------------------------
    # System
    # ------------------------------------------------------------------

    @property
    def autozero(self) -> bool:
        """Whether autozero is on (off is faster but drifts)."""
        return to_bool(self.query("SYST:AZER:STAT?"))

    @autozero.setter
    def autozero(self, value: bool):
        self.write(f"SYST:AZER:STAT {_bool_cmd(value)}")

    @property
    def display(self) -> bool:
        """Whether the front panel display is on (off is faster)."""
        return to_bool(self.query("DISP:ENAB?"))

    @display.setter
    def display(self, value: bool):
        self.write(f"DISP:ENAB {_bool_cmd(value)}")

    @property
    def beeper(self) -> bool:
        """Whether the beeper is on."""
        return to_bool(self.query("SYST:BEEP:STAT?"))

    @beeper.setter
    def beeper(self, value: bool):
        self.write(f"SYST:BEEP:STAT {_bool_cmd(value)}")

    @property
    def line_frequency(self) -> float:
        """Power line frequency in Hz."""
        return float(self.query("SYST:LFR?"))

    @property
    def front_inputs(self) -> bool:
        """Whether the INPUTS switch selects the front panel (the cards are unused)."""
        return to_bool(self.query("SYST:FRSW?"))

    @property
    def cards(self) -> List[str]:
        """Switching modules in slot 1 and 2 ("NONE" for an empty slot)."""
        return [card.strip() for card in self.query("*OPT?").split(",")]

    def get_errors(self) -> List[Tuple[int, str]]:
        """Read and empty the error queue (at most 10 errors, its size)."""
        errors = []
        for _ in range(10):
            code, _, message = self.query("SYST:ERR?").partition(",")
            if int(code) == 0:
                break
            errors.append((int(code), message.strip().strip('"')))
        return errors
