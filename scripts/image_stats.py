#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: shared display-free image statistics for screenshot, RT-dump and AOV
#    gates. Distribution, difference, coverage, spatial and temporal metrics
#    use declared units and fixed scales; radiance gates must bound residuals
#    against an independently measured oracle noise floor.
"""Reusable image statistics with explicit units and strict JSON reports."""

from dataclasses import asdict, dataclass
import argparse
import json
import math
from pathlib import Path
import unittest

import numpy as np
from PIL import Image


SCHEMA = 1
DEFAULT_LUMA = (0.2126, 0.7152, 0.0722)


@dataclass(frozen=True)
class ImageSpec:
    """Declared units, channel names and fixed analysis scales."""

    channels: tuple[str, ...] | None = None
    domain: str = "linear-rgb"
    histogram_bounds: tuple[float, float] = (-1.0, 1.0)
    black_cut: float = 0.0
    clip_low: float | None = None
    clip_high: float | None = None
    saturation_cut: float = 0.1
    data_range: float | None = None
    luma_weights: tuple[float, float, float] = DEFAULT_LUMA

    def __post_init__(self):
        low, high = self.histogram_bounds
        if not math.isfinite(low) or not math.isfinite(high) or low >= high:
            raise ValueError("histogram_bounds must be finite and increasing")
        if self.clip_low is not None and self.clip_high is not None:
            if self.clip_low >= self.clip_high:
                raise ValueError("clip_low must be below clip_high")
        if self.data_range is not None and self.data_range <= 0.0:
            raise ValueError("data_range must be positive")
        if len(self.luma_weights) != 3:
            raise ValueError("luma_weights must have three entries")

    @classmethod
    def display8(cls, channels=None):
        return cls(
            channels=channels, domain="display-code",
            histogram_bounds=(-0.5, 255.5), black_cut=0.0,
            clip_low=0.0, clip_high=255.0, data_range=255.0)

    @classmethod
    def linear(cls, channels=None, bounds=(-1.0, 1.0), data_range=None):
        return cls(
            channels=channels, domain="linear-rgb",
            histogram_bounds=bounds, data_range=data_range)


def _default_channels(count):
    if count == 1:
        return ("Y",)
    if count == 3:
        return ("R", "G", "B")
    if count == 4:
        return ("R", "G", "B", "A")
    return tuple(f"C{index}" for index in range(count))


def _prepare(image, spec):
    array = np.asarray(image, dtype=np.float64)
    if array.ndim == 2:
        array = array[:, :, None]
    if array.ndim != 3 or array.shape[0] == 0 or array.shape[1] == 0:
        raise ValueError("image must be nonempty (H,W) or (H,W,C)")
    if array.shape[2] < 1:
        raise ValueError("image needs at least one channel")
    labels = tuple(spec.channels or _default_channels(array.shape[2]))
    if len(labels) != array.shape[2]:
        raise ValueError("channel labels do not match image channels")
    return array, labels


def _mask(mask, shape):
    if mask is None:
        return np.ones(shape, dtype=bool)
    result = np.asarray(mask)
    if result.shape != shape:
        raise ValueError("mask shape does not match image")
    return result.astype(bool, copy=False)


def _finite_selected(array, mask):
    values = array[mask]
    if values.size and not np.isfinite(values).all():
        raise ValueError("non-finite sample inside the selected mask")
    return values


def _histogram(values, bounds):
    low, high = bounds
    edges = np.linspace(low, high, 257)
    counts, _ = np.histogram(values, bins=edges)
    under = int(np.count_nonzero(values < low))
    over = int(np.count_nonzero(values > high))
    return counts.astype(np.int64), under, over


def _entropy(counts, under, over):
    mass = np.concatenate(([under], counts, [over])).astype(np.float64)
    total = mass.sum()
    if total <= 0.0:
        return None
    probability = mass[mass > 0.0] / total
    return float(-(probability * np.log2(probability)).sum())


def _channel_summary(values, spec):
    count = int(values.size)
    mean = float(values.mean())
    rms = float(np.sqrt(np.mean(values * values)))
    quantiles = np.percentile(values, [1, 50, 95, 99])
    counts, under, over = _histogram(values, spec.histogram_bounds)
    report = {
        "count": count,
        "mean": mean,
        "std": float(values.std()),
        "rms": rms,
        "min": float(values.min()),
        "max": float(values.max()),
        "p01": float(quantiles[0]),
        "p50": float(quantiles[1]),
        "p95": float(quantiles[2]),
        "p99": float(quantiles[3]),
        "black_fraction": float((values <= spec.black_cut).mean()),
        "histogram": {
            "bins": 256,
            "counts": counts.tolist(),
            "underflow": under,
            "overflow": over,
        },
        "entropy_bits": _entropy(counts, under, over),
    }
    if spec.clip_low is not None:
        report["clip_low_fraction"] = float((values < spec.clip_low).mean())
    if spec.clip_high is not None:
        report["clip_high_fraction"] = float((values > spec.clip_high).mean())
    return report


def _rgb_extras(array, labels, spec, mask):
    if len(labels) < 3 or labels[:3] != ("R", "G", "B"):
        return {}
    rgb = array[:, :, :3]
    maximum = rgb.max(axis=2)
    minimum = rgb.min(axis=2)
    saturation = np.zeros_like(maximum)
    lit = maximum > 0.0
    saturation[lit] = (maximum[lit] - minimum[lit]) / maximum[lit]
    result = {
        "rgb_black_fraction": float(
            (rgb.max(axis=2)[mask] <= spec.black_cut).mean()),
        "saturation_fraction": float(
            (saturation[mask] > spec.saturation_cut).mean()),
    }
    if spec.clip_high is not None:
        result["rgb_clipped_fraction"] = float(
            (rgb[mask] >= spec.clip_high).any(axis=1).mean())
    return result


def summarize(image, *, spec=None, mask=None):
    """Distribution statistics for one image or AOV."""
    spec = spec or ImageSpec()
    array, labels = _prepare(image, spec)
    selected = _mask(mask, array.shape[:2])
    count = int(selected.sum())
    base = {
        "schema": SCHEMA,
        "domain": spec.domain,
        "channels": list(labels),
        "spec": asdict(spec),
        "pixels": count,
        "excluded_pixels": int(selected.size - count),
    }
    if count == 0:
        base.update({"available": False, "reason": "empty mask"})
        return base
    values = _finite_selected(array, selected)
    channels = {}
    for index, label in enumerate(labels):
        channel = array[:, :, index][selected]
        channels[label] = _channel_summary(channel, spec)
    pooled = _channel_summary(values.reshape(-1), spec)
    result = dict(base)
    result.update({"available": True, "channel_stats": channels,
                   "pooled": pooled})
    result.update(_rgb_extras(array, labels, spec, selected))
    return result


def coverage_stats(actual_mask, reference_mask, *, roi=None):
    """Coverage XOR/IoU before any pixel-intersection comparison."""
    actual = np.asarray(actual_mask, dtype=bool)
    reference = np.asarray(reference_mask, dtype=bool)
    if actual.shape != reference.shape:
        raise ValueError("coverage masks must have matching shapes")
    region = _mask(roi, actual.shape)
    actual = actual & region
    reference = reference & region
    intersection = int((actual & reference).sum())
    actual_only = int((actual & ~reference).sum())
    reference_only = int((reference & ~actual).sum())
    union = intersection + actual_only + reference_only
    roi_count = int(region.sum())
    xor = actual_only + reference_only
    return {
        "schema": SCHEMA,
        "available": roi_count > 0,
        "roi_pixels": roi_count,
        "actual_pixels": int(actual.sum()),
        "reference_pixels": int(reference.sum()),
        "union": union,
        "intersection": intersection,
        "actual_only": actual_only,
        "reference_only": reference_only,
        "xor": xor,
        "xor_over_union": None if union == 0 else xor / union,
        "xor_over_roi": None if roi_count == 0 else xor / roi_count,
        "iou": None if union == 0 else intersection / union,
    }


def _histogram_emd(actual, reference, spec):
    a_counts, a_under, a_over = _histogram(actual, spec.histogram_bounds)
    r_counts, r_under, r_over = _histogram(reference, spec.histogram_bounds)
    a_mass = a_counts.astype(np.float64)
    r_mass = r_counts.astype(np.float64)
    a_mass[0] += a_under
    a_mass[-1] += a_over
    r_mass[0] += r_under
    r_mass[-1] += r_over
    a_total = a_mass.sum()
    r_total = r_mass.sum()
    if a_total <= 0.0 or r_total <= 0.0:
        return None
    a_cdf = np.cumsum(a_mass) / a_total
    r_cdf = np.cumsum(r_mass) / r_total
    width = (spec.histogram_bounds[1] - spec.histogram_bounds[0]) / 256.0
    return float(np.abs(a_cdf - r_cdf).sum() * width)


def _threshold_rows(delta, thresholds):
    absolute = np.abs(delta)
    rows = {}
    for cut in thresholds:
        rows[format(float(cut), ".12g")] = {
            "count": int((absolute > cut).sum()),
            "fraction": float((absolute > cut).mean()),
        }
    return rows


def _psnr(actual, reference, mask, data_range):
    error = actual[mask] - reference[mask]
    rmse = float(np.sqrt(np.mean(error * error)))
    if rmse == 0.0:
        return {"exact": True, "db": None, "rmse": 0.0}
    return {
        "exact": False,
        "db": float(20.0 * math.log10(data_range / rmse)),
        "rmse": rmse,
    }


def _box_sums(array, window):
    integral = np.zeros(
        (array.shape[0] + 1, array.shape[1] + 1), dtype=np.float64)
    integral[1:, 1:] = array.cumsum(axis=0).cumsum(axis=1)
    return (integral[window:, window:] - integral[:-window, window:]
            - integral[window:, :-window] + integral[:-window, :-window])


def _ssim(actual, reference, mask, data_range, window=7):
    height, width = mask.shape
    if height < window or width < window:
        return {"available": False, "reason": "image smaller than SSIM window"}
    valid_window = _box_sums(mask.astype(np.float64), window) == window * window
    if not valid_window.any():
        return {"available": False, "reason": "no fully valid SSIM window"}
    ones = _box_sums(mask.astype(np.float64), window)
    mean_a = np.divide(
        _box_sums(actual * mask, window), ones,
        out=np.zeros_like(ones), where=valid_window)
    mean_r = np.divide(
        _box_sums(reference * mask, window), ones,
        out=np.zeros_like(ones), where=valid_window)
    var_a = np.divide(
        _box_sums(actual * actual * mask, window), ones,
        out=np.zeros_like(ones), where=valid_window) - mean_a * mean_a
    var_r = np.divide(
        _box_sums(reference * reference * mask, window), ones,
        out=np.zeros_like(ones), where=valid_window) - mean_r * mean_r
    covariance = np.divide(
        _box_sums(actual * reference * mask, window), ones,
        out=np.zeros_like(ones), where=valid_window) - mean_a * mean_r
    var_a = np.maximum(var_a, 0.0)
    var_r = np.maximum(var_r, 0.0)
    c1 = (0.01 * data_range) ** 2
    c2 = (0.03 * data_range) ** 2
    numerator = (2.0 * mean_a * mean_r + c1) * (2.0 * covariance + c2)
    denominator = ((mean_a * mean_a + mean_r * mean_r + c1)
                   * (var_a + var_r + c2))
    ssim_map = numerator / denominator
    chosen = ssim_map[valid_window]
    chosen = chosen[np.isfinite(chosen)]
    if chosen.size == 0:
        return {"available": False, "reason": "SSIM produced no finite samples"}
    return {
        "available": True,
        "count": int(chosen.size),
        "mean": float(chosen.mean()),
        "p05": float(np.percentile(chosen, 5)),
        "min": float(chosen.min()),
        "max": float(chosen.max()),
    }


def compare(actual, reference, *, spec=None, mask=None, thresholds=(),
            coverage=None, perceptual=False):
    """Difference statistics for aligned actual/reference images."""
    spec = spec or ImageSpec()
    actual_array, labels = _prepare(actual, spec)
    reference_array, reference_labels = _prepare(reference, spec)
    if labels != reference_labels or actual_array.shape != reference_array.shape:
        raise ValueError("actual and reference must have matching channels")
    selected = _mask(mask, actual_array.shape[:2])
    coverage_report = None
    if coverage is not None:
        coverage_report = coverage_stats(
            coverage[0], coverage[1], roi=selected)
    count = int(selected.sum())
    base = {
        "schema": SCHEMA,
        "domain": spec.domain,
        "channels": list(labels),
        "spec": asdict(spec),
        "pixels": count,
        "excluded_pixels": int(selected.size - count),
        "thresholds": [float(cut) for cut in thresholds],
        "coverage": coverage_report,
    }
    if count == 0:
        base.update({"available": False, "reason": "empty mask"})
        return base
    _finite_selected(actual_array, selected)
    _finite_selected(reference_array, selected)
    delta = actual_array - reference_array
    channels = {}
    for index, label in enumerate(labels):
        a_channel = actual_array[:, :, index]
        r_channel = reference_array[:, :, index]
        d_channel = delta[:, :, index][selected]
        absolute = np.abs(d_channel)
        rows = _threshold_rows(d_channel, thresholds)
        median = _histogram_emd(a_channel[selected], r_channel[selected], spec)
        channels[label] = {
            "count": int(d_channel.size),
            "signed_mean": float(d_channel.mean()),
            "mae": float(absolute.mean()),
            "rmse": float(np.sqrt(np.mean(d_channel * d_channel))),
            "p95": float(np.percentile(absolute, 95)),
            "p99": float(np.percentile(absolute, 99)),
            "max": float(absolute.max()),
            "thresholds": rows,
            "histogram_emd": median,
        }
    pooled = delta[selected].reshape(-1)
    pooled_abs = np.abs(pooled)
    pooled_row = {
        "count": int(pooled.size),
        "signed_mean": float(pooled.mean()),
        "mae": float(pooled_abs.mean()),
        "rmse": float(np.sqrt(np.mean(pooled * pooled))),
        "p95": float(np.percentile(pooled_abs, 95)),
        "p99": float(np.percentile(pooled_abs, 99)),
        "max": float(pooled_abs.max()),
        "thresholds": _threshold_rows(pooled, thresholds),
    }
    threshold_pixels = {}
    for cut in thresholds:
        any_channel = np.any(np.abs(delta) > cut, axis=2)
        threshold_pixels[format(float(cut), ".12g")] = {
            "count": int(any_channel[selected].sum()),
            "fraction": float(any_channel[selected].mean()),
        }
    result = dict(base)
    result.update({
        "available": True,
        "channel_stats": channels,
        "pooled": pooled_row,
        "threshold_pixels": threshold_pixels,
    })
    if perceptual:
        if spec.data_range is None:
            result["perceptual"] = {
                "available": False, "reason": "data_range is required"}
        else:
            per_channel = {}
            for index, label in enumerate(labels):
                a_channel = actual_array[:, :, index]
                r_channel = reference_array[:, :, index]
                per_channel[label] = {
                    "psnr": _psnr(a_channel, r_channel, selected,
                                  spec.data_range),
                    "ssim": _ssim(a_channel, r_channel, selected,
                                  spec.data_range),
                }
            result["perceptual"] = {
                "available": True,
                "data_range": spec.data_range,
                "channels": per_channel,
                "pooled_psnr": _psnr(
                    actual_array, reference_array, selected, spec.data_range),
            }
    return result


def _axis_energy(gradient, valid):
    values = gradient[valid]
    if values.size == 0:
        return None
    return float(np.mean(values * values))


def _banding(means):
    if means.size < 3:
        return None
    return float(np.sqrt(np.mean(np.diff(means, n=2) ** 2)))


def _fft_summary(array, mask, bands):
    if not mask.all():
        return {"available": False,
                "reason": "FFT requires a fully valid crop"}
    height, width = array.shape
    window = np.outer(np.hanning(height), np.hanning(width))
    if not np.any(window):
        window = np.ones((height, width), dtype=np.float64)
    centered = array - array.mean()
    spectrum = np.fft.fft2(centered * window)
    power = np.abs(spectrum) ** 2 / (
        height * width * np.sum(window * window))
    power[0, 0] = 0.0
    frequencies_x = np.fft.fftfreq(width)
    frequencies_y = np.fft.fftfreq(height)
    radial = np.sqrt(frequencies_y[:, None] ** 2
                     + frequencies_x[None, :] ** 2)
    total = float(power.sum())
    rows = []
    for entry in bands:
        if len(entry) == 3:
            name, low, high = entry
        else:
            low, high = entry
            name = f"{low:g}-{high:g}"
        band = (radial >= float(low)) & (radial < float(high))
        energy = float(power[band].sum())
        rows.append({
            "name": str(name),
            "low": float(low),
            "high": float(high),
            "energy": energy,
            "fraction": None if total <= 0.0 else energy / total,
        })
    return {
        "available": True,
        "total_non_dc_power": total,
        "bands": rows,
        "window": "hann",
    }


def spatial(image, *, spec=None, mask=None, window=7, fft_bands=None):
    """Gradient, Laplacian, local-contrast and spectral statistics."""
    spec = spec or ImageSpec()
    array, labels = _prepare(image, spec)
    selected = _mask(mask, array.shape[:2])
    if not selected.any():
        return {"schema": SCHEMA, "available": False, "reason": "empty mask"}
    _finite_selected(array, selected)
    result = {
        "schema": SCHEMA,
        "available": True,
        "domain": spec.domain,
        "channels": list(labels),
        "channel_stats": {},
    }
    for index, label in enumerate(labels):
        channel = array[:, :, index]
        dx = channel[:, 1:] - channel[:, :-1]
        dy = channel[1:, :] - channel[:-1, :]
        valid_dx = selected[:, 1:] & selected[:, :-1]
        valid_dy = selected[1:, :] & selected[:-1, :]
        energy_x = _axis_energy(dx, valid_dx)
        energy_y = _axis_energy(dy, valid_dy)
        if energy_x is not None and energy_y is not None:
            combined = 0.5 * (energy_x + energy_y)
        else:
            combined = energy_x if energy_x is not None else energy_y
        laplacian = (
            -4.0 * channel[1:-1, 1:-1]
            + channel[:-2, 1:-1] + channel[2:, 1:-1]
            + channel[1:-1, :-2] + channel[1:-1, 2:])
        valid_lap = (
            selected[1:-1, 1:-1] & selected[:-2, 1:-1]
            & selected[2:, 1:-1] & selected[1:-1, :-2]
            & selected[1:-1, 2:])
        lap_values = laplacian[valid_lap]
        row_counts = selected.sum(axis=1)
        column_counts = selected.sum(axis=0)
        row_means = np.divide(
            (channel * selected).sum(axis=1), row_counts,
            out=np.zeros_like(row_counts, dtype=np.float64),
            where=row_counts > 0)[row_counts > 0]
        column_means = np.divide(
            (channel * selected).sum(axis=0), column_counts,
            out=np.zeros_like(column_counts, dtype=np.float64),
            where=column_counts > 0)[column_counts > 0]
        channel_stats = {
            "gradient_energy_x": energy_x,
            "gradient_energy_y": energy_y,
            "gradient_energy": combined,
            "laplacian_variance": (
                None if lap_values.size == 0 else float(lap_values.var())),
            "row_banding": _banding(row_means),
            "column_banding": _banding(column_means),
        }
        if window >= 1 and window <= min(channel.shape):
            counts = _box_sums(selected.astype(np.float64), window)
            full = counts == window * window
            if full.any():
                means = _box_sums(channel * selected, window) / counts
                squares = _box_sums(
                    channel * channel * selected, window) / counts
                local_variance = np.maximum(squares - means * means, 0.0)
                local_std = np.sqrt(local_variance)[full]
                channel_stats["local_contrast"] = {
                    "window": int(window),
                    "mean_std": float(local_std.mean()),
                    "p95_std": float(np.percentile(local_std, 95)),
                }
            else:
                channel_stats["local_contrast"] = {
                    "available": False, "reason": "no fully valid window"}
        else:
            channel_stats["local_contrast"] = {
                "available": False, "reason": "window does not fit"}
        if fft_bands is not None:
            channel_stats["fft"] = _fft_summary(channel, selected, fft_bands)
        result["channel_stats"][label] = channel_stats
    return result


def _series_correlation(values, mask, lag):
    left = values[:-lag][:, mask]
    right = values[lag:][:, mask]
    if left.size == 0:
        return None
    left = left.reshape(-1)
    right = right.reshape(-1)
    left = left - left.mean()
    right = right - right.mean()
    denominator = math.sqrt(float(np.sum(left * left))
                            * float(np.sum(right * right)))
    if denominator <= 0.0:
        return None
    return float(np.sum(left * right) / denominator)


def temporal(frames, *, spec=None, mask=None, flicker_cut=None,
             outlier_cut=None, max_lag=0):
    """Temporal variance, flicker, outliers and lag correlation."""
    spec = spec or ImageSpec()
    stack = np.asarray(frames, dtype=np.float64)
    if stack.ndim == 3:
        stack = stack[:, :, :, None]
    if stack.ndim != 4 or stack.shape[0] == 0:
        raise ValueError("frames must be (T,H,W) or (T,H,W,C)")
    _, labels = _prepare(stack[0], spec)
    if stack.shape[3] != len(labels):
        raise ValueError("channel labels do not match frame channels")
    selected = _mask(mask, stack.shape[1:3])
    pixels = int(selected.sum())
    base = {
        "schema": SCHEMA,
        "domain": spec.domain,
        "channels": list(labels),
        "frames": int(stack.shape[0]),
        "pixels": pixels,
        "excluded_pixels": int(selected.size - pixels),
    }
    if pixels == 0:
        base.update({"available": False, "reason": "empty mask"})
        return base, {}
    for frame in stack:
        _finite_selected(frame, selected)
    result = dict(base)
    result.update({"available": True, "channel_stats": {}})
    maps = {
        "variance": np.zeros(stack.shape[1:], dtype=np.float64),
        "std": np.zeros(stack.shape[1:], dtype=np.float64),
        "temporal_median": np.zeros(stack.shape[1:], dtype=np.float64),
    }
    if flicker_cut is not None:
        maps["flicker"] = np.zeros(stack.shape[1:], dtype=bool)
    if outlier_cut is not None:
        maps["outlier"] = np.zeros(stack.shape[1:], dtype=bool)
    for index, label in enumerate(labels):
        values = stack[:, :, :, index]
        variance = values.var(axis=0)
        deviation = values.std(axis=0)
        median = np.median(values, axis=0)
        maps["variance"][:, :, index] = variance
        maps["std"][:, :, index] = deviation
        maps["temporal_median"][:, :, index] = median
        frame_means = values[:, selected].mean(axis=1)
        frame_stds = values[:, selected].std(axis=1)
        deltas = values[1:] - values[:-1]
        delta_abs = np.abs(deltas[:, selected]).mean(axis=1)
        channel_stats = {
            "per_frame_mean": frame_means.tolist(),
            "per_frame_std": frame_stds.tolist(),
            "delta_signed_mean": (
                deltas[:, selected].mean(axis=1).tolist()),
            "delta_abs_mean": delta_abs.tolist(),
            "delta_rmse": (
                np.sqrt((deltas[:, selected] ** 2).mean(axis=1)).tolist()),
            "pixel_variance_mean": float(variance[selected].mean()),
            "pixel_std_mean": float(deviation[selected].mean()),
        }
        if flicker_cut is not None:
            flicker = deviation > flicker_cut
            maps["flicker"][:, :, index] = flicker
            channel_stats["flicker_fraction"] = float(
                flicker[selected].mean())
        if outlier_cut is not None:
            outlier = np.abs(values - median) > outlier_cut
            maps["outlier"][:, :, index] = outlier.any(axis=0)
            channel_stats["outlier_sample_fraction"] = float(
                outlier[:, selected].mean())
            channel_stats["outlier_pixel_fraction"] = float(
                outlier[:, selected].any(axis=0).mean())
        if max_lag > 0:
            correlations = []
            available_lags = min(int(max_lag), stack.shape[0] - 1)
            for lag in range(1, available_lags + 1):
                correlation = _series_correlation(values, selected, lag)
                correlations.append({
                    "lag": lag,
                    "correlation": correlation,
                })
            channel_stats["autocorrelation"] = correlations
            frame_series = frame_means.reshape(-1, 1)
            frame_mask = np.ones((1,), dtype=bool)
            frame_correlations = []
            for lag in range(1, available_lags + 1):
                frame_correlations.append({
                    "lag": lag,
                    "correlation": _series_correlation(
                        frame_series, frame_mask, lag),
                })
            channel_stats["frame_mean_autocorrelation"] = frame_correlations
        result["channel_stats"][label] = channel_stats
    return result, maps


def _json_safe(value):
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, np.ndarray):
        return _json_safe(value.tolist())
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _to_uint8(array, low, high):
    scaled = (np.asarray(array, dtype=np.float64) - low) / (high - low)
    return np.clip(scaled * 255.0, 0.0, 255.0).astype(np.uint8)


def _write_image(path, array, mode="L"):
    values = np.asarray(array, dtype=np.uint8)
    Image.fromarray(values, mode=mode).save(path)


def _image_png(array, spec, path):
    count = array.shape[2] if array.ndim == 3 else 1
    low, high = spec.histogram_bounds
    if count in (3, 4):
        channels = [_to_uint8(array[:, :, index], low, high)
                    for index in range(count)]
        data = np.stack(channels, axis=2)
        _write_image(path, data, "RGBA" if count == 4 else "RGB")
    elif count == 1:
        data = array[:, :, 0] if array.ndim == 3 else array
        _write_image(path, _to_uint8(data, low, high), "L")


def _heatmap(values):
    scaled = np.clip(values, 0.0, 1.0)
    red = np.clip(3.0 * scaled, 0.0, 1.0)
    green = np.clip(3.0 * scaled - 1.0, 0.0, 1.0)
    blue = np.clip(3.0 * scaled - 2.0, 0.0, 1.0)
    return (np.stack((red, green, blue), axis=2) * 255.0).astype(np.uint8)


def write_artifacts(directory, *, report, actual=None, reference=None,
                    spec=None, masks=None, maps=None, gains=None):
    """Write strict JSON, arrays, difference maps and coverage masks."""
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    (target / "report.json").write_text(
        json.dumps(_json_safe(report), indent=2, allow_nan=False) + "\n",
        encoding="utf-8")
    arrays = {}
    if actual is not None:
        arrays["actual"] = np.asarray(actual)
    if reference is not None:
        arrays["reference"] = np.asarray(reference)
    for name, array in (masks or {}).items():
        arrays[f"mask_{name}"] = np.asarray(array)
    for name, array in (maps or {}).items():
        arrays[f"map_{name}"] = np.asarray(array)
    if arrays:
        np.savez_compressed(target / "arrays.npz", **arrays)
    if actual is None or reference is None:
        return
    spec = spec or ImageSpec()
    actual_array, _ = _prepare(actual, spec)
    reference_array, _ = _prepare(reference, spec)
    if actual_array.shape != reference_array.shape:
        raise ValueError("actual and reference must have matching shapes")
    _image_png(actual_array, spec, target / "actual.png")
    _image_png(reference_array, spec, target / "reference.png")
    delta = actual_array - reference_array
    scale = gains or {}
    if isinstance(scale, (int, float)):
        scale = {"amp": float(scale), "signed": float(scale),
                 "heatmap": float(scale)}
    amp_gain = float(scale.get("amp", 1.0))
    signed_gain = float(scale.get("signed", 1.0))
    heat_gain = float(scale.get("heatmap", 1.0))
    if amp_gain <= 0.0 or signed_gain <= 0.0 or heat_gain <= 0.0:
        raise ValueError("artifact gains must be positive")
    amplitude = np.abs(delta)
    if amplitude.ndim == 3:
        amplitude = amplitude.mean(axis=2)
    signed = delta if delta.ndim == 2 else delta.mean(axis=2)
    _write_image(
        target / "amp.png",
        (np.clip(amplitude / amp_gain, 0.0, 1.0) * 255.0).astype(np.uint8),
        "L")
    signed_scaled = np.clip(signed / signed_gain, -1.0, 1.0)
    signed_rgb = np.zeros((*signed_scaled.shape, 3), dtype=np.uint8)
    signed_rgb[:, :, 0] = (
        np.clip(signed_scaled, 0.0, 1.0) * 255.0).astype(np.uint8)
    signed_rgb[:, :, 2] = (
        np.clip(-signed_scaled, 0.0, 1.0) * 255.0).astype(np.uint8)
    _write_image(target / "signed.png", signed_rgb, "RGB")
    _write_image(
        target / "heatmap.png",
        _heatmap(np.clip(amplitude / heat_gain, 0.0, 1.0)), "RGB")
    for name, mask in (masks or {}).items():
        data = np.asarray(mask, dtype=bool)
        _write_image(target / f"mask_{name}.png",
                     (data * 255).astype(np.uint8), "L")
    for name, values in (maps or {}).items():
        data = np.asarray(values)
        if data.ndim != 2:
            continue
        if data.dtype == bool:
            image = (data * 255).astype(np.uint8)
        else:
            gain = float(scale.get(name, 1.0))
            if gain <= 0.0:
                raise ValueError(f"map gain for {name} must be positive")
            image = (
                np.clip(data / gain, 0.0, 1.0) * 255.0).astype(np.uint8)
        _write_image(target / f"map_{name}.png", image, "L")


def main(argv=None):
    """Small self-check entry point; gates use the module API."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true",
                        help="run the known-answer unit tests")
    args = parser.parse_args(argv)
    if not args.self_test:
        parser.error("use --self-test or import image_stats")
    suite = unittest.defaultTestLoader.discover(
        str(Path(__file__).resolve().parent), pattern="test_image_stats.py")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
