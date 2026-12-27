import os
from urllib.parse import urlsplit

import pytest
from dotenv import load_dotenv

load_dotenv()


@pytest.fixture(scope="session")
def dsn() -> str:
    """Prevent accidental tests against a non-test database."""
    url = os.environ["TEST_DATABASE_URL"]
    target = urlsplit(url)
    if target.path != "/tomato_test" or target.hostname not in {"localhost", "127.0.0.1"}:
        pytest.fail("Tests require a disposable local tomato_test database")
    return url
