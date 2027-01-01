import os
from pathlib import Path

import pytest

from tests.e2e.world import World

for name in [n for n in os.environ if n.startswith("GIT_")]:
    del os.environ[name]


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)
