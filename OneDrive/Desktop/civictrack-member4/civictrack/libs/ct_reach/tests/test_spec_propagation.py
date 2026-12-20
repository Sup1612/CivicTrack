import pytest
from ct_reach.propagation import path_loss_db


@pytest.mark.m3
@pytest.mark.xfail(raises=NotImplementedError, strict=False)
def test_loss_increases_with_distance():
    a, b, c = (path_loss_db(d, 900, 30) for d in (500, 2000, 8000))
    assert a < b < c


@pytest.mark.m3
@pytest.mark.xfail(raises=NotImplementedError, strict=False)
def test_taller_tower_reduces_loss():
    assert path_loss_db(3000, 900, 50) < path_loss_db(3000, 900, 20)
