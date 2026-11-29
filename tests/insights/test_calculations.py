"""Exhaustive Phase 4.2 tests for the pure insight calculations."""

from decimal import Decimal

import pytest

from apps.insights import calculations


class TestPctChange:
    def test_normal_increase_returns_positive_percent(self):
        result = calculations.pct_change(110, 100)

        assert isinstance(result, float)
        assert result == pytest.approx(10.0)

    def test_negative_change_is_allowed(self):
        assert calculations.pct_change(90, 100) == pytest.approx(-10.0)

    def test_decimal_inputs_keep_precision(self):
        result = calculations.pct_change(Decimal("110.50"), Decimal("100.00"))

        assert result == pytest.approx(10.5)

    @pytest.mark.parametrize("previous", [0, Decimal("0"), 0.0])
    def test_previous_zero_returns_none(self, previous):
        assert calculations.pct_change(100, previous) is None

    @pytest.mark.parametrize(
        ("current", "previous"),
        [
            (None, 100),
            (100, None),
            ("", "100"),
            ("100", "not-a-number"),
        ],
    )
    def test_missing_or_non_numeric_history_returns_none(self, current, previous):
        assert calculations.pct_change(current, previous) is None


class TestSpread:
    def test_single_price_is_zero(self):
        assert calculations.spread([Decimal("2500")]) == Decimal("0.00")

    def test_empty_inputs_are_none_safe_and_documented(self):
        assert calculations.spread([]) == Decimal("0.00")
        assert calculations.spread(None) == Decimal("0.00")

        doc = (calculations.spread.__doc__ or "").lower()
        assert "empty" in doc
        assert "none" in doc

    def test_highest_minus_lowest_ignores_null_cells(self):
        prices = ["2500.50", None, "", 2700, Decimal("2600.25")]

        assert calculations.spread(prices) == Decimal("199.50")

    def test_negative_price_is_rejected(self):
        with pytest.raises(ValueError, match="cannot be negative"):
            calculations.spread([100, -1])


class TestVolatility:
    def test_identical_series_has_zero_volatility(self):
        assert calculations.volatility([100, 100, 100]) == 0.0

    def test_population_std_dev_divided_by_mean(self):
        series = [Decimal("100"), Decimal("110")]

        # Population std dev = 5, mean = 105.
        assert calculations.volatility(series) == pytest.approx(5 / 105)

    def test_fewer_than_two_points_returns_none(self):
        assert calculations.volatility([100]) is None
        assert calculations.volatility([]) is None
        assert calculations.volatility(None) is None

    def test_zero_mean_returns_none(self):
        assert calculations.volatility([0, 0]) is None


class TestSellSignal:
    def test_ratio_above_threshold(self):
        result = calculations.sell_signal(106, 100, 7)

        assert result["code"] == "above"
        assert result["ratio"] == pytest.approx(1.06)
        assert result["message"].endswith("Not financial advice.")

    def test_ratio_below_threshold(self):
        result = calculations.sell_signal(94, 100, 7)

        assert result["code"] == "below"
        assert result["ratio"] == pytest.approx(0.94)
        assert result["message"].endswith("Not financial advice.")

    def test_ratio_near_average(self):
        result = calculations.sell_signal(100, 100, 7)

        assert result["code"] == "near"
        assert result["ratio"] == pytest.approx(1.0)
        assert result["message"].endswith("Not financial advice.")

    @pytest.mark.parametrize("days", [0, 3, 6])
    def test_insufficient_history(self, days):
        result = calculations.sell_signal(106, 100, days)

        assert result["code"] == "insufficient"
        assert result["ratio"] is None
        assert result["message"].endswith("Not financial advice.")

    @pytest.mark.parametrize(
        ("latest", "expected_code"),
        [
            (105, "above"),  # inclusive upper boundary
            (104.99, "near"),
            (95, "below"),  # inclusive lower boundary
            (95.01, "near"),
        ],
    )
    def test_boundaries_are_inclusive(self, latest, expected_code):
        assert calculations.sell_signal(latest, 100, 7)["code"] == expected_code

    @pytest.mark.parametrize("baseline", [None, 0, ""])
    def test_missing_or_zero_baseline_is_insufficient(self, baseline):
        result = calculations.sell_signal(106, baseline, 30)

        assert result["code"] == "insufficient"
        assert result["ratio"] is None

    @pytest.mark.parametrize("days", [None, "7", -1, True])
    def test_invalid_history_length_is_rejected(self, days):
        with pytest.raises(ValueError, match="days_of_history"):
            calculations.sell_signal(106, 100, days)


class TestMspGap:
    @pytest.mark.parametrize(
        ("modal", "msp", "expected_pct", "expected_status"),
        [
            (103, 100, 3.0, "above"),
            (97, 100, -3.0, "below"),
            (100, 100, 0.0, "near"),
            (102, 100, 2.0, "near"),  # inclusive upper boundary
            (98, 100, -2.0, "near"),  # inclusive lower boundary
        ],
    )
    def test_gap_and_status(self, modal, msp, expected_pct, expected_status):
        result = calculations.msp_gap(modal, msp)

        assert isinstance(result["pct"], float)
        assert result["pct"] == pytest.approx(expected_pct)
        assert result["status"] == expected_status

    @pytest.mark.parametrize(
        ("modal", "msp"),
        [
            (100, None),
            (None, 100),
            (100, 0),
            ("", 100),
        ],
    )
    def test_missing_values_are_handled_neutrally(self, modal, msp):
        assert calculations.msp_gap(modal, msp) == {"pct": None, "status": "near"}


class TestBestMarkets:
    @pytest.fixture
    def markets(self):
        return [
            {"name": "Nashik APMC", "district": "Nashik", "modal": "3000"},
            {"name": "Pune APMC", "district": "Pune", "modal": Decimal("3200")},
            {"name": "Delhi APMC", "district": "Delhi", "modal": 3400},
            {"name": "Unpriced APMC", "district": "Delhi", "modal": None},
        ]

    def test_ranking_transport_total_and_gain(self, markets):
        ranked = calculations.best_markets(markets, 2, "Pune", 100)

        # Delhi keeps 3300, Pune pays no transport and keeps 3200, Nashik keeps 2900.
        assert [row["name"] for row in ranked] == [
            "Delhi APMC",
            "Pune APMC",
            "Nashik APMC",
        ]
        assert [row["net_per_qtl"] for row in ranked] == [
            Decimal("3300.00"),
            Decimal("3200.00"),
            Decimal("2900.00"),
        ]
        assert [row["total"] for row in ranked] == [
            Decimal("6600.00"),
            Decimal("6400.00"),
            Decimal("5800.00"),
        ]
        assert [row["gain_vs_local"] for row in ranked] == [
            Decimal("100.00"),
            Decimal("0.00"),
            Decimal("-300.00"),
        ]
        assert ranked[0]["transport_per_qtl"] == Decimal("100.00")
        assert ranked[1]["transport_per_qtl"] == Decimal("0.00")
        assert ranked[1]["is_local"] is True

    def test_own_district_comparison_is_case_insensitive(self, markets):
        ranked = calculations.best_markets(markets, 1, "pune", 100)

        assert ranked[1]["name"] == "Pune APMC"
        assert ranked[1]["transport_per_qtl"] == Decimal("0.00")

    def test_no_local_market_has_no_gain_baseline(self, markets):
        ranked = calculations.best_markets(markets, 1, "Kolkata", 50)

        assert all(row["gain_vs_local"] is None for row in ranked)
        assert all("no local baseline" in row["note"] for row in ranked)
        assert ranked[0]["net_per_qtl"] == Decimal("3350.00")

    def test_multiple_local_markets_use_best_local_modal(self, markets):
        markets = [*markets, {"name": "Local-2", "district": "Pune", "modal": 3100}]

        ranked = calculations.best_markets(markets, 1, "Pune", 100)
        by_name = {row["name"]: row for row in ranked}

        assert by_name["Pune APMC"]["gain_vs_local"] == Decimal("0.00")
        assert by_name["Local-2"]["gain_vs_local"] == Decimal("-100.00")
        assert "best local modal price" in by_name["Local-2"]["note"]

    def test_distance_rate_overrides_the_flat_estimate(self, markets):
        rows = [
            {**market, "distance_km": 100 if market["name"] == "Delhi APMC" else 50}
            for market in markets
        ]
        ranked = calculations.best_markets(rows, 1, "Pune", 100, rate_per_qtl_km=2)
        by_name = {row["name"]: row for row in ranked}

        assert by_name["Delhi APMC"]["transport_per_qtl"] == Decimal("200.00")
        assert by_name["Delhi APMC"]["transport_basis"] == "distance"
        assert by_name["Delhi APMC"]["distance_km"] == Decimal("100.00")
        assert by_name["Delhi APMC"]["net_per_qtl"] == Decimal("3200.00")
        assert by_name["Nashik APMC"]["transport_per_qtl"] == Decimal("100.00")
        assert by_name["Pune APMC"]["transport_basis"] == "local"
        assert by_name["Pune APMC"]["transport_per_qtl"] == Decimal("0.00")

    def test_missing_distance_uses_the_flat_estimate(self, markets):
        rows = [{**market, "distance_km": None} for market in markets]
        ranked = calculations.best_markets(rows, 1, "Pune", 75, rate_per_qtl_km=2)

        delhi = next(row for row in ranked if row["name"] == "Delhi APMC")
        assert delhi["transport_per_qtl"] == Decimal("75.00")
        assert delhi["transport_basis"] == "flat"

    def test_invalid_quantity_or_transport_is_rejected(self, markets):
        with pytest.raises(ValueError, match="quantity_qtl"):
            calculations.best_markets(markets, 0, "Pune", 100)
        with pytest.raises(ValueError, match="quantity_qtl"):
            calculations.best_markets(markets, "abc", "Pune", 100)
        with pytest.raises(ValueError, match="transport_cost_per_qtl"):
            calculations.best_markets(markets, 1, "Pune", -1)
        with pytest.raises(ValueError, match="transport_cost_per_qtl"):
            calculations.best_markets(markets, 1, "Pune", "abc")

    def test_invalid_distance_inputs_are_rejected(self, markets):
        with pytest.raises(ValueError, match="rate_per_qtl_km"):
            calculations.best_markets(markets, 1, "Pune", 100, rate_per_qtl_km=-1)
        with pytest.raises(ValueError, match="distance_km"):
            calculations.best_markets(
                [{**markets[0], "distance_km": 5000}], 1, "Pune", 100, rate_per_qtl_km=2
            )
