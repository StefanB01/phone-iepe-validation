from __future__ import annotations

import unittest

import numpy as np

from tools.measurement_signal import (
    agreement_metrics,
    fit_kabsch,
    magnitude_squared_coherence,
    zero_phase_fir_highpass,
)


class SignalTests(unittest.TestCase):
    def test_highpass_removes_gravity_without_shifting_peak(self) -> None:
        rate = 300.0
        time = np.arange(3000) / rate
        dynamic = np.sin(2 * np.pi * 3 * time)
        values = np.column_stack((dynamic + 4, dynamic - 2, dynamic + 9.80665))
        filtered = zero_phase_fir_highpass(values, rate, 0.4)
        center = slice(600, -600)
        self.assertLess(abs(float(filtered[center, 2].mean())), 0.01)
        self.assertGreater(np.corrcoef(dynamic[center], filtered[center, 0])[0, 1], 0.999)

    def test_kabsch_recovers_rotation_and_bias(self) -> None:
        rng = np.random.default_rng(12)
        candidate = rng.normal(size=(500, 3))
        angle = np.deg2rad(23)
        rotation = np.array([
            [np.cos(angle), -np.sin(angle), 0],
            [np.sin(angle), np.cos(angle), 0],
            [0, 0, 1],
        ])
        bias = np.array([0.2, -0.4, 0.1])
        reference = candidate @ rotation.T + bias
        fit = fit_kabsch(reference, candidate)
        np.testing.assert_allclose(fit.rotation, rotation, atol=1e-12)
        np.testing.assert_allclose(fit.bias, bias, atol=1e-12)
        np.testing.assert_allclose(fit.apply(candidate), reference, atol=1e-12)
        self.assertAlmostEqual(float(np.linalg.det(fit.rotation)), 1.0, places=12)

    def test_metrics_and_coherence(self) -> None:
        rate = 100.0
        time = np.arange(1000) / rate
        reference = np.sin(2 * np.pi * 5 * time)
        candidate = 1.2 * reference + 0.3
        metrics = agreement_metrics(reference, candidate)
        self.assertAlmostEqual(metrics["pearson_r"], 1.0, places=12)
        self.assertLess(metrics["lin_ccc"], 1.0)
        frequencies, coherence = magnitude_squared_coherence(reference, candidate, rate)
        index = int(np.argmin(np.abs(frequencies - 5)))
        self.assertGreater(coherence[index], 0.999)


if __name__ == "__main__":
    unittest.main()
