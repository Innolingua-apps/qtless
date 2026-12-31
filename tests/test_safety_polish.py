"""Private files: the home directory is 0700 and a loose token file is refused."""
import os
import stat

import pytest

from qtless.mcp_server import load_token
from qtless.store import Store


def test_new_home_is_private(tmp_path):
    home = tmp_path / "fresh" / "qtless"
    Store(home).conn.close()
    assert stat.S_IMODE(home.stat().st_mode) == 0o700


def test_existing_home_is_not_chmodded(tmp_path):
    home = tmp_path / "mine"
    home.mkdir(mode=0o755)
    os.chmod(home, 0o755)
    Store(home).conn.close()
    assert stat.S_IMODE(home.stat().st_mode) == 0o755


def test_token_dir_private_and_file_0600():
    from qtless.mcp_server import token_path

    load_token()
    p = token_path()
    assert stat.S_IMODE(p.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    assert load_token()


def test_loose_token_refused(monkeypatch):
    from qtless.mcp_server import token_path

    monkeypatch.delenv("QTLESS_MCP_TOKEN", raising=False)
    load_token()
    p = token_path()
    os.chmod(p, 0o644)
    with pytest.raises(PermissionError, match=r"\[config\].*\nNext: chmod 600 " + str(p)):
        load_token()


def test_tests_do_not_use_user_home():
    from qtless.store import default_home

    assert "qtless" in str(default_home()) and str(default_home()) == os.environ["QTLESS_HOME"]
