# Final configuration, coefficients and run manifest

## Final configuration (final test on mounting V3)

| Item | Value |
|---|---|
| Phone | Motorola moto g52, Android 13, accelerometer reported as Bosch BMI3x0 (TYPE_ACCELEROMETER, with gravity), 300 Hz |
| Mount | One 3D-printed PLA mount (100% infill) on the two-finger gripper of the Kinova Gen3; the reference is clamped on the same mount |
| Reference | PCB Piezotronics 356A43 triaxial IEPE accelerometer, HBM QuantumX MX840B, catman 5.6.5.8, 300 Hz, 50 Hz IIR Bessel low-pass. Individual sensitivities from the calibration certificate: X 1.006, Y 0.989, Z 0.992 mV/(m/s²) |
| Reference processing (analysis) | High-pass compensation (corner 0.34 Hz); individual sensitivities applied |
| Axis rotation (analysis only) | Kabsch rotation phone → reference for each mounting, 0.4–20 Hz, fitted on the T2 runs of that mounting (mountings Z1–Z8: T2 and T3Z runs). No gain. The phone application applies no rotation. |
| Correction filter | One linear-phase FIR filter per phone axis: 601 coefficients at 300 Hz, delay 300 samples (1.0 s); gain 1 below 0.15 Hz and above 55 Hz. Bands: 0.4–2.5, 2.5–5, 5–7.5, 7.5–10, 10–14, 14–20, 20–28, 28–40, 40–50 Hz |
| Gains x and y (all final tests) | From 5 Hz: median band gain (reference RMS / phone RMS) over the runs of remountings 1–5 in which the reference RMS is at least three times its rest floor. Below 5 Hz: sine runs |
| Gains z, V1 and V2 | As x and y (fitted on the horizontal runs): `band_gains_V1_V2.csv` |
| Gains z, V3 (final) | 5–40 Hz: median over the evaluable T3Z runs of mountings Z1–Z8. Bands below 5 Hz and bands with fewer than five evaluable runs keep the earlier gain: `band_gains_final_V3.csv` |
| Coefficient files | V1 and V2: `english/lab/phone_correction.json` (1 December 2026). V3, final: `english/lab/phone_correction_vertical.json` (4 December 2026). Original names: `corectie_telefon.json`, `corectie_telefon_verticala.json` |
| Phone application | Version 1.0 (`android/`). It streams the raw samples and, when a coefficient file is present, the corrected samples (source `phone_corr`), each stamped with the time of the centre sample |
| Acquisition software | Python 3.12.14, Windows 11, kortex_api 2.6.0.post3. The SHA-256 prefix of each acquisition script is recorded in `meta.json` of every run |
| Analysis software | This repository (`original/` and `english/` give the same results), checked with Python 3.10.12, numpy 2.2.6, scipy 1.15.3, matplotlib 3.10.9 (`reproduce.py`) |
| Acceptance criterion | Amplitude ratio (phone RMS / rotated reference RMS) within 0.93–1.07 in the 0.4–20 Hz and 0.4–50 Hz bands, on the axis along the motion, per run: broadband RMS agreement on the driven axis |

## Files

| File | Content |
|---|---|
| `band_gains_V1_V2.csv`, `band_gains_final_V3.csv` | Band gains per phone axis of the two coefficient files (x and y are the same in both) |
| `fir_coefficients_V1_V2.csv`, `fir_coefficients_final_V3.csv` | The 601 FIR coefficients per axis, as loaded in the phone application. Output y[k] = Σ h[n]·a[k − n]; it belongs to sample k − 300 |
| `run_manifest.csv` | All 210 recorded runs |

## Run manifest

Columns: `folder` (name of the raw record), `date`, `run_code`, `block` (T0 rest, T2 long line, T3 lines, T3Y lateral line, T3Z vertical line, T4 rotation of the last joint, T7 taps on the mount, T8 sines), `run`, `mounting`, `set`, `progress_id` (key in the progress file), `role`, `gives_rotation_of_mounting`, `used_in_analysis`, `note`.

Roles: calibration of the horizontal gains (remountings 1–5, also tested with the gains of the other four mountings); calibration of the vertical gains (mountings Z1–Z8); development-informed test (series of 27 November: it informed the choice of the band correction, although its gains come from other runs); final validation (V1, V2, V3, correction applied in the phone application); checks (T4 lever arm, T7 clamp resonance); rest records (T0).

210 runs: 187 used, 3 rest records, 20 not used (18 excluded in `excluse.json` / `excluded.json`, 2 with a failed check). 16 of the 20 were repeated; the note gives the folder of the repeat.
