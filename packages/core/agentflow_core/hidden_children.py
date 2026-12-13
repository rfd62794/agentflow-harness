"""Start subprocesses on Windows without opening console windows."""

import os
import subprocess

MODULE_NAME = "_agentflow_hidden_children"


def _has_console() -> bool:
    import ctypes
    return bool(ctypes.windll.kernel32.GetConsoleWindow())


def install() -> bool:
    try:
        if os.name != "nt":
            return False
        if _has_console():
            return False
        orig = subprocess.Popen.__init__
        if getattr(orig, "_agentflow_hidden", False):
            return False
        explicit = (subprocess.CREATE_NEW_CONSOLE | subprocess.DETACHED_PROCESS
                    | subprocess.CREATE_NO_WINDOW)

        def __init__(self, *args, **kwargs):
            if len(args) < 14:
                flags = kwargs.get("creationflags", 0) or 0
                if not flags & explicit:
                    kwargs["creationflags"] = flags | subprocess.CREATE_NO_WINDOW
            return orig(self, *args, **kwargs)

        __init__._agentflow_hidden = True
        subprocess.Popen.__init__ = __init__
        return True
    except Exception:
        return False
