"""The test kit's process, its desktop and who listens on a port, for the system it runs on (ON-044)."""

import os

if os.name == "nt":
    from bridge.testkit.winjob import Desktop, JobError, JobProcess, listeners
else:
    from bridge.testkit.linuxjob import Desktop, JobError, JobProcess, listeners

__all__ = ["Desktop", "JobError", "JobProcess", "listeners"]
