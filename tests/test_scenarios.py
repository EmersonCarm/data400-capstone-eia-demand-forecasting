import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone.scenarios import annual_energy, facility_demand_scenario


class FacilityDemandScenarioTests(unittest.TestCase):
    def test_project_plan_example(self):
        scenario = facility_demand_scenario(100, 0.7, start_month="2027-01", months=12)
        self.assertTrue(np.allclose(scenario.average_power_mw, 70))
        self.assertAlmostEqual(scenario.energy_mwh.sum(), 613_200)

    def test_it_capacity_applies_pue_once(self):
        it = facility_demand_scenario(100, 0.5, basis="it", pue=1.3, months=1)
        self.assertAlmostEqual(it.average_power_mw.iloc[0], 65)
        with self.assertRaises(ValueError):
            facility_demand_scenario(100, 0.5, basis="facility", pue=1.3)
        with self.assertRaises(ValueError):
            facility_demand_scenario(100, 0.5, basis="it")

    def test_linear_ramp_and_partial_years(self):
        scenario = facility_demand_scenario(80, 1.0, start_month="2027-11", ramp_months=4, months=6)
        self.assertEqual(list(scenario.online_share), [0.25, 0.5, 0.75, 1.0, 1.0, 1.0])
        years = annual_energy(scenario)
        self.assertEqual(list(years.months), [2, 4])
        self.assertFalse(years.complete_year.any())

    def test_leap_february_hours(self):
        scenario = facility_demand_scenario(10, 1.0, start_month="2028-02", months=1)
        self.assertEqual(scenario.hours.iloc[0], 29 * 24)

    def test_rejects_invalid_assumptions(self):
        for kwargs in (dict(capacity_mw=0, utilization=0.5), dict(capacity_mw=10, utilization=1.2),
                       dict(capacity_mw=10, utilization=0.5, ramp_months=-1),
                       dict(capacity_mw=10, utilization=0.5, months=0),
                       dict(capacity_mw=10, utilization=0.5, basis="campus")):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                facility_demand_scenario(**kwargs)


if __name__ == "__main__":
    unittest.main()
