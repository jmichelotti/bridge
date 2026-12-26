"""What Bridge needs from the system it runs on, in one place (ON-044).

Everything else asks this module. It hands on what `system_windows` or `system_linux` offers: the same names
with the same parameters, which `tests/test_system.py` compares. Tests replace a name here.
"""

from __future__ import annotations

import os

if os.name == "nt":
    from bridge.system_windows import *  # noqa: F403
    from bridge.system_windows import ProcessJob  # noqa: F401
else:
    from bridge.system_linux import *  # noqa: F403
    from bridge.system_linux import ProcessJob  # noqa: F401
