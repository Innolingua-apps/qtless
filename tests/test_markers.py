import pytest

from qtless.device import get_device


@pytest.mark.gpu
def test_gpu_marker_means_gpu_is_usable():
    assert get_device("gpu").is_gpu
