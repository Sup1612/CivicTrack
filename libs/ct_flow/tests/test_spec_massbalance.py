import pytest
from ct_flow.simulator import simulate


@pytest.mark.m3
@pytest.mark.xfail(raises=NotImplementedError, strict=False)
def test_mass_is_conserved_on_a_chain():
    """3-tank chain, storm: rain_in == delta_storage + evap + draw + spill_out_of_system (tolerance 1e-6)."""
    simulate(None, None, {})
    raise AssertionError("M3: build a 3-node graph fixture and assert the balance on simulate() output")
