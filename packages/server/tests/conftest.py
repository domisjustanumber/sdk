import sys

# The decoder needs Python 3.12.
if sys.version_info < (3, 12):
    collect_ignore_glob = ["test_player*.py"]
else:
    from watchdog import no_endless_wait, pytest_configure  # noqa: F401
