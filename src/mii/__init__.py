"""MII (says "M2"): Mammographic Implicit Insight."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("mii")
except PackageNotFoundError:  # running from a source tree that was never installed
    __version__ = "0+unknown"
