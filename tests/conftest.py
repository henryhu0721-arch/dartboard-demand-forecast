import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))


@pytest.fixture(scope="session")
def sample_dir(tmp_path_factory):
    from make_sample_data import make
    return make(tmp_path_factory.mktemp("sample"), n_counties=40, n_states=4, seed=3)


@pytest.fixture(scope="session")
def data(sample_dir):
    from dartboard.features import load
    return load(sample_dir)
