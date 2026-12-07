"""
Tests for PR 3.2: ISO 13528 / ISO Guide 35 homogeneity ANOVA, sampling uncertainty
combination, and classical outlier tests (Cochran C, Grubbs G, Dixon Q).
"""

import numpy as np
import pandas as pd
import pytest

from isotools import (
    cochran_test,
    combine_sampling_uncertainty,
    dixon_q_test,
    grubbs_test,
    test_homogeneity_anova,
)


def test_homogeneity_anova_balanced_between_greater_than_within():
    # 10 units x 2 replicates each with deliberate between-unit spread
    data = np.array(
        [
            [10.10, 10.14],
            [10.30, 10.34],
            [10.00, 10.02],
            [10.22, 10.26],
            [9.92, 9.96],
            [10.18, 10.20],
            [10.05, 10.09],
            [10.28, 10.30],
            [9.96, 10.00],
            [10.14, 10.18],
        ]
    )

    m, n = data.shape
    grand_mean = float(np.mean(data))
    unit_means = np.mean(data, axis=1)
    ms_between = float(n * np.sum((unit_means - grand_mean) ** 2) / (m - 1))
    ms_within = float(np.sum((data - unit_means[:, None]) ** 2) / (m * (n - 1)))
    expected_sw = float(np.sqrt(ms_within))
    expected_sbb = float(np.sqrt((ms_between - ms_within) / n))
    expected_ubb_min = float(np.sqrt(ms_within / n) * ((2.0 / (m * (n - 1))) ** 0.25))

    res = test_homogeneity_anova(data, sigma_pt=0.10, criterion="iso13528")
    assert res.n_units == 10
    assert res.n_replicates == pytest.approx(2.0)
    assert res.grand_mean == pytest.approx(grand_mean)
    assert res.ms_between == pytest.approx(ms_between)
    assert res.ms_within == pytest.approx(ms_within)
    assert res.s_within == pytest.approx(expected_sw)
    assert res.s_between == pytest.approx(expected_sbb)
    assert res.u_bb_min == pytest.approx(expected_ubb_min)
    assert res.u_bb == pytest.approx(max(expected_sbb, expected_ubb_min))
    assert res.critical_value == pytest.approx(0.03)
    assert res.is_sufficiently_homogeneous is False

    # Fearn & Thompson criterion with wide sigma_pt
    res_ft = test_homogeneity_anova(data, sigma_pt=1.0, criterion="fearn_thompson", alpha=0.05)
    assert res_ft.criterion == "fearn_thompson"
    assert res_ft.is_sufficiently_homogeneous is True


def test_homogeneity_anova_within_dominates_and_long_dataframe_input():
    # Identical unit means -> MS_between = 0 < MS_within -> s_bb = 0, u_bb = u_bb_min
    df = pd.DataFrame(
        {
            "unit": ["U1", "U1", "U2", "U2", "U3", "U3", "U4", "U4"],
            "val": [-5.1, -4.9, -5.2, -4.8, -5.05, -4.95, -5.15, -4.85],
        }
    )
    res = test_homogeneity_anova(df, group_col="unit", value_col="val", sigma_pt=0.5)
    assert res.s_between == 0.0
    assert res.u_bb == pytest.approx(res.u_bb_min)
    assert res.u_bb > 0.0
    assert res.is_sufficiently_homogeneous is True


def test_combine_sampling_uncertainty_types_and_validation():
    assert combine_sampling_uncertainty(0.3, 0.4) == pytest.approx(0.5)
    assert combine_sampling_uncertainty(0.3, 0.4, 1.2) == pytest.approx(np.sqrt(0.3**2 + 0.4**2 + 1.2**2))

    arr = combine_sampling_uncertainty(np.array([0.3, 0.6]), 0.4, 0.0)
    assert isinstance(arr, np.ndarray)
    assert np.allclose(arr, [0.5, np.sqrt(0.52)])

    ser = pd.Series([0.3, 0.0], index=["S1", "S2"], name="u_c")
    out_ser = combine_sampling_uncertainty(ser, 0.4, 0.0)
    assert isinstance(out_ser, pd.Series)
    assert list(out_ser.index) == ["S1", "S2"]
    assert np.allclose(out_ser.to_numpy(), [0.5, 0.4])

    with pytest.raises(ValueError, match="negative"):
        combine_sampling_uncertainty(-0.1, 0.2)


def test_cochran_grubbs_and_dixon_outlier_tests():
    # Cochran's test: 4 groups, group index 2 has inflated variance
    groups = [
        [10.0, 10.1, 9.9, 10.0],
        [10.2, 10.1, 10.3, 10.2],
        [10.0, 13.5, 6.5, 10.1],
        [9.8, 9.9, 9.7, 9.8],
    ]
    c_res = cochran_test(groups, alpha=0.05)
    assert c_res.is_outlier is True
    assert c_res.flagged_index == 2
    assert c_res.p_value is not None and c_res.p_value < 0.05

    clean_groups = [
        [10.0, 10.1, 9.9],
        [10.2, 10.1, 10.3],
        [9.9, 10.0, 9.8],
    ]
    assert cochran_test(clean_groups).is_outlier is False

    # Grubbs' test
    vals_out = [10.1, 10.0, 10.2, 9.9, 10.05, 14.8]
    g_res = grubbs_test(vals_out, alpha=0.05)
    assert g_res.is_outlier is True
    assert g_res.flagged_index == 5
    assert g_res.flagged_value == pytest.approx(14.8)
    assert g_res.p_value is not None and g_res.p_value < 0.05

    g_clean = grubbs_test([10.0, 10.1, 9.9, 10.05, 9.95], alpha=0.05)
    assert g_clean.is_outlier is False
    assert g_clean.flagged_index is None

    # One-sided Grubbs tests (alternative='max' and 'min') preserve nominal Type I error
    g_upper = grubbs_test([10.0, 10.1, 9.9, 10.05, 14.8], alpha=0.05, alternative="max")
    assert g_upper.is_outlier is True
    assert g_upper.flagged_index == 4
    g_lower_on_high = grubbs_test([10.0, 10.1, 9.9, 10.05, 14.8], alpha=0.05, alternative="min")
    assert g_lower_on_high.is_outlier is False

    rng = np.random.default_rng(123)
    false_pos = sum(grubbs_test(rng.normal(0.0, 1.0, 6), alpha=0.05, alternative="max").is_outlier for _ in range(2000))
    assert 0.025 <= (false_pos / 2000.0) <= 0.075

    with pytest.warns(DeprecationWarning, match="two_sided=False"):
        grubbs_test([10.0, 10.1, 9.9, 10.05, 14.8], alpha=0.05, two_sided=False)

    # Dixon Q test (Rorabacher N=5 at alpha=0.05 -> q_crit = 0.710)
    d_vals = [10.0, 10.2, 10.1, 10.3, 12.5]
    d_res = dixon_q_test(d_vals, alpha=0.05)
    assert d_res.critical_value == pytest.approx(0.710)
    expected_q = (12.5 - 10.3) / (12.5 - 10.0)
    assert d_res.statistic == pytest.approx(expected_q)
    assert d_res.is_outlier is True
    assert d_res.flagged_index == 4
    assert d_res.flagged_value == pytest.approx(12.5)
    assert d_res.p_value is None

    d_clean = dixon_q_test([10.0, 10.1, 10.2, 10.3, 10.4], alpha=0.05)
    assert d_clean.is_outlier is False

    with pytest.raises(ValueError, match="3 <= N <= 10"):
        dixon_q_test([1.0, 2.0])
    with pytest.raises(ValueError, match="3 <= N <= 10"):
        dixon_q_test(list(range(11)))
    with pytest.raises(ValueError, match="alpha must be one of"):
        dixon_q_test([1.0, 2.0, 3.0], alpha=0.025)
