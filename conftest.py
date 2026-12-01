import os
import sys
import atexit
import tempfile
from pathlib import Path


_test_directory = tempfile.TemporaryDirectory(
    prefix="agent_router_tests_"
)

os.environ["AGENT_ROUTER_ENV"] = "testing"
os.environ["AGENT_ROUTER_DB_ENGINE"] = "sqlite"

os.environ["AGENT_ROUTER_DB"] = str(
    Path(_test_directory.name) / "test_requests.db"
)


def cleanup_test_database():
    main_module = sys.modules.get("main")

    if main_module is not None:
        connection = getattr(main_module, "conn", None)

        if connection is not None:
            connection.close()

    _test_directory.cleanup()


atexit.register(cleanup_test_database)