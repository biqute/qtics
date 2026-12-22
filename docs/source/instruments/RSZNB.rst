R&S®ZNB vector network analyzer
===============================

Vector network analyzer drivers for ZNB series by Rohde&Shwarz.
This driver has been tested for the `ZNB20` and `ZNB26` VNAs of which documentation can be found at `RS website <https://www.rohde-schwarz.com/us/products/test-and-measurement/network-analyzers/rs-znb-vector-network-analyzer_63493-11648.html>`_.

The SCPI commands and functions can be found in the `programming guide <https://www.rohde-schwarz.com/webhelp/ZNB_ZNBT_HTML_UserManual_en/Content/welcome.htm>`_.

Base class: :class:`qtics.instruments.base.SCPIInstrument` (socket transport, port 5025). It implements the :class:`qtics.instruments.types.VNA` interface.

Example of operation
---------------------

.. code-block:: python

  from qtics import ZNB

  vna = ZNB("192.168.40.11", channel=1)
  vna.connect()

  vna.s_parameter = "S21"
  vna.averages = 5
  vna.power = -30  # dBm
  f, z = vna.snapshot(f_start=4e9, f_stop=8e9)  # sweep once, return (freqs, complex data)

Source power range
------------------

The ``power`` setter clips the requested value (with a warning) to the range specified in the R&S ZNB datasheet (version 06.00, April 2022) for the model and the current sweep: set ``f_start``/``f_stop`` before ``power``, since the maximum is the lowest one specified in the bands crossed by the sweep.

- ZNB20: -30 dBm to +12 dBm (100 kHz to 10 GHz), +10 dBm (10 GHz to 20 GHz).
- ZNB26: -30 dBm to +7 dBm (100 kHz to 300 kHz), +10 dBm (300 kHz to 1 GHz), +8 dBm (1 GHz to 10 GHz), +6 dBm (10 GHz to 15 GHz), +5 dBm (15 GHz to 20 GHz), 0 dBm (20 GHz to 26.5 GHz).
- ZNB4 and ZNB8: minimum -55 dBm; ZNB43: minimum -30 dBm, maximum down to -3 dBm above 40 GHz.
- With the extended power range option (``ZNBxx-B22``/``-B24``) the minimum becomes -60 dBm (-85 dBm for ZNB4 and ZNB8).

The model is read from ``*IDN?`` and the options from ``*OPT?``; both can be given to the constructor instead, e.g. ``ZNB("192.168.40.11", model="ZNB20", extended_power=False)``.
``power_range()`` returns the (minimum, maximum) power for the current sweep.
For an unknown model the limits are read with ``SOURce:POWer? MIN``/``MAX``, falling back to -30 dBm to +10 dBm.

Commands
""""""""
Other than featuring all the methods of :class:`qtics.instruments.base.SCPIInstrument`, the :class:`qtics.instruments.rohde_schwarz.znb.ZNB` class contains the following methods and properties:

Functions
------------
- setup()
- write_and_hold()
- hold()
- clear()
- activate_trace()
- sweep(): single sweep waiting for completion, considering averaging
- clear_average()
- autoscale()
- read_freqs()
- read_trace_data()
- snapshot()
- survey()
- start_calibration()
- measure_standard()
- apply_calibration()
- create_trace()
- select_trace()
- delete_trace()
- list_traces()
- read_times()
- power_range()

Properties
------------
- f_start
- f_stop
- f_center
- f_span
- points
- sweep_time
- sweep_meas_time
- averages
- continuous
- data_format
- s_parameter
- yformat
- smoothing
- ifbw
- power
- model
- extended_power
- time_domain
- t_start
- t_stop
- time_domain_window
- harmonic_grid
- low_pass_extrapolation
- low_pass_stimulus
