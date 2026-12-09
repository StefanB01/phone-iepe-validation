"""Dependency-light signal processing and agreement metrics."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


def _fft_convolve_same(signal: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    full_size = signal.size + kernel.size - 1
    fft_size = 1 << (full_size - 1).bit_length()
    full = np.fft.irfft(np.fft.rfft(signal, fft_size) * np.fft.rfft(kernel, fft_size), fft_size)[:full_size]
    start = (kernel.size - 1) // 2
    return full[start : start + signal.size]


def zero_phase_fir_highpass(
    values: np.ndarray,
    sample_rate_hz: float,
    cutoff_hz: float = 0.4,
    transition_seconds: float = 4.0,
) -> np.ndarray:
    """Remove slow/DC content with a symmetric zero-phase high-pass FIR.

    No resampling is performed.  Reflection padding prevents the artificial
    start/end transients caused by zero padding.
    """
    data = np.asarray(values, dtype=float)
    if data.ndim == 1:
        data = data[:, None]
    if data.ndim != 2 or data.shape[0] < 10:
        raise ValueError("values must contain at least 10 rows")
    if not 0 < cutoff_hz < sample_rate_hz / 2:
        raise ValueError("cutoff must be between zero and Nyquist")
    taps = max(31, int(round(sample_rate_hz * transition_seconds)))
    if taps % 2 == 0:
        taps += 1
    # Keep padding valid even for short captures.
    taps = min(taps, max(5, 2 * (data.shape[0] - 2) + 1))
    if taps % 2 == 0:
        taps -= 1
    center = np.arange(taps, dtype=float) - (taps - 1) / 2
    lowpass = 2 * cutoff_hz / sample_rate_hz * np.sinc(2 * cutoff_hz / sample_rate_hz * center)
    lowpass *= np.blackman(taps)
    lowpass /= lowpass.sum()
    highpass = -lowpass
    highpass[taps // 2] += 1.0
    pad = taps // 2
    result = np.empty_like(data)
    for axis in range(data.shape[1]):
        padded = np.pad(data[:, axis], pad, mode="reflect")
        filtered = _fft_convolve_same(padded, highpass)
        result[:, axis] = filtered[pad:-pad] if pad else filtered
    return result if np.asarray(values).ndim == 2 else result[:, 0]


@dataclass(frozen=True)
class RigidCalibration:
    rotation: np.ndarray
    bias: np.ndarray

    def apply(self, candidate: np.ndarray) -> np.ndarray:
        values = np.asarray(candidate, dtype=float)
        return values @ self.rotation.T + self.bias


def fit_kabsch(reference: np.ndarray, candidate: np.ndarray) -> RigidCalibration:
    """Fit ``reference ~= R*candidate + bias`` with R constrained to SO(3)."""
    ref = np.asarray(reference, dtype=float)
    src = np.asarray(candidate, dtype=float)
    if ref.shape != src.shape or ref.ndim != 2 or ref.shape[1] != 3 or ref.shape[0] < 3:
        raise ValueError("reference and candidate must both have shape N x 3")
    ref_center = ref.mean(axis=0)
    src_center = src.mean(axis=0)
    covariance = (src - src_center).T @ (ref - ref_center)
    u, _, vt = np.linalg.svd(covariance)
    rotation = vt.T @ u.T
    if np.linalg.det(rotation) < 0:
        vt[-1, :] *= -1
        rotation = vt.T @ u.T
    bias = ref_center - src_center @ rotation.T
    return RigidCalibration(rotation=rotation, bias=bias)


def pearson(left: np.ndarray, right: np.ndarray) -> float:
    x = np.asarray(left, dtype=float)
    y = np.asarray(right, dtype=float)
    if x.size != y.size or x.size < 3:
        return float("nan")
    x = x - x.mean()
    y = y - y.mean()
    denominator = math.sqrt(float(x @ x * (y @ y)))
    return float(x @ y / denominator) if denominator > np.finfo(float).eps else float("nan")


def agreement_metrics(reference: np.ndarray, candidate: np.ndarray) -> dict[str, float]:
    ref = np.asarray(reference, dtype=float)
    value = np.asarray(candidate, dtype=float)
    if ref.shape != value.shape or ref.ndim != 1 or ref.size < 3:
        raise ValueError("metrics require equal one-dimensional arrays")
    difference = value - ref
    mean_ref, mean_value = float(ref.mean()), float(value.mean())
    var_ref, var_value = float(ref.var()), float(value.var())
    covariance = float(np.mean((ref - mean_ref) * (value - mean_value)))
    ccc_denominator = var_ref + var_value + (mean_ref - mean_value) ** 2
    bias = float(difference.mean())
    difference_sd = float(difference.std(ddof=1))
    rmse = float(np.sqrt(np.mean(difference**2)))
    return {
        "pearson_r": pearson(ref, value),
        "lin_ccc": 2 * covariance / ccc_denominator if ccc_denominator > np.finfo(float).eps else float("nan"),
        "rmse_m_s2": rmse,
        "nrmse_std": rmse / math.sqrt(var_ref) if var_ref > np.finfo(float).eps else float("nan"),
        "bland_altman_bias_m_s2": bias,
        "bland_altman_lower_95_m_s2": bias - 1.96 * difference_sd,
        "bland_altman_upper_95_m_s2": bias + 1.96 * difference_sd,
    }


def magnitude_squared_coherence(
    reference: np.ndarray,
    candidate: np.ndarray,
    sample_rate_hz: float,
    segment_samples: int = 256,
) -> tuple[np.ndarray, np.ndarray]:
    """Welch magnitude-squared coherence using only NumPy."""
    x = np.asarray(reference, dtype=float)
    y = np.asarray(candidate, dtype=float)
    if x.shape != y.shape or x.ndim != 1:
        raise ValueError("coherence requires equal one-dimensional arrays")
    nperseg = min(int(segment_samples), x.size)
    if nperseg < 8:
        raise ValueError("at least 8 samples are required")
    step = max(1, nperseg // 2)
    starts = list(range(0, x.size - nperseg + 1, step))
    if not starts:
        starts = [0]
    window = np.hanning(nperseg)
    pxx = np.zeros(nperseg // 2 + 1, dtype=float)
    pyy = np.zeros_like(pxx)
    pxy = np.zeros(pxx.size, dtype=complex)
    for start in starts:
        xs = (x[start : start + nperseg] - x[start : start + nperseg].mean()) * window
        ys = (y[start : start + nperseg] - y[start : start + nperseg].mean()) * window
        xf = np.fft.rfft(xs)
        yf = np.fft.rfft(ys)
        pxx += np.abs(xf) ** 2
        pyy += np.abs(yf) ** 2
        pxy += xf * np.conjugate(yf)
    denominator = pxx * pyy
    coherence = np.divide(np.abs(pxy) ** 2, denominator, out=np.zeros_like(pxx), where=denominator > 0)
    return np.fft.rfftfreq(nperseg, 1.0 / sample_rate_hz), np.clip(coherence, 0.0, 1.0)
