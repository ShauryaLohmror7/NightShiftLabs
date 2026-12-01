# shared

Shared library for the workflows in this repository. Every workflow depends on it.

## Layout

```
shared/src/shared/
├── config/    per-instrument constants
├── library/   custom labware, liquid classes
├── steps/     reusable step functions, grouped by component
└── utils/     cross-cutting helpers (operator input, validators)
```

Import by absolute path from any workflow:

```python
from shared.config.<device> import INSTRUMENT_NAME
from shared.steps.<device> import <step_function>
from shared.utils.operator_input import operator_confirm
```

## Deploy

`scripts/deploy.py` copies `shared/` into the deployment bundle of each workflow,
so the same import path resolves on the platform worker without any rewriting.
