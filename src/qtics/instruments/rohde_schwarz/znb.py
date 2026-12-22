"""
Controller of the R&S ZNB Vector Network Analyzer.

.. module:: znb.py
.. moduleauthor:: Pietro Campana <p.campana1@campus.unimib.it>
"""

import re
import time
from typing import Dict, NamedTuple, Optional, Tuple

import numpy as np

from qtics import log
from qtics.instruments.base import SCPIInstrument
from qtics.instruments.types import VNA
from qtics.instruments.utils import query_binblock, to_bool
from qtics.transport import Transport

MEAS_TIME_FACTOR = 1.02


class PowerSpec(NamedTuple):
    """Specified test port output power of a ZNB model."""

    min_base: float
    """Minimum power (dBm) without the extended power range option."""
    min_extended: float
    """Minimum power (dBm) with the R&S ZNBxx-B22/-B24 extended power range option."""
    bands: Tuple[Tuple[float, float, float], ...]
    """(f_min [Hz], f_max [Hz], specified maximum power [dBm]) of each band."""


_ZNB8_BANDS = (
    (9e3, 100e6, 10.0),
    (100e6, 2.5e9, 13.0),
    (2.5e9, 7.5e9, 10.0),
    (7.5e9, 8.5e9, 8.0),
)
_ZNB26_BANDS = (
    (100e3, 300e3, 7.0),
    (300e3, 1e9, 10.0),
    (1e9, 10e9, 8.0),
    (10e9, 15e9, 6.0),
    (15e9, 20e9, 5.0),
    (20e9, 26.5e9, 0.0),
)

POWER_SPECS: Dict[str, PowerSpec] = {
    "ZNB4": PowerSpec(-55, -85, _ZNB8_BANDS[:2] + ((2.5e9, 4.5e9, 10.0),)),
    "ZNB8": PowerSpec(-55, -85, _ZNB8_BANDS),
    "ZNB20": PowerSpec(-30, -60, ((100e3, 10e9, 12.0), (10e9, 20e9, 10.0))),
    "ZNB26": PowerSpec(-30, -60, _ZNB26_BANDS),
    "ZNB43": PowerSpec(
        -30,
        -60,
        _ZNB26_BANDS[:-1]
        + ((20e9, 30e9, 0.0), (30e9, 40e9, -2.0), (40e9, 43.5e9, -3.0)),
    ),
}
"""Source power ranges from the R&S ZNB specifications (version 06.00, April 2022)."""

FALLBACK_POWER_RANGE = (-30.0, 10.0)
"""Power range (dBm) used when the model is unknown and the instrument cannot tell."""


class ZNB(VNA, SCPIInstrument):
    """R&S ZNB Vector Network Analyzer by Rohde & Schwarz."""

    def __init__(
        self,
        transport: Transport | str,
        name: str = "ZNB",
        max_points: int = 100001,
        channel: int = 1,
        model: Optional[str] = None,
        extended_power: Optional[bool] = None,
        **transport_kwargs,
    ):
        """Initialize instrument.

        Args:
            model: ZNB model ("ZNB4", "ZNB8", "ZNB20", "ZNB26", "ZNB43"), read from
                ``*IDN?`` if not given.
            extended_power: whether the extended power range option (B22/B24) is
                installed, read from ``*OPT?`` if not given.
        """
        super().__init__(transport, name, **transport_kwargs)
        self._max_points = max_points
        self._channel = channel
        self._active_trace = "Trc1"
        self._model = model.upper() if model else None
        self._extended_power = extended_power
        self._power_info: Optional[Tuple[Optional[PowerSpec], Tuple[float, float]]] = (
            None
        )

    def _after_connect(self):
        """Clear, reset and configure a standard measurement."""
        self._power_info = None
        self.clear()
        self.reset()
        self.setup()

    def setup(self, s_parameter="S21"):
        """Configure standard measurement."""
        # Create default trace if it doesn't exist
        self.write(
            f"CALCulate{self._channel}:PARameter:SDEFine '{self._active_trace}', '{s_parameter}'"
        )
        self.write(f"DISPlay:WINDow1:TRACe1:FEED '{self._active_trace}'")
        self.s_parameter = s_parameter
        self.activate_trace()
        self.hold()
        self.set(yformat="MLOG", ifbw=1000, smoothing=0, averages=1)
        self.data_format = "REAL,64"

    def set(self, **kwargs):
        """Set multiple parameters in the given order, but the power last.

        The allowed power depends on the sweep frequencies.
        """
        if "power" in kwargs:
            kwargs["power"] = kwargs.pop("power")
        super().set(**kwargs)

    def write_and_hold(self, cmd: str):
        """Write command and wait until it has been processed."""
        self.write(cmd)
        self.hold()

    def clear(self):
        """Clear the error queue and all status registers."""
        self.write_and_hold("*CLS")

    def hold(self):
        """Wait until all commands have been processed."""
        complete = self.query("*OPC?")
        if complete != "1":
            raise ValueError(
                f"Operation completed query returned value {complete} instead of 1."
            )

    def activate_trace(self):
        """Make active the selected trace."""
        self.write(f"CALCulate{self._channel}:PARameter:SELect '{self._active_trace}'")

    @property
    def f_start(self) -> float:
        """Minimum frequency."""
        return float(self.query(f"SENSe{self._channel}:FREQuency:STARt?"))

    @f_start.setter
    def f_start(self, f: float):
        self.write(f"SENSe{self._channel}:FREQuency:STARt {abs(f)}")

    @property
    def f_stop(self) -> float:
        """Maximum frequency."""
        return float(self.query(f"SENSe{self._channel}:FREQuency:STOP?"))

    @f_stop.setter
    def f_stop(self, f: float):
        self.write(f"SENSe{self._channel}:FREQuency:STOP {abs(f)}")

    @property
    def f_center(self) -> float:
        """Central frequency."""
        return (self.f_start + self.f_stop) / 2

    @f_center.setter
    def f_center(self, f: float):
        self.write(f"SENSe{self._channel}:FREQuency:CENTer {f}")

    @property
    def f_span(self) -> float:
        """Frequency span."""
        return self.f_stop - self.f_start

    @f_span.setter
    def f_span(self, f: float):
        """Frequency span."""
        center = self.f_center
        self.f_start = center - abs(f) / 2
        self.f_stop = center + abs(f) / 2

    @property
    def points(self) -> int:
        """Number of points in sweep."""
        return int(self.query(f"SENSe{self._channel}:SWEep:POINts?"))

    @points.setter
    def points(self, npoints):
        npoints = min(abs(npoints), self._max_points)
        self.write(f"SENSe{self._channel}:SWEep:POINts {npoints}")

    @property
    def sweep_time(self) -> float:
        """Time to complete a measurement sweep."""
        return float(self.query(f"SENSe{self._channel}:SWEep:TIME?"))

    @property
    def sweep_meas_time(self) -> float:
        """Time to complete a measurement sweep (same as sweep_time for R&S ZNB)."""
        return self.sweep_time

    @property
    def averages(self) -> int:
        """The number of sweep averages."""
        return int(self.query(f"SENSe{self._channel}:AVERage:COUNt?"))

    @averages.setter
    def averages(self, n_avg: int):
        n_avg = self.validate_range(n_avg, 1, 65536)
        self.write(f"SENSe{self._channel}:AVERage:COUNt {n_avg}")
        if n_avg > 1:
            self.write(f"SENSe{self._channel}:AVERage:STATe ON")
        else:
            self.write(f"SENSe{self._channel}:AVERage:STATe OFF")

    @property
    def continuous(self) -> bool:
        """Acquisition mode."""
        return to_bool(self.query(f"INITiate{self._channel}:CONTinuous?"))

    @continuous.setter
    def continuous(self, status: bool):
        self.write_and_hold(f"INITiate{self._channel}:CONTinuous {int(status)}")

    @property
    def data_format(self) -> str:
        """Get data format."""
        return self.query("FORMat:DATA?")

    @data_format.setter
    def data_format(self, form: str):
        self.validate_opt(form, ("REAL,32", "REAL,64", "ASC,0"))
        self.write("FORMat:DATA " + form)

    @property
    def s_parameter(self) -> str:
        """The current scattering matrix parameter."""
        return self.query(
            f"CALCulate{self._channel}:PARameter:MEASure? '{self._active_trace}'"
        ).strip("'")

    @s_parameter.setter
    def s_parameter(self, par="S21"):
        # Common S-parameters for ZNB
        valid_spars = (
            "S11",
            "S21",
            "S12",
            "S22",
            "S31",
            "S32",
            "S33",
            "S41",
            "S42",
            "S43",
            "S44",
            "Z-S11",
            "Z-S21",
            "Z-S12",
            "Z-S22",
            "Y-S11",
            "Y-S21",
            "Y-S12",
            "Y-S22",
        )
        if not any(par.upper().startswith(sp) for sp in valid_spars):
            log.warning(f"S-parameter {par} may not be supported. Continuing anyway.")
        self.write(
            f"CALCulate{self._channel}:PARameter:MEASure '{self._active_trace}', '{par}'"
        )

    @property
    def yformat(self) -> str:
        """Scale and format of data."""
        return self.query(f"CALCulate{self._channel}:FORMat?")

    @yformat.setter
    def yformat(self, data_format="MLOG"):
        valid_formats = (
            "MLOG",
            "MLIN",
            "REAL",
            "IMAG",
            "UPHase",
            "PHASe",
            "POLar",
            "SMITh",
            "SWR",
        )
        if data_format.upper() not in [fmt.upper() for fmt in valid_formats]:
            log.warning(
                f"Format {data_format} may not be supported. Continuing anyway."
            )
        self.write(f"CALCulate{self._channel}:FORMat {data_format}")

    @property
    def smoothing(self) -> int:
        """Number of points in smoothing window."""
        status = self.query(f"CALCulate{self._channel}:SMOothing:STATe?")
        if to_bool(status):
            aperture = int(self.query(f"CALCulate{self._channel}:SMOothing:APERture?"))
            return aperture
        return 0

    @smoothing.setter
    def smoothing(self, aperture: int):
        if aperture > 0:
            self.write(f"CALCulate{self._channel}:SMOothing:STATe ON")
            self.write(f"CALCulate{self._channel}:SMOothing:APERture {abs(aperture)}")
        else:
            self.write(f"CALCulate{self._channel}:SMOothing:STATe OFF")

    def clear_average(self):
        """Reset averaging."""
        self.write(f"SENSe{self._channel}:AVERage:CLEar")

    @property
    def ifbw(self) -> float:
        """IF bandwidth of the receiver."""
        return float(self.query(f"SENSe{self._channel}:BANDwidth:RESolution?"))

    @ifbw.setter
    def ifbw(self, bw: int):
        # R&S ZNB typically supports 1 Hz to 5 MHz
        bw = self.validate_range(bw, 1, 5_000_000)
        self.write(f"SENSe{self._channel}:BANDwidth:RESolution {bw}")

    @property
    def model(self) -> Optional[str]:
        """ZNB model, e.g. "ZNB20", read from ``*IDN?`` if not given."""
        if self._model is None:
            match = re.search(r"ZNB\d+", str(self.get_id()).upper())
            self._model = match.group(0) if match else None
        return self._model

    @property
    def extended_power(self) -> bool:
        """Whether the extended power range option (B22/B24) is installed."""
        if self._extended_power is None:
            options = str(self.query("*OPT?")).upper()
            self._extended_power = bool(re.search(r"B2[24]\b", options))
        return self._extended_power

    def _power_limits_info(self) -> Tuple[Optional[PowerSpec], Tuple[float, float]]:
        """Power spec of the model, or else the instrument (MIN, MAX) limits."""
        if self._power_info is None:
            spec = POWER_SPECS.get(self.model or "")
            limits = FALLBACK_POWER_RANGE
            if spec is None:
                log.warning(
                    f"Unknown ZNB model {self.model}, reading the power range "
                    "from the instrument."
                )
                cmd = f"SOURce{self._channel}:POWer:LEVel:IMMediate:AMPLitude?"
                try:
                    limits = (
                        float(self.query(f"{cmd} MIN")),
                        float(self.query(f"{cmd} MAX")),
                    )
                except (ValueError, OSError):
                    log.warning(
                        f"Power range not available, using {FALLBACK_POWER_RANGE} dBm."
                    )
            self._power_info = (spec, limits)
        return self._power_info

    def power_range(
        self, f_start: Optional[float] = None, f_stop: Optional[float] = None
    ) -> Tuple[float, float]:
        """Return the specified (minimum, maximum) source power in dBm.

        The maximum is the lowest one specified in the bands crossed by the sweep
        from ``f_start`` to ``f_stop`` (the current sweep limits if not given).
        """
        spec, limits = self._power_limits_info()
        if spec is None:
            return limits
        p_min = spec.min_extended if self.extended_power else spec.min_base
        f_lo = spec.bands[0][0]
        f_hi = spec.bands[-1][1]
        if f_start is None:
            f_start = self.f_start
        if f_stop is None:
            f_stop = self.f_stop
        f_start, f_stop = sorted(min(max(f, f_lo), f_hi) for f in (f_start, f_stop))
        p_max = min(
            p for f_min, f_max, p in spec.bands if f_min <= f_stop and f_start <= f_max
        )
        return p_min, p_max

    @property
    def power(self) -> float:
        """Output signal power in dBm, clipped to :meth:`power_range`."""
        return float(
            self.query(f"SOURce{self._channel}:POWer:LEVel:IMMediate:AMPLitude?")
        )

    @power.setter
    def power(self, pwd: float):
        # Set the frequencies first: the maximum depends on the sweep range
        pwd = self.validate_range(pwd, *self.power_range())
        self.write(
            f"SOURce{self._channel}:POWer:LEVel:IMMediate:AMPLitude {round(float(pwd), 1)}"
        )

    def autoscale(self, trace: int = 1):
        """Autoscale the given trace of window 1."""
        self.write(f"DISPlay:WINDow1:TRACe{trace}:Y:SCALe:AUTO ONCE")

    def read_freqs(self) -> np.ndarray:
        """Read frequencies."""
        return np.linspace(self.f_start, self.f_stop, self.points)

    def sweep(self):
        """Perform a sweep measurement considering averaging (continuous mode waits)."""
        if self.averages > 1:
            self.clear_average()

        self.autoscale()

        if self.continuous:
            meas_time = self.sweep_time * self.averages * MEAS_TIME_FACTOR
            time.sleep(meas_time)
        else:
            if self.averages > 1:
                for _ in range(self.averages):
                    self.write_and_hold(f"INITiate{self._channel}:IMMediate")
            else:
                self.write_and_hold(f"INITiate{self._channel}:IMMediate")

    def read_trace_data(self, yformat=None) -> np.ndarray:
        """Read unformatted IQ data (complex) or formatted trace data.

        The data of the last sweep is read, call :meth:`sweep` first.
        """
        if yformat is None:
            # Read complex S-parameter data
            self.activate_trace()
            iq = query_binblock(self, f"CALCulate{self._channel}:DATA? SDATa")
            z = np.empty(len(iq) // 2, dtype=np.complex128)
            z.real = iq[0::2]
            z.imag = iq[1::2]
            return z
        # Read formatted data
        self.yformat = yformat
        self.activate_trace()
        return query_binblock(self, f"CALCulate{self._channel}:DATA? FDATa")

    def snapshot(self, yformat=None, **kwargs) -> Tuple[np.ndarray, np.ndarray]:
        """Set the given parameters, sweep once and return (frequencies, trace)."""
        self.set(**kwargs)
        self.hold()
        self.sweep()
        z = self.read_trace_data(yformat=yformat)
        f = self.read_freqs()
        self.hold()
        return f, z

    def survey(
        self, f_win_start, f_win_end, f_win_size, **kwargs
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Execute multiple scans with higher resolution.

        The power is clipped once, to the range allowed over the whole survey.
        """
        f = []
        z = []
        f_starts = np.arange(f_win_start, f_win_end, f_win_size)
        kwargs["f_start"] = f_win_start
        kwargs["f_stop"] = f_win_start + len(f_starts) * f_win_size
        self.set(**kwargs)
        for f_start in f_starts:
            f_temp, z_temp = self.snapshot(f_start=f_start, f_stop=f_start + f_win_size)
            f.append(f_temp[1:])
            z.append(z_temp[1:])
        return np.array(f).flatten(), np.array(z).flatten()

    # Calibration methods
    def start_calibration(self, cal_type="TOSM", ports=None):
        """Start a calibration procedure.

        Args:
            cal_type: Calibration type ("TOSM", "SOLT", "FOPORT", etc.)
            ports: List of ports to calibrate (e.g., [1, 2])
        """
        if ports is None:
            ports = [1, 2]

        port_str = ", ".join(map(str, ports))
        cal_name = f"Cal_{cal_type}_{port_str.replace(', ', '_')}"

        self.write(
            f"SENSe{self._channel}:CORRection:COLLect:METHod:DEFine '{cal_name}', {cal_type}, {port_str}"
        )
        log.info(f"Started {cal_type} calibration on ports {ports}")

    def measure_standard(self, standard, port=None):
        """Measure a calibration standard.

        Args:
            standard: Standard type ("OPEN", "SHORT", "LOAD", "THROUGH")
            port: Port number for single-port standards
        """
        if port is not None:
            self.write(
                f"SENSe{self._channel}:CORRection:COLLect:ACQuire:SELected {standard}, {port}"
            )
        else:
            self.write(
                f"SENSe{self._channel}:CORRection:COLLect:ACQuire:SELected {standard}"
            )
        log.info(f"Measured {standard} standard" + (f" on port {port}" if port else ""))

    def apply_calibration(self):
        """Apply the calibration."""
        self.write(f"SENSe{self._channel}:CORRection:COLLect:SAVE:SELected")
        log.info("Calibration applied successfully")

    # Trace management
    def create_trace(self, trace_name: str, s_parameter: str):
        """Create a new trace with specified S-parameter."""
        self.write(
            f"CALCulate{self._channel}:PARameter:SDEFine '{trace_name}', '{s_parameter}'"
        )
        self._active_trace = trace_name
        log.info(f"Created trace '{trace_name}' for {s_parameter}")

    def select_trace(self, trace_name: str):
        """Select active trace."""
        self.write(f"CALCulate{self._channel}:PARameter:SELect '{trace_name}'")
        self._active_trace = trace_name

    def delete_trace(self, trace_name: str):
        """Delete a trace."""
        self.write(f"CALCulate{self._channel}:PARameter:DELete '{trace_name}'")
        if self._active_trace == trace_name:
            self._active_trace = "Trc1"

    def list_traces(self):
        """List all traces in the current channel."""
        response = self.query(f"CALCulate{self._channel}:PARameter:CATalog?")
        # Response format: 'TraceName,S-Parameter,TraceName,S-Parameter,...'
        response = response.strip().strip("'\"")
        if response:
            traces = response.split(",")
            return [(traces[i], traces[i + 1]) for i in range(0, len(traces), 2)]
        return []

    @property
    def time_domain(self) -> bool:
        """Time domain mode status."""
        return to_bool(self.query(f"CALCulate{self._channel}:TRANsform:TIME:STATe?"))

    @time_domain.setter
    def time_domain(self, state: bool):
        state_str = "ON" if to_bool(state) else "OFF"
        self.write(f"CALCulate{self._channel}:TRANsform:TIME:STATe {state_str}")

    @property
    def t_start(self) -> float:
        """Minimum measured time."""
        return float(self.query(f"CALCulate{self._channel}:TRANsform:TIME:STARt?"))

    @t_start.setter
    def t_start(self, t_min: float):
        self.write(f"CALCulate{self._channel}:TRANsform:TIME:STARt {t_min}")

    @property
    def t_stop(self) -> float:
        """Maximum measured time."""
        return float(self.query(f"CALCulate{self._channel}:TRANsform:TIME:STOP?"))

    @t_stop.setter
    def t_stop(self, t_max: float):
        self.write(f"CALCulate{self._channel}:TRANsform:TIME:STOP {t_max}")

    def read_times(self) -> np.ndarray:
        """Read time domain x axis."""
        return np.linspace(self.t_start, self.t_stop, self.points)

    @property
    def time_domain_window(self) -> str:
        """Window shape used to process frequency into time domain data."""
        return str(self.query(f"CALCulate{self._channel}:TRANsform:TIME:WINDow?"))

    @time_domain_window.setter
    def time_domain_window(self, window: str):
        self.validate_opt(window, ("RECT", "HANN", "HAMM", "BOHM", "DCH"))
        self.write(f"CALCulate{self._channel}:TRANsform:TIME:WINDOW {window}")

    @property
    def harmonic_grid(self) -> bool:
        """Status of automatic harmonic grid for step response time domain measurements."""
        return to_bool(self.query(f"SENSe{self._channel}:HARMonic:AUTO?"))

    @harmonic_grid.setter
    def harmonic_grid(self, state: bool):
        state_str = "ON" if to_bool(state) else "OFF"
        self.write(f"SENSe{self._channel}:HARMonic:AUTO {state_str}")

    @property
    def low_pass_extrapolation(self) -> float:
        """Reflection coefficient extrapolation at 0 frequency."""
        return float(
            self.query(f"CALCulate{self._channel}:TRANsform:TIME:LPASs:DCSParam?")
        )

    @low_pass_extrapolation.setter
    def low_pass_extrapolation(self, low_pass_extrapolation: float):
        self.write(
            f"CALCulate{self._channel}:TRANsform:TIME:LPASs:DCSParam {self.validate_range(low_pass_extrapolation, -1, 1)}"
        )

    @property
    def low_pass_stimulus(self) -> str:
        """Shape of the low pass time domain probe."""
        return self.query(f"CALCulate{self._channel}:TRANsform:TIME:STIM?")

    @low_pass_stimulus.setter
    def low_pass_stimulus(self, low_pass_stimulus: str):
        self.validate_opt(low_pass_stimulus, ("STEP", "IMP"))
        self.write(f"CALCulate{self._channel}:TRANsform:TIME:STIM {low_pass_stimulus}")
