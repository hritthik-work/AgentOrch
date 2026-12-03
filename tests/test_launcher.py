import os
import subprocess
import sys

import pytest

from run import frontend_env


@pytest.mark.parametrize("exported", [False, True])
def test_chainlit_leaves_history_to_api(tmp_path, monkeypatch, exported):
    (tmp_path / ".env").write_text("DATABASE_URL=postgresql://unused/app\n")
    monkeypatch.setenv("LITERAL_API_KEY", "unused")
    if exported:
        monkeypatch.setenv("DATABASE_URL", "postgresql://unused/exported")
    else:
        monkeypatch.delenv("DATABASE_URL", raising=False)
    subprocess.run(
        [sys.executable, "-c",
         "from chainlit.data import get_data_layer; assert get_data_layer() is None"],
        cwd=tmp_path, env=frontend_env(), check=True,
    )
    assert os.environ["LITERAL_API_KEY"] == "unused"
