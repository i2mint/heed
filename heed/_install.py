"""How to install heed with an extra, for messages that say one is missing.

The distribution is ``heed-feedback`` (``heed`` on PyPI is another project) and is not
on PyPI yet, so the command installs from the repository. Change it here on release.
"""

REPOSITORY = "https://github.com/i2mint/heed"


def pip_install(extra: str) -> str:
    """The command that installs heed with ``extra``.

    >>> pip_install("redis")
    'pip install "heed-feedback[redis] @ git+https://github.com/i2mint/heed"'
    """
    return f'pip install "heed-feedback[{extra}] @ git+{REPOSITORY}"'
