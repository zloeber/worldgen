from importlib.metadata import PackageNotFoundError, version

try:
    from worldgen._version import __version__
except ImportError:
    try:
        __version__ = version("worldgen")
    except PackageNotFoundError:
        __version__ = "0.1.0"

__all__ = ["__version__"]
