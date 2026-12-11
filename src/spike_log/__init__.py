"""spike-log: macOS system monitor."""
from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("spike-log")
except PackageNotFoundError:
    __version__ = "0+unknown"
