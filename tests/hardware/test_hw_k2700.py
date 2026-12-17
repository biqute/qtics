"""Hardware tests of the Keithley 2700 multimeter/switch system.

Config: ``[Keithley2700]`` with ``address`` (GPIB primary address). Stop any other
program using the instrument first. Nothing is reset: the function and the closed
channel found at the start are restored at the end, and settings are changed only
on the 2-wire ohms and DC volts functions and restored by the roundtrips. If a
channel is closed at the start, it is briefly opened, then closed and read, and
you are asked whether the value is plausible. Connecting leaves the one-shot
trigger settings of the driver (see :class:`Keithley2700`).
"""

import pytest

from qtics import Keithley2700
from qtics.instruments.keithley.k2700 import FUNCTIONS


@pytest.fixture(scope="module")
def dmm(open_instrument):
    """Connected multimeter, function and channel restored at the end."""
    inst = open_instrument(Keithley2700)
    inst.get_errors()
    function, channel = inst.function, inst.channel
    yield inst
    inst.function = function
    inst.channel = channel


@pytest.fixture
def no_errors(dmm):
    """Fail if the test left errors in the instrument queue."""
    yield
    assert dmm.get_errors() == []


def test_identity(dmm):
    """The instrument answers *IDN? as a Keithley 2700."""
    assert "2700" in dmm.get_id()


def test_readonly(dmm, no_errors):
    """System state has the expected types and values."""
    assert dmm.line_frequency in (50, 60)
    assert isinstance(dmm.front_inputs, bool)
    assert len(dmm.cards) == 2
    assert dmm.function in FUNCTIONS
    assert dmm.channel is None or isinstance(dmm.channel, int)
    for prop in ("autozero", "display", "beeper", "offset_compensation"):
        assert isinstance(getattr(dmm, prop), bool), prop


@pytest.mark.parametrize(
    "prop, values",
    [
        # No FRES: a channel paired for 4-wire (e.g. 219 on a 7700) would be invalid
        ("function", ["VOLT", "RES"]),
        ("nplc", [1, 10]),
        ("digits", [5, 7]),
        ("averaging", [True, False]),
        ("averaging_count", [5, 20]),
        ("averaging_type", ["REP", "MOV"]),
        ("auto_range", [False, True]),
    ],
)
def test_roundtrip(dmm, roundtrip, no_errors, prop, values):
    """Settings of the 2-wire ohms function are read back."""
    dmm.function = "RES"
    roundtrip(dmm, prop, values)


def test_range(dmm, roundtrip, no_errors):
    """The range is read back, auto range restored afterwards."""
    dmm.function = "RES"
    auto = dmm.auto_range
    try:
        roundtrip(dmm, "range", [1e3, 1e5])
        assert dmm.auto_range is False
    finally:
        dmm.auto_range = auto


def test_measure(dmm, no_errors):
    """A reading on the present channel is a float."""
    dmm.function = "RES"
    assert isinstance(dmm.measure(), float)


def test_channel(dmm, confirm, no_errors):
    """The channel closed at the start is reopened, closed and read."""
    channel = dmm.channel
    if channel is None:
        pytest.skip("no channel closed at the start")
    dmm.channel = None
    assert dmm.channel is None
    dmm.function = "RES"
    value = dmm.measure(channel)
    assert dmm.channel == channel
    shown = "overflow" if dmm.is_overflow(value) else f"{value:.6g} Ohm"
    confirm(f"Channel {channel} reads {shown} (2-wire): is it plausible?")
