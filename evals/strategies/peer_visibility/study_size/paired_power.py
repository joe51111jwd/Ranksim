"""Synthetic planning study. Independent sites, paired comparisons on shared searches.

A query receives difference +1 for candidate-only success, -1 for baseline-only
success, and 0 for agreement. For recall, keep only actual page-one outcomes.
The paired discordance, site ICC, prevalence and target gain are ALL assumptions.
"""
from __future__ import annotations

import argparse
import csv
import math
from pathlib import Path
import sys

import numpy as np
from scipy.stats import norm, t


def planned_sites(queries, prevalence, discordance, gain, icc, power=0.8):
    # Binomial number of eligible outcomes/site, independent of outcome difficulty.
    # Var(sum_i D_i)/E[K]^2 for the pooled paired difference, via the ratio IF.
    design_effect = 1 + (queries - 1) * prevalence * icc
    independent_cells = (discordance - gain**2) * (norm.ppf(0.975) + norm.ppf(power))**2 / gain**2
    return math.ceil(independent_cells * design_effect / (queries * prevalence))


def simulated_rejection(rng, sites, queries, prevalence, discordance, gain, icc, reps):
    # A Dirichlet-multinomial site yields ICC=1/(concentration+1) for D.
    p = np.array([(discordance + gain)/2, (discordance - gain)/2, 1 - discordance])
    rejected = 0
    for start in range(0, reps, 100):
        n = min(100, reps - start)
        shape = (n, sites)
        k = rng.binomial(queries, prevalence, size=shape)
        if icc:
            prob = rng.dirichlet(p * (1/icc - 1), size=shape)
            plus, minus = prob[:, :, 0], prob[:, :, 1]
        else:
            plus, minus = p[:2]
        wins = rng.binomial(k, plus)
        losses = rng.binomial(k - wins, np.clip(minus / np.maximum(1 - plus, 1e-14), 0, 1))
        diff = wins - losses
        total = np.maximum(k.sum(axis=1), 1)
        average = diff.sum(axis=1) / total
        # Delta-method cluster robust variance of the pooled paired difference
        # (sum_g D_g)/(sum_g K_g), including cells in zero-event sites.
        residuals = diff - average[:, None] * k
        se = np.sqrt(np.sum(residuals**2, axis=1) * sites / (sites - 1)) / total
        cutoff = t.ppf(0.975, sites - 1)
        rejected += np.sum((se > 0) & (abs(average) > cutoff * se))
    return rejected / reps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reps', type=int, default=4000)
    parser.add_argument('--seed', type=int, default=298314)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    file = args.output.open('w', newline='') if args.output else sys.stdout
    writer = csv.writer(file, lineterminator="\n")
    writer.writerow(['metric', 'queries_per_site', 'eligibility', 'discordance', 'site_icc',
                     'sites', 'expected_eligible_cells', 'mc_power', 'mc_null_rejection'])
    rng = np.random.default_rng(args.seed)
    for name, prevalence, discordance, icc, fixed_sites in [
        ('hit rate', 1, .30, .15, 10), ('hit rate', 1, .30, 0, None),
        ('hit rate', 1, .30, .05, None), ('hit rate', 1, .30, .15, None),
        ('hit rate', 1, .30, .30, None), ('hit rate', 1, .20, .15, None),
        ('hit rate', 1, .40, .15, None), ('recall', .10, .30, .15, None),
        ('recall', .05, .30, .15, None),
    ]:
        sites = fixed_sites or planned_sites(20, prevalence, discordance, .05, icc)
        args_common = (rng, sites, 20, prevalence, discordance)
        alt = simulated_rejection(*args_common, .05, icc, args.reps)
        null = simulated_rejection(*args_common, 0, icc, args.reps)
        writer.writerow([name, 20, prevalence, discordance, icc, sites, round(20*prevalence*sites),
                         round(alt, 4), round(null, 4)])
        file.flush()
    if args.output:
        file.close()


if __name__ == '__main__':
    main()
