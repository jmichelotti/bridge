"""What the test kit needs from the system it runs on (ON-044): its process, its desktop, and the window's debugging port."""

import os

if os.name == "nt":
    from bridge.testkit.winjob import ENGINE_VARIABLES, Desktop, JobError, JobProcess, debugging, debugging_port, listeners
else:
    from bridge.testkit.linuxjob import ENGINE_VARIABLES, Desktop, JobError, JobProcess, debugging, debugging_port, listeners

__all__ = ["ENGINE_VARIABLES", "Desktop", "JobError", "JobProcess", "debugging", "debugging_port", "listeners"]
