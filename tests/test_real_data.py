"""Acceptance checks against the group's real files.

These run only when the real data is present (they are skipped elsewhere), and
they exist to catch the failure mode unit tests cannot: a reader that is
self-consistent but wrong about the group's actual file layouts.

Point XBENCH_REAL_DATA at a directory holding the staged copies.
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from xbench_core.discovery import scan
from xbench_core.kinds import DataKind
from xbench_core.naming import extract_qmax
from xbench_core.readers import (
    DifferenceConvention,
    fgr_difference_convention,
    read_typed,
)
from xbench_core.units import pdf_real_space_resolution

REAL_ROOT = Path(os.environ.get("XBENCH_REAL_DATA", "/mnt/user-data/uploads"))

pytestmark = pytest.mark.skipif(
    not REAL_ROOT.is_dir(), reason="real data not staged"
)


@pytest.fixture(scope="module")
def inventory():
    return scan(REAL_ROOT)


def _find(suffix: str) -> Path | None:
    matches = sorted(REAL_ROOT.rglob(f"*{suffix}"))
    return matches[0] if matches else None


class TestRealTotalScattering:
    def test_reads_a_real_gr(self):
        path = _find("-qmax15.gr")
        if path is None:
            pytest.skip("no .gr staged")
        kind, table = read_typed(path)
        assert kind is DataKind.GR
        assert table.n_columns == 2
        assert table.n_rows > 1000
        r = table.column("r")
        assert np.all(np.diff(r) > 0), "r must be monotonically increasing"

    def test_reads_a_real_lorch_gr_as_its_own_kind(self):
        path = _find(".lorch.gr")
        if path is None:
            pytest.skip("no .lorch.gr staged")
        kind, _ = read_typed(path)
        assert kind is DataKind.GR_LORCH, "the Lorch variant must not read as plain G(r)"

    def test_reads_a_real_sq_and_it_oscillates_about_one(self):
        path = _find("-qmax15.sq")
        if path is None:
            pytest.skip("no .sq staged")
        _, table = read_typed(path)
        sq = table.column("sq")
        # S(Q) → 1 at high Q; the tail must straddle the reference line.
        tail = sq[len(sq) // 2 :]
        assert tail.min() < 1.0 < tail.max()

    def test_reads_a_real_fgr_with_the_four_column_contract(self):
        path = _find(".fgr")
        if path is None:
            pytest.skip("no .fgr staged")
        kind, table = read_typed(path)
        assert kind is DataKind.FGR
        assert table.n_columns == 4
        assert [c.lower() for c in table.columns] == ["r", "gcalc", "gobs", "gdiff"]

    def test_fgr_difference_sign_convention_is_measured_not_assumed(self):
        """This file's Gdiff is Gcalc − Gobs, not the other way round.

        Recomputing the residual with the opposite sign mirrors the difference
        curve about its offset line — a silent, plausible-looking error.  The
        detector must recover the convention exactly.
        """
        path = _find(".fgr")
        if path is None:
            pytest.skip("no .fgr staged")
        _, table = read_typed(path)
        convention, offset = fgr_difference_convention(table)
        assert convention is DifferenceConvention.CALC_MINUS_OBS
        assert offset == pytest.approx(-7.9645, abs=1e-3)
        # And the recovered convention reproduces the column exactly.
        rebuilt = table.column("Gcalc") - table.column("Gobs") + offset
        assert np.allclose(rebuilt, table.column("Gdiff"), atol=1e-6)

    def test_reads_a_real_xye_with_three_columns(self):
        path = _find(".xye")
        if path is None:
            pytest.skip("no .xye staged")
        kind, table = read_typed(path)
        assert kind is DataKind.XYE
        assert table.n_columns == 3
        assert np.all(table.data[:, 2] >= 0), "σ(I) must be non-negative"

    def test_qmax_and_resolution_limit_from_a_real_name(self):
        path = _find("-qmax15.gr")
        if path is None:
            pytest.skip("no .gr staged")
        qmax = extract_qmax(path.name)
        assert qmax == 15.0
        assert pdf_real_space_resolution(qmax) == pytest.approx(0.2094, abs=1e-3)


class TestRealTopas:
    def test_reads_a_real_x_yobs_profile(self):
        path = _find("_X_Yobs.xy")
        if path is None:
            pytest.skip("no TOPAS profile staged")
        kind, table = read_typed(path)
        assert kind is DataKind.XY_PROFILE
        assert table.n_columns == 2
        assert table.column("two_theta")[0] == pytest.approx(1.500550, abs=1e-5)

    def test_reads_a_real_hkl_tick_list(self):
        path = _find("_hklm_d_Th2_Ip.txt")
        if path is None:
            pytest.skip("no TOPAS hkl list staged")
        kind, table = read_typed(path)
        assert kind is DataKind.HKL_TICKS
        assert table.n_columns == 7
        # d and 2θ must be inversely ordered for a sorted reflection list.
        d = table.column("d")
        two_theta = table.column("two_theta")
        assert np.corrcoef(d, two_theta)[0, 1] < 0


class TestRealScan:
    def test_scan_finds_samples_and_never_crashes_on_real_layout(self, inventory):
        assert inventory.n_files > 0
        assert len(inventory.groups) > 0

    def test_one_sample_carries_more_than_one_technique(self, inventory):
        multi = inventory.multi_technique_groups()
        assert multi, "the staged set should contain a sample with XRD + total scattering"

    def test_summary_renders(self, inventory):
        assert "Scan root" in inventory.summary()
