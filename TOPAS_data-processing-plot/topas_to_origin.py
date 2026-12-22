# -*- coding: utf-8 -*-
"""TOPAS Rietveld/Pawley ASCII exports -> OriginPro-ready CSV files.

Run from Anaconda Prompt:
    python topas_to_origin.py

Requirements: Python 3.9+ standard library only.
This script reads existing data without modifying the original TOPAS files.
"""
from __future__ import annotations

import csv
import math
import re
import statistics
from collections import Counter
from pathlib import Path

# ----------------------------------------------------------
# CONFIGURATION
# ----------------------------------------------------------
DATA_DIR = Path.cwd()
OUT_DIR = DATA_DIR / "Origin_Ready"
DIFF_GAP = 0.20        # Difference curve placed 20% of observed intensity range below Yobs minimum.
STACK_SPACING = 1.25   # Each observed pattern is separately normalized to [0, 1] and stacked.
MIN_ROWS = 5


def number(value: str) -> float:
    result = float(value.replace('D', 'E').replace('d', 'e'))
    if not math.isfinite(result):
        raise ValueError('Non-finite numeric value')
    return result


def read_numeric_table(file: Path) -> list[list[float]]:
    """Read whitespace/comma/tab-separated numeric records, ignoring text headers."""
    rows = []
    for enc in ('utf-8-sig', 'utf-16', 'cp1252'):
        try:
            with file.open('r', encoding=enc) as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith(('#', '!', '%', '//', ';')):
                        continue
                    pieces = re.split(r'[\s,;]+', line)
                    if len(pieces) < 2:
                        continue
                    try:
                        rows.append([number(t) for t in pieces])
                    except ValueError:
                        continue
            break
        except UnicodeError:
            rows.clear()
            continue
    if not rows:
        raise ValueError(f'No numeric columns were found in: {file.name}')
    # Ignore numeric lines with a non-representative number of columns.
    width = Counter(len(r) for r in rows).most_common(1)[0][0]
    rows = [r for r in rows if len(r) == width]
    if len(rows) < MIN_ROWS:
        raise ValueError(f'Only {len(rows)} numeric rows found in {file.name}')
    return rows


def write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(header)
        for row in rows:
            writer.writerow([f'{x:.12g}' if isinstance(x, float) else x for x in row])


def columns(rows: list[list[float]]) -> list[list[float]]:
    return [list(c) for c in zip(*rows)]


def scale(v: list[float]) -> float:
    return max(statistics.median(abs(x) for x in v), 1.0)


def relative_error(a: list[float], b: list[float], denom: float | None = None) -> float:
    if len(a) != len(b):
        return math.inf
    return statistics.median(abs(x - y) for x, y in zip(a, b)) / (denom or scale(b))


def infer_ycalc(fit_rows: list[list[float]], x: list[float], obs: list[float]):
    """Match TOPAS fit columns using source Yobs and obs-calc=diff identity.

    Supports Yobs,Ycalc,Diff (3 columns without X), X,Yobs,Ycalc,Diff,
    X,Ycalc,Diff, Yobs,Ycalc, and X,Ycalc.
    Returns calculated Y and notes about the fit file, raising on ambiguity.
    """
    if len(fit_rows) != len(x):
        raise ValueError(f'Number of fitted rows {len(fit_rows)} differs from observed rows {len(x)}')
    cs = columns(fit_rows)
    notes = []

    # Detect an optional x coordinate, wherever it appears. Do not assume col 1 is 2theta.
    x_matches = [(relative_error(c, x, denom=max(max(x) - min(x), 1.0)), i)
                 for i, c in enumerate(cs)]
    xe, xi = min(x_matches)
    if xe < 0.0001:
        notes.append(f'2theta read from fit column {xi + 1}; checked against X_Yobs.xy')
        cs.pop(xi)
    else:
        notes.append('Fit file has no identifiable 2theta column; row-by-row alignment used')

    if not cs:
        raise ValueError('Fit data contains no intensity columns')
    if len(cs) == 1:
        return cs[0], '; '.join(notes + ['single fitted intensity column used as Ycalc'])

    obs_scores = [relative_error(c, obs) for c in cs]
    oi = min(range(len(cs)), key=lambda i: obs_scores[i])
    if obs_scores[oi] < 0.02:  # Confirm observed Y is consistent with the separate Yobs file.
        rest = [i for i in range(len(cs)) if i != oi]
        if len(rest) == 1:
            return cs[rest[0]], '; '.join(notes + [f'Yobs matched fit column {oi + 1}'])
        scores = []
        for ci in rest:
            for di in rest:
                if ci == di:
                    continue
                residual_plus = [y - yc - d for y, yc, d in zip(obs, cs[ci], cs[di])]
                residual_minus = [y - yc + d for y, yc, d in zip(obs, cs[ci], cs[di])]
                error_plus = statistics.median(map(abs, residual_plus)) / scale(obs)
                error_minus = statistics.median(map(abs, residual_minus)) / scale(obs)
                scores.append((min(error_plus, error_minus), ci, di,
                               'Yobs-Ycalc' if error_plus <= error_minus else 'Ycalc-Yobs'))
        err, ci, di, sign = min(scores)
        if err > 0.025:
            raise ValueError(f'Fit Difference column inconsistent with Yobs and Ycalc (relative error {err:.3g})')
        return cs[ci], '; '.join(notes + [f'Yobs matched fit column {oi + 1}',
                                                f'Difference checked ({sign}, error {err:.2g})'])

    # Other TOPAS layouts: Ycalc and Difference, with observed intensities in X_Yobs.xy only.
    candidates = []
    for ci in range(len(cs)):
        for di in range(len(cs)):
            if ci == di:
                continue
            plus = statistics.median(abs(y - c - d) for y, c, d in zip(obs, cs[ci], cs[di])) / scale(obs)
            minus = statistics.median(abs(y - c + d) for y, c, d in zip(obs, cs[ci], cs[di])) / scale(obs)
            candidates.append((min(plus, minus), ci, di,
                               'Yobs-Ycalc' if plus <= minus else 'Ycalc-Yobs'))
    err, ci, di, sign = min(candidates)
    if err > 0.025:
        raise ValueError('Unable to identify Ycalc reliably. Check fitted text column order manually. '
                         f'Best intensity-balance error: {err:.3g}')
    return cs[ci], '; '.join(notes + [f'Ycalc column {ci + 1}, difference column {di + 1}',
                                             f'Difference checked ({sign}, error {err:.2g})'])


def temperature(filename: str) -> int | None:
    m = re.search(r'Cu3[-_]MeOH[-_](\d{3})(?=K|[._-])', filename, re.IGNORECASE)
    return int(m.group(1)) if m else None


def refinement_no(file: Path) -> int:
    m = re.search(r'_riet_(\d+)', file.name, re.IGNORECASE)
    return int(m.group(1)) if m else -1


def choose(files: list[Path]) -> Path | None:
    return max(files, key=lambda p: (refinement_no(p), p.stat().st_mtime)) if files else None


def discover(directory: Path):
    by_temp: dict[int, dict[str, list[Path]]] = {}
    for file in directory.iterdir():
        if not file.is_file():
            continue
        t = temperature(file.name)
        if t is None:
            continue
        entry = by_temp.setdefault(t, {'obs': [], 'fit': [], 'raw': []})
        lower = file.name.lower()
        if lower.endswith('_x_yobs.xy') and '_riet_' in lower:
            entry['obs'].append(file)
        elif lower.endswith('_yobs_ycalc_and_difference.txt') and '_riet_' in lower:
            entry['fit'].append(file)
        elif lower.endswith('.xy') and '_riet_' not in lower and '_pawley_' not in lower:
            entry['raw'].append(file)
    return by_temp


def make_grouped_csv(path: Path, blocks: list[tuple[list[str], list[list]]]):
    header = [v for names, _ in blocks for v in names]
    height = max(len(rows) for _, rows in blocks)
    width = [len(names) for names, _ in blocks]
    table = []
    for i in range(height):
        row = []
        for (_, data), w in zip(blocks, width):
            row.extend(data[i] if i < len(data) else [''] * w)
        table.append(row)
    write_csv(path, header, table)


def main():
    if not DATA_DIR.is_dir():
        raise SystemExit(f'Directory does not exist:\n{DATA_DIR}')
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    inventory = discover(DATA_DIR)
    if not inventory:
        raise SystemExit('No Cu3-MeOH temperature data files found.')

    rietveld_blocks = []
    stack_blocks = []
    report = []
    for temp, paths in sorted(inventory.items()):
        observed_file = choose(paths['obs']) or choose(paths['raw'])
        fitted_file = choose(paths['fit'])
        if observed_file is None:
            report.append([temp, 'SKIPPED', 0, '', fitted_file.name if fitted_file else '',
                           'No observed XY file'])
            continue
        try:
            observed_rows = read_numeric_table(observed_file)
            x = [r[0] for r in observed_rows]
            obs = [r[1] for r in observed_rows]
            if any(b <= a for a, b in zip(x, x[1:])):
                raise ValueError('2theta values must be strictly increasing. Check XY columns.')
            if max(obs) == min(obs):
                raise ValueError('Observed intensities are constant')
            # Always generate an observed pattern, including the 300 K raw-only dataset.
            normalization = max(obs) - min(obs)
            normalized = [(y - min(obs)) / normalization for y in obs]
            stacked = [y + len(stack_blocks) * STACK_SPACING for y in normalized]
            stack_blocks.append((
                [f'X_{temp}K', f'Yobs_norm_{temp}K', f'Yobs_stack_{temp}K'],
                [[xx, nn, ss] for xx, nn, ss in zip(x, normalized, stacked)]))

            if fitted_file is None:
                write_csv(OUT_DIR / 'Single_Temperature' / f'Sample_{temp}K_Observed_only.csv',
                          ['2Theta_deg', 'Yobs'], [[xx, yy] for xx, yy in zip(x, obs)])
                report.append([temp, 'OBSERVED ONLY', len(x), observed_file.name, '',
                               'No Rietveld Yobs/Ycalc/Difference text found'])
                print(f'{temp} K: observed only ({len(x)} points)')
                continue

            fitted_rows = read_numeric_table(fitted_file)
            calc, how = infer_ycalc(fitted_rows, x, obs)
            difference = [a - b for a, b in zip(obs, calc)]
            baseline = min(obs) - DIFF_GAP * normalization
            display_difference = [d + baseline for d in difference]
            singles = [[xx, yo, yc, dd, dp, baseline]
                       for xx, yo, yc, dd, dp in zip(x, obs, calc, difference, display_difference)]
            write_csv(OUT_DIR / 'Single_Temperature' / f'Sample_{temp}K_Rietveld.csv',
                      ['2Theta_deg', 'Yobs', 'Ycalc', 'Difference_Yobs_minus_Ycalc',
                       'Difference_shifted_for_plot', 'Difference_baseline'], singles)
            rietveld_blocks.append((
                [f'X_{temp}K', f'Yobs_{temp}K', f'Ycalc_{temp}K',
                 f'Ydiff_{temp}K', f'Ydiff_shifted_{temp}K', f'Ydiff_baseline_{temp}K'],
                singles))
            report.append([temp, 'RIETVELD OK', len(x), observed_file.name, fitted_file.name, how])
            print(f'{temp} K: Rietveld exported ({len(x)} points)')
        except (ValueError, OSError, IndexError) as error:
            report.append([temp, 'ERROR', 0, observed_file.name, fitted_file.name if fitted_file else '',
                           str(error)])
            print(f'{temp} K: ERROR: {error}')

    if rietveld_blocks:
        make_grouped_csv(OUT_DIR / 'Origin_All_Temperatures_Rietveld.csv', rietveld_blocks)
    if stack_blocks:
        make_grouped_csv(OUT_DIR / 'Origin_Observed_Stacked_Normalized.csv', stack_blocks)
    write_csv(OUT_DIR / 'Import_Report.csv',
              ['Temperature_K', 'Status', 'Points', 'Observed_file', 'Fitted_file', 'Validation_notes'], report)
    readme = '''TOPAS -> OriginPro file guide\n\n'''
    readme += '1. Single_Temperature/*_Rietveld.csv : X=2Theta_deg; Yobs=observed; Ycalc=fitted.\n'
    readme += '   Difference_Yobs_minus_Ycalc is unshifted observed - fitted.\n'
    readme += '   Difference_shifted_for_plot = Difference + Difference_baseline.\n'
    readme += '   The shifted difference and baseline are purely visualization aids.\n\n'
    readme += '2. Origin_All_Temperatures_Rietveld.csv : six-column blocks for each fitted temperature.\n'
    readme += '   Every temperature has its own 2theta/X column: do not assume identical grids.\n\n'
    readme += '3. Origin_Observed_Stacked_Normalized.csv : groups of X, normalized Yobs, stacked Yobs.\n'
    readme += f'   Each temperature is normalized using (Yobs - min)/(max - min), then shifted by {STACK_SPACING} per trace.\n'
    readme += '   Normalized/stacked intensity values are not absolute intensities.\n\n'
    readme += '4. Import_Report.csv : data status and column-match quality checks.\n'
    readme += '   ERROR status means that temperature needs manual file inspection before trusting fit plots.\n\n'
    readme += 'In OriginPro: File > Import > Single ASCII (or drag a CSV); assign X to 2theta and Y to\n'
    readme += 'intensity columns. For a single-temperature Rietveld plot, draw columns B and C versus A,\n'
    readme += 'then overlay E and the horizontal baseline F versus A (avoid plotting both D and E).\n'
    readme += '\nOriginal TOPAS files are never modified.\n'
    (OUT_DIR / 'README_Origin.txt').write_text(readme, encoding='utf-8-sig')
    print(f'\nDone: {OUT_DIR}')
    print(f'Fitted temperatures: {len(rietveld_blocks)}; observed patterns: {len(stack_blocks)}')
    print('Please check Import_Report.csv before using figures in publications.')


if __name__ == '__main__':
    main()
