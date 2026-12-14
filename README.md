# Smartphone accelerometer and IEPE reference on a Kinova Gen3 arm: code and data

Code, raw records and expected results of a study that corrects and validates a smartphone accelerometer against
an IEPE reference on a robot arm.

The phone (Motorola moto g52, Android 13, Bosch BMI3x0 accelerometer) and a PCB 356A43 triaxial IEPE accelerometer
(HBM QuantumX MX840B, 300 Hz) sit on one 3D-printed mount on the gripper of a Kinova Gen3 arm. The arm moves the
mount. The analysis compares the phone with the reference, fits a band correction on five remountings, and tests the
correction (also inside the phone application) on mountings that the fit did not use.

## Two versions of the same code

| Folder | Content |
|---|---|
| `original/` | The code as it ran in the lab. For this repository, three scripts and their output names were renamed (`analiza_principala.py`, `figuri_rezultate.py`, `rezultate_tabele.py`), some comments and one console message of `ziua_laborator.py` were shortened, and two text fields of the coefficient files (`corectie_telefon*.json`) were shortened; the computations and the coefficients are unchanged. Names, comments and console messages are in Romanian. `meta.json` of each run gives the SHA-256 prefix of the acquisition scripts it used; these files match. |
| `english/` | The same code translated into English: file, folder, function and option names, comments, messages and output keys. The computations are not changed. |

Both versions read the same raw records and give the same numbers: `reproduce.py` checks this for each version
against the original results in `expected_results/`. The raw records stay as recorded, with their Romanian names
(see "Names kept from the lab").

## Quick start

1. Python 3.10 to 3.12, then `pip install -r requirements.txt`.
2. Download the seven `data_*.tar.xz` archives and `SHA256SUMS.txt` from the release page of this repository
   (about 1.0 GB; 4.2 GB unpacked) into this folder, then run `python unpack_data.py`. The run folders go to
   `original/buletin_testare/date/`.
3. `python reproduce.py` (English code) or `python reproduce.py --version original` (lab code). Each takes 20 to
   40 minutes. It re-runs every analysis step from the raw records and writes `reproduced/<version>/REPORT.md`: one
   line per check, each output compared with the original result in `expected_results/`. An interrupted run
   continues where it stopped.

With the data of the release, every check in the report gives `same` for both versions (checked on 9 December 2026,
Python 3.10.12, numpy 2.2.6, scipy 1.15.3, matplotlib 3.10.9). The English outputs have English keys and file
names; the comparison goes leaf by leaf in the same order, and all numbers must be equal. Figures drawn with another
matplotlib version can differ in anti-aliasing only.

## Folders

| Folder (`english/` name, `original/` name) | Content |
|---|---|
| `lab/`, `buletin_testare/` | Lab scripts: acquisition (arm, phone, reference) and analysis, the correction coefficients loaded in the phone application (`phone_correction.json`, `phone_correction_vertical.json`; original `corectie_telefon*.json`), the reference sensitivities from the calibration data cards (`reference_sensitivities.json`) and the arm poses and paths (`reference_pose_v*.json`, `kinova_long_line_*.json`). |
| `lab/data/`, `buletin_testare/date/` | Progress files of each series (which run belongs to which mounting, and its status). In `original/`, after `unpack_data.py`, also one folder per run. The English scripts write their outputs to `english/lab/data/` and read the run folders from `original/buletin_testare/date/` (environment variable `LAB_RUNS` to use another folder). |
| `tools/`, `bridge/`, `tests/` | Logger of the three sources on one laptop clock (`high_rate_logger.py`), QuantumX UDP receiver (`cx22b_live.py`), signal helpers, unit tests (from `english/` or `original/`: `python -m unittest tests.test_measurement_signal`, and the same for the other test files). |
| `configuration/` (shared) | Final configuration (filter, gains, software versions), band gains and FIR coefficients of the two coefficient files, and a manifest of all 210 recorded runs with the role of each run and the runs not used. |
| `android/` | Source of the phone application: 300 Hz raw accelerometer over USB (ADB reverse TCP 8766), and the same FIR band correction applied on the phone (`phone_corr` source). Build: `android/build_native.ps1` (Windows, Android SDK). |
| `july_2026/` (in both) | Logger of the first trial of 15 July 2026 (`ee_imu_monitor.py`). |
| `september_2026/` (shared) | Development session of 4 September 2026 (Sections 4.1 to 4.5): scripts (English), raw records in `data/`, saved intermediate results in `out/`. |
| `july_2026/data/` (shared) | Raw records of the first trial (13 Hz logger, Table 6). The analysis is `tools/align_correlate_accelerometers.py`. |
| `summary/` (shared) | Tables 10 and 11, Figures 11 to 15. They read the outputs of either version. |
| `expected_results/` (shared) | Original outputs of the analysis, for comparison. They have the names that the original code wrote. |

## Results and the code that gives them

Commands for the English version, from `english/lab/` (the original name is in brackets).

| Item | Script | Output |
|---|---|---|
| Table 3 | `phase_slope_v8.py` (september_2026); time base and alignment: saved results `out/timebase.json`, `out/align.pkl` | `out/phase_slope_v8.json` |
| Table 4, Figure 3 | `restnoise.py`, `figures.py` (september_2026) | `out/restnoise.json`, `fig/fig5_spectra.png` |
| Table 5, Figures 2 and 4 | `agree.py`, `bootstrap.py`, `figures.py` (september_2026) | `out/agreement_v2.json`, `fig/fig3_overview.png`, `fig/fig4_bland_altman.png` |
| Figure 5 | `figures.py` (september_2026), from the saved `out/lagcurve.json`, `out/ablation.json` | `fig/fig6_chain.png` |
| Table 6 | `tools/align_correlate_accelerometers.py` on `july_2026/data`; `agree.py` for the present trial | `validation_agreement_metrics.csv` (`metrici_acord_validare.csv`) |
| Table 7, Figure 7 | `main_analysis.py extract` and `analyse` (`analiza_principala.py`), `phone_corrector.py build` (`corector_telefon.py`), `result_figures.py` (`figuri_rezultate.py`) | `data/main_analysis_<time>/results_ref_hp_compensated.json`, `result_figures/fig8_band_gains.png` |
| Table 8, Figures 8 to 10 | `fir_validation.py run` and `report` (`validare_fir.py`), `result_figures.py` | `data/fir_validation_<time>.json`, `result_figures/fig9..fig11*.png` |
| Table 9, Figure 11 | `final_test_analysis.py data/final_test_20261202.json` (V1) and `..._V2.json` (V2) (`validare_finala_analiza.py`); `summary/fig11_final_V1V2.py` | `data/final_test_analysis_<time>.json` |
| Tables 10 and 11 | `summary/tables_10_11.py` | printed; checked against the reported values |
| Table 12 | `sine_quality.py <V2 analysis>` (`sinus_calitate.py`) | `data/sine_quality_V2.json` |
| Table 13, Figure 14 | `vertical_correction.py data/remountings_vertical_20261204.json` (`corectie_verticala.py`), `vertical_calibration_figure.py` (`figura_calibrare_verticala.py`), `summary/fig14_fig15.py` | `data/vertical_correction_<time>.json` |
| Table 14, Figures 12, 13, 15 | `final_test_analysis.py data/final_test_20261204_V3.json` with `LAB_CORRECTION=phone_correction_vertical.json` (original: `LAB_CORECTIE=corectie_telefon_verticala.json`); `summary/fig12_fig13.py`, `summary/fig14_fig15.py` | `data/final_test_analysis_<time>.json` |
| Section 4.10, checks of the method (rigid-body term, pairing) | `t4_lever_arm.py`, `t4_rotation_effect.py`, `pairing_check.py`, `ratio_without_pairing.py` (`t4_brat_parghie.py`, `t4_efect_validare.py`, `imperechere.py`, `amplitudine_nativa.py`) | `data/t4_*.json`, `data/pairing_check.json`, `data/ratio_without_pairing_*.json` |
| Clamp resonance (T7) | `analyze_T7.py ../../original/buletin_testare/date/T7_r1_20261127_161145` | `data/T7_r1_20261127_161145/results_T7.json` (the original code writes into the run folder) |

Figure 1 (photo and CAD model of the mount) and Figure 6 (diagram of the procedure) are not made by code.
`reproduce.py` runs all these steps in order.

## Data

One folder per run in `original/buletin_testare/date/`, named `<code>_r<run>_<date>_<time>`:

- `capture.sqlite3`: table `samples`, one row per sample, `source` = `phone` (raw phone accelerometer, m/s²),
  `phone_corr` (output of the correction in the phone application, final tests only), `quantumx` (reference,
  m/s² with the nominal 10 mV/g of catman; the analysis applies the individual sensitivities of
  `reference_sensitivities.json`), `kinova` (arm IMU, older runs). `arrival_ns` is the laptop clock at reception;
  `source_time_ns` is the clock of the source (phone sensor clock, catman time). Table `metadata`: logger settings
  and counters (lost packets, sequence gaps).
- `meta.json`: plan of the run, times of each step (rest, motion, return), checks before the run, sample rates,
  phone tilt, software versions and script hashes, deviations noted during the run.
- `feedback_brat.csv`: arm feedback at about 250 Hz (tool pose, velocities, joint angles, arm IMU).
- `sinus_<time>/`: sine runs (T8) only: commanded sine (`commands.csv`), arm feedback, plan.
- `logger_console.txt`: console output of the logger.

Run codes (Table 2): T0 rest; T2 long line along the X axis of the base; T3 lines at 0.025 to
0.20 m/s (`v025` = 0.025 m/s, `opriri` = with stops); T3Y lateral line; T3Z vertical line; T4 rotation of the
last joint; T7 taps on the mount; T8 sines at 1, 2 and 3 Hz along one base axis. Suffix `S`: series of
27 November (one mounting, test set); `V`: final tests with the correction in the phone application (V1, V2 on
2 December, V3 on 4 December); no suffix: remountings 1 to 5 (28 November) and vertical calibration Z1 to Z8
(4 December).

Progress files (English copy in `english/lab/data/`, same content):

| English name | Original name | Content |
|---|---|---|
| `remountings_20261128.json` | `remontari_20261128.json` | remountings 1 to 5 |
| `remountings_vertical_20261204.json` | `remontari_verticala_20261204.json` | vertical calibration Z1 to Z8 |
| `autonomous_series_20261127.json` | `serie_autonoma_20261127.json` | series of 27 November |
| `final_test_20261202.json`, `..._V2.json` | `validare_finala_20261202.json`, `..._V2.json` | final tests V1, V2 |
| `final_test_20261204_V3.json` | `validare_finala_20261204_V3.json` | final test V3 |
| `excluded.json` | `excluse.json` | runs left out, with the reason |
| `run_log.csv` | `run_log.csv` | one line per run |

Runs repeated after a fault of the reference channel or a failed check are included (status other than `ok` in the
progress files, or listed in `excluded.json`). The analysis uses only the runs with status `ok`.

## Names kept from the lab

The raw records and the progress files keep the names and values that the lab code wrote. The English code reads
them as they are, so some Romanian words stay in it, each with a comment:

| Recorded name | Meaning |
|---|---|
| `date` | data (folder of the run folders) |
| `opriri` | stops (run code `T3...-opriri`) |
| `feedback_brat.csv`, `feedback_brat_dupa_sinus.csv` | arm feedback, arm feedback after the sine |
| `sinus_<time>` | sine (folder of a T8 run) |
| `complet` | complete (run status in `meta.json`) |
| `articulatia 7 ...` | joint 7 (label of a T4 step in `meta.json`) |
| `rulare`, `montaj`, `bloc`, `temperatura_C`, `abateri` | run, mounting, block, temperature, deviations (columns of `run_log.csv`) |
| `teste bune`, `test bun.txt` | good tests (folder and note of the July trial) |

The English acquisition scripts write English values (for example the status `complete`); the English analysis
accepts both.

## Acquisition (needs the hardware)

The acquisition scripts are here so that the procedure can be read. They need a Kinova Gen3 (kortex_api
2.6.0.post3), an HBM QuantumX MX840B read through a CX22B recorder (catman UDP output to the laptop) and the phone
over USB. Main entry points (English names, original in brackets): `lab/remountings.py` (`remontari.py`,
remountings and vertical calibration), `final_test.py` (`validare_finala.py`, final tests), `autonomous_series.py`
(`serie_autonoma.py`, series), `run_validation.py` (`ruleaza_validare.py`, one run; it checks the path with the
inverse kinematics of the arm before any motion). The `.cmd` files are the launchers used in the lab and point to
the Python of that laptop. No credentials are stored: the arm login is asked at the start or read from the Windows
Credential Manager (`credentials.py`, original `credentiale.py`). The scripts move a robot arm: run them only with a
person at the emergency stop.

## Notes

- Changes made for this repository, all marked in the files: `september_2026/pipeline.py` reads the raw files from
  `september_2026/data/`; `september_2026/figures.py` reads the `july` block from `out/RESULTS_v2.json`, because the
  earlier `RESULTS.json` was not kept; `september_2026/make_data_pkl.py` is new and rebuilds `out/data.pkl` from
  the raw files (the September scripts start from that file); the scripts in `summary/` read the analysis outputs
  through `reproduced/<version>/input_map.json`. In `english/`, the analysis reads the run folders from
  `original/buletin_testare/date/`, and `analyze_T7.py` writes its results to `lab/data/<run>/` and not into the
  run folder.
- Not scripted: in the September session, the search for the time shift and the drift (`out/align.pkl`) and the
  tests of the time base, lag tolerance and rate reduction (`out/timebase.json`, `out/lagcurve.json`,
  `out/ablation.json`) were made in an interactive session. Their results are kept and the scripts start from
  them. `summary/tables_10_11.py` and `summary/fig11_final_V1V2.py` were written again for this repository from
  the analysis outputs; both reproduce the reported values. The Type B bounds of Table 11 are entered as stated
  in Section 4.8, so their standard uncertainties can differ from the table by 0.01 in the last digit.
- `final_test_analysis.py` takes 2 to 3 minutes per mounting. `analyze_T7.py` ends with exit code 3 because its
  first-resonance rule is not met on all axes; this result is discussed with the results.
- The version of the final-test analysis used for V3 adds one check (application output against the offline
  filter, maximum difference 1e-9 m/s²) that the V1 and V2 outputs in `expected_results/` do not have.

## Licence

Code: MIT (`LICENSE`). Data and results: CC BY 4.0 (`LICENSE-DATA.md`). When you use them, cite this repository.
