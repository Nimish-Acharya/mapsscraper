"""logger.py - one place that sets up logging (messages printed + saved to logs/)."""

import logging                                   # Python's built-in logging system
from logging.handlers import RotatingFileHandler # a file handler that starts a new file when full

import config                                    # we need the LOG_DIR setting


def get_logger(name="scraper"):
    """Return a logger. Calling it twice with the same name gives the same logger."""
    logger = logging.getLogger(name)             # fetch (or create) the logger called `name`
    if logger.handlers:                          # already configured earlier? then reuse it
        return logger
    logger.setLevel(logging.INFO)                # show INFO and more serious messages
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)  # make sure the logs/ folder exists
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")  # how a line looks
    file_handler = RotatingFileHandler(          # write to logs/scraper.log
        config.LOG_DIR / "scraper.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)               # apply the line format to the file
    console = logging.StreamHandler()            # also print to the terminal
    console.setFormatter(fmt)                    # apply the same format
    logger.addHandler(file_handler)              # attach both outputs to the logger
    logger.addHandler(console)
    return logger
