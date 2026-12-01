"""
Cross-cutting utilities used by multiple workflows.

Anything that's not hardware-specific (steps), not data (library), and not
config — operator-input wrappers, logging helpers, checkpoint helpers,
input-model validators, etc. Each utility is its own module so workflows can
ship just the ones they use:

  from shared.utils.operator_input import operator_confirm
"""
