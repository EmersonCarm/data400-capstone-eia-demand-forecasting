import unittest

from capstone import sign_test as module


def rows(model, errors):
    return [{"model_id": model, "target_month": f"2024-{i + 1:02d}", "absolute_error_cents_per_kwh": e}
            for i, e in enumerate(errors)]


class SignTestTest(unittest.TestCase):
    def test_counts_wins_and_p_value(self):
        errors = rows("ridge", [1] * 7 + [3] * 3) + rows("base", [2] * 10)
        wins, months, p = module.sign_test(errors, "ridge", "base")
        self.assertEqual((wins, months), (7, 10))
        self.assertAlmostEqual(p, 0.34375)

    def test_rejects_different_months(self):
        errors = rows("ridge", [1, 2]) + rows("base", [1])
        with self.assertRaises(ValueError):
            module.sign_test(errors, "ridge", "base")


if __name__ == "__main__":
    unittest.main()
