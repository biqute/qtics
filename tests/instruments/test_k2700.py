"""Tests of the Keithley2700 driver."""

import math

import pytest

from qtics.instruments.keithley.k2700 import OVERFLOW, Keithley2700
from qtics.transport import FakeTransport, GPIBTransport


@pytest.fixture
def dmm():
    """Keithley2700 on a fake transport, already connected."""
    inst = Keithley2700(FakeTransport())
    inst.transport.connect()
    return inst


def test_defaults():
    """GPIB transport, integer addresses accepted."""
    inst = Keithley2700(16)
    assert isinstance(inst.transport, GPIBTransport)
    assert inst.address == "GPIB0::16::INSTR"
    inst = Keithley2700("GPIB0::21::INSTR")
    assert inst.address == "GPIB0::21::INSTR"
    assert inst.name == "Keithley2700"


def test_after_connect():
    """Plain readings and one-shot triggering are set on connect."""
    inst = Keithley2700(FakeTransport())
    inst.connect()
    assert inst.transport.written == [
        "*CLS",
        "FORM:DATA ASC",
        "FORM:ELEM READ",
        "ROUT:SCAN:LSEL NONE",
        "TRIG:SOUR IMM",
        "TRIG:COUN 1",
        "SAMP:COUN 1",
        "INIT:CONT OFF",
    ]


@pytest.mark.parametrize(
    "answer, value",
    [
        ('"RES"', "RES"),
        ('"FRES"', "FRES"),
        ('"VOLT:DC"', "VOLT"),
        ('"VOLT:AC"', "VOLT:AC"),
        ('"CURR:DC"', "CURR"),
        ('"TEMP"', "TEMP"),
    ],
)
def test_function_get(dmm, answer, value):
    """The answer is unquoted and :DC dropped."""
    dmm.transport.answers["FUNC?"] = answer
    assert dmm.function == value


def test_function_set(dmm):
    """Function names are sent quoted."""
    dmm.function = "FRES"
    assert dmm.transport.written == ["FUNC 'FRES'"]


@pytest.mark.parametrize("value, sent", [("VOLT:DC", "VOLT"), ("CURR:DC", "CURR")])
def test_function_dc_alias(dmm, value, sent):
    """The optional :DC suffix is accepted."""
    dmm.function = value
    assert dmm.transport.written == [f"FUNC '{sent}'"]


def test_function_invalid(dmm):
    """Unknown functions are refused before writing."""
    with pytest.raises(RuntimeError):
        dmm.function = "OHM"
    assert dmm.transport.written == []


@pytest.mark.parametrize(
    "answer, channel", [("(@219)", 219), ("(@106,116)", 106), ("(@)", None), ("", None)]
)
def test_channel_get(dmm, answer, channel):
    """The first closed channel, None if all open."""
    dmm.transport.answers["ROUT:CLOS?"] = answer
    assert dmm.channel == channel


def test_channel_set(dmm):
    """A channel closes with ROUT:CLOS, None opens all."""
    dmm.channel = 219
    dmm.channel = None
    assert dmm.transport.written == ["ROUT:CLOS (@219)", "ROUT:OPEN:ALL"]


@pytest.mark.parametrize("channel", [100, 99, 301, 0, 1001, 219.5, True])
def test_channel_invalid(dmm, channel):
    """Channels outside slots 1-2 or numbered 00 are refused."""
    with pytest.raises(ValueError):
        dmm.channel = channel
    assert dmm.transport.written == []


def test_open_all(dmm):
    """open_all opens every relay."""
    dmm.open_all()
    assert dmm.transport.written == ["ROUT:OPEN:ALL"]


def test_settings_follow_function(dmm):
    """Range, NPLC, digits and filter use the present function."""
    dmm.transport.answers["FUNC?"] = '"RES"'
    dmm.transport.answers["SYST:LFR?"] = "50"
    dmm.range = 1e3
    dmm.auto_range = True
    dmm.nplc = 10
    dmm.digits = 7
    dmm.averaging = True
    dmm.averaging_count = 20
    dmm.averaging_type = "REP"
    cmds = [c for c in dmm.transport.written if "?" not in c]
    assert cmds == [
        "RES:RANG 1000.0",
        "RES:RANG:AUTO ON",
        "RES:NPLC 10",
        "RES:DIG 7",
        "RES:AVER:STAT ON",
        "RES:AVER:COUN 20",
        "RES:AVER:TCON REP",
    ]


@pytest.mark.parametrize(
    "function, prop, value",
    [
        ("TEMP", "range", 10),
        ("FREQ", "nplc", 1),
        ("PER", "averaging", True),
        ("CONT", "digits", 5),
        ("CONT", "averaging_count", 5),
    ],
)
def test_settings_unsupported(dmm, function, prop, value):
    """Settings missing for the present function raise before writing them."""
    dmm.transport.answers["FUNC?"] = f'"{function}"'
    with pytest.raises(ValueError):
        setattr(dmm, prop, value)
    with pytest.raises(ValueError):
        getattr(dmm, prop)
    assert dmm.transport.written == ["FUNC?"] * 2


def test_settings_dc_function(dmm):
    """DC functions use the short root."""
    dmm.transport.answers["FUNC?"] = '"VOLT:DC"'
    dmm.range = 10
    assert dmm.transport.written[-1] == "VOLT:RANG 10.0"


def test_settings_read(dmm):
    """Settings are parsed from the answers."""
    dmm.transport.answers.update(
        {
            "FUNC?": '"FRES"',
            "FRES:RANG?": "+1.000000E+02",
            "FRES:RANG:AUTO?": "0",
            "FRES:NPLC?": "+5.000000E+00",
            "FRES:DIG?": "+7",
            "FRES:AVER:STAT?": "1",
            "FRES:AVER:COUN?": "+10",
            "FRES:AVER:TCON?": "MOV",
            "FRES:OCOM?": "1",
        }
    )
    assert dmm.range == 100
    assert dmm.auto_range is False
    assert dmm.nplc == 5
    assert dmm.digits == 7
    assert dmm.averaging is True
    assert dmm.averaging_count == 10
    assert dmm.averaging_type == "MOV"
    assert dmm.offset_compensation is True


def test_nplc_clipped_to_line_frequency(dmm):
    """NPLC is clipped to 0.01-line frequency."""
    dmm.transport.answers["FUNC?"] = '"RES"'
    dmm.transport.answers["SYST:LFR?"] = "50"
    dmm.nplc = 60
    dmm.nplc = 0.001
    assert [c for c in dmm.transport.written if "NPLC" in c] == [
        "RES:NPLC 50.0",
        "RES:NPLC 0.01",
    ]


def test_digits_and_averaging_clipped(dmm):
    """Digits 4-7, filter count 1-100."""
    dmm.transport.answers["FUNC?"] = '"RES"'
    dmm.digits = 9
    dmm.averaging_count = 500
    cmds = [c for c in dmm.transport.written if "?" not in c]
    assert cmds == ["RES:DIG 7", "RES:AVER:COUN 100"]


def test_averaging_type_invalid(dmm):
    """Only MOV and REP filters."""
    with pytest.raises(RuntimeError):
        dmm.averaging_type = "MED"


def test_offset_compensation_set(dmm):
    """Offset compensation is a 4-wire setting, whatever the function."""
    dmm.offset_compensation = True
    assert dmm.transport.written == ["FRES:OCOM ON"]


@pytest.mark.parametrize(
    "prop, cmd",
    [
        ("autozero", "SYST:AZER:STAT"),
        ("display", "DISP:ENAB"),
        ("beeper", "SYST:BEEP:STAT"),
    ],
)
def test_bool_system_settings(dmm, prop, cmd):
    """System switches are sent as ON/OFF and read back as bool."""
    setattr(dmm, prop, False)
    assert dmm.transport.written == [f"{cmd} OFF"]
    dmm.transport.answers[f"{cmd}?"] = "1"
    assert getattr(dmm, prop) is True


def test_readonly_system(dmm):
    """Line frequency, INPUTS switch and installed cards."""
    dmm.transport.answers.update(
        {"SYST:LFR?": "50", "SYST:FRSW?": "0", "*OPT?": "7700,NONE"}
    )
    assert dmm.line_frequency == 50
    assert dmm.front_inputs is False
    assert dmm.cards == ["7700", "NONE"]


@pytest.mark.parametrize(
    "answer, value",
    [
        ("+4.19312345E+03", 4193.12345),
        ("-1.50000000E-03", -1.5e-3),
        ("+4.19312345E+03OHM,+1.0SECS,+12RDNG#", 4193.12345),
        ("+9.9E37", OVERFLOW),
    ],
)
def test_measure(dmm, answer, value):
    """READ? is parsed with or without the other data elements."""
    dmm.transport.answers["READ?"] = answer
    assert dmm.measure() == pytest.approx(value)
    assert dmm.transport.written == ["READ?"]


def test_measure_unparsable(dmm):
    """Garbage answers raise instead of returning a wrong number."""
    dmm.transport.answers["READ?"] = "garbage"
    with pytest.raises(ValueError):
        dmm.measure()


def test_measure_channel(dmm):
    """With a channel, it is closed before the reading."""
    dmm.transport.answers["READ?"] = "+1.0E+02"
    dmm.transport.answers["ROUT:CLOS?"] = "(@)"
    assert dmm.measure(219) == 100
    assert dmm.transport.written == ["ROUT:CLOS?", "ROUT:CLOS (@219)", "READ?"]


def test_measure_channel_already_closed(dmm):
    """A channel already closed is not closed again."""
    dmm.transport.answers["READ?"] = "+1.0E+02"
    dmm.transport.answers["ROUT:CLOS?"] = "(@219)"
    assert dmm.measure(219) == 100
    assert dmm.transport.written == ["ROUT:CLOS?", "READ?"]


def test_is_overflow():
    """Overflow and invalid readings are flagged."""
    assert Keithley2700.is_overflow(OVERFLOW)
    assert Keithley2700.is_overflow(-OVERFLOW)
    assert Keithley2700.is_overflow(math.nan)
    assert not Keithley2700.is_overflow(4193.0)


def test_scan(dmm):
    """Each channel is closed and read in turn."""
    values = iter(["+1.0E+00", "+2.0E+00"])
    dmm.transport.answers["READ?"] = lambda cmd: next(values)
    dmm.transport.answers["ROUT:CLOS?"] = "(@)"
    assert dmm.scan([101, 219]) == {101: 1.0, 219: 2.0}
    assert [c for c in dmm.transport.written if c != "ROUT:CLOS?"] == [
        "ROUT:CLOS (@101)",
        "READ?",
        "ROUT:CLOS (@219)",
        "READ?",
    ]


def test_errors(dmm):
    """The error queue is read until it is empty."""
    answers = iter(
        ['-221,"Settings conflict"', '+700,"Invalid function"', '0,"No error"']
    )
    dmm.transport.answers["SYST:ERR?"] = lambda cmd: next(answers)
    assert dmm.get_errors() == [(-221, "Settings conflict"), (700, "Invalid function")]


def test_errors_empty(dmm):
    """An empty queue gives an empty list."""
    dmm.transport.answers["SYST:ERR?"] = '0,"No error"'
    assert dmm.get_errors() == []
