import numpy as np
import pytest

from generate import compare_replay


def test_portable_replay_reports_roundoff_that_exact_replay_rejects():
    saved = np.array([[0.0, -2.0]])
    replay = saved + np.array([[49 * np.finfo(float).eps, 0.0]])
    report = compare_replay(saved, replay, 'fixture', portable=True)
    assert report == dict(cells=2, changed_cells=1, max_abs_error=replay[0, 0])
    with pytest.raises(ValueError, match='fixture: SCM sample replay differs'):
        compare_replay(saved, replay, 'fixture')
    assert compare_replay(saved, saved, 'fixture')['changed_cells'] == 0


@pytest.mark.parametrize('replay', [
    np.array([[1e-12, 2.0]]),  # A small but meaningful change near zero.
    np.array([0.0, 2.0]),       # Broadcasting would hide a shape change.
    np.array([[0.0, np.nan]]),
    np.array([[0.0, 2.0]], dtype=np.float32),
])
def test_portable_replay_rejects_drift_and_invalid_arrays(replay):
    with pytest.raises(ValueError, match='fixture'):
        compare_replay(np.array([[0.0, 2.0]]), replay, 'fixture', portable=True)
