"""
Shared library for the workflows in this repository.

Subpackages map to the four conventional categories:

  config/   — per-instrument constants (service names, timeouts, defaults)
  library/  — custom labware, liquid classes, and other hardware definitions
  steps/    — reusable step functions, grouped by hardware/service component
  utils/    — cross-cutting helpers (operator input, validators, etc.)

Workflows import from these subpackages by absolute path:

  from shared.config.<device> import INSTRUMENT_NAME
  from shared.steps.<device> import <step_function>
  from shared.utils.operator_input import operator_confirm
"""
