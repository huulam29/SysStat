"""SysStat: macOS system monitor."""
from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("sysstat")
except PackageNotFoundError:
    __version__ = "0+unknown"
