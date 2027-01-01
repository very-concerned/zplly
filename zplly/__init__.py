"""zplly: render ZPL templates and print them to local USB label printers."""

import logging
from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("zplly")
except PackageNotFoundError:
    __version__ = "0.0.0"

logging.getLogger(__name__).addHandler(logging.NullHandler())
