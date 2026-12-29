import sys

IS_LINUX = sys.platform.startswith("linux")
IS_WINDOWS = sys.platform.startswith("win")
IS_MACOS = sys.platform == "darwin"

__all__ = [
    "IS_LINUX",
    "IS_MACOS",
    "IS_WINDOWS",
]
