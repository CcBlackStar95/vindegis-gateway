import pytest

from app.config import Settings
from app.main import _check_docker_access


def test_docker_required_fails_when_socket_is_missing(tmp_path):
    settings = Settings(docker_socket_path=str(tmp_path / "missing.sock"))
    with pytest.raises(RuntimeError, match="is not mounted"):
        _check_docker_access(settings)
