"""
Per-instrument configuration.

Each module under `config/` collects the constants and defaults specific to one
piece of hardware: the UniteLabs service name, timeouts, default speeds, anything
that should be referenced rather than hard-coded in a workflow. Workflows import
the constants they need:

  from shared.config.<device> import INSTRUMENT_NAME
"""
