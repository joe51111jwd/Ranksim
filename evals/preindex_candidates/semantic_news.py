"""Independent same-snapshot membership study using page-native semantic measurements."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from benchmark import bucket, describe, interval, scores
from aeo.ranksim.site_history import site_key

DIGESTS = {
    'index': 'f4e493e38cf901bbf325cd68cae60cd9d9da21a1095e5e6f6736899bdf5987ca',
    'features': '54b17bcfa0fc163f03a99b4b416e76bca352dab8f7f4778bbbf58a938a94aae5',
    'popularity': '899aedb8aa3725a594fcb85c86922ddc41535b40ba2a2c0421f3f6d5b062c374',
}
CONTEXT = ['panel_strength', 'panel_log_size']
SEMANTICS = ['sim_h1', 'sim_content']


def load_inputs(paths):
    for name, path in paths.items():
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != DIGESTS[name]:
                raise ValueError(f'{name} does not match its fixed release.')
    index = pd.read_parquet(paths['index'], columns=['record_id', 'url', 'search_engine', 'search_term', 'rank'])
    features = pd.read_parquet(paths['features'], columns=['record_id', *SEMANTICS])
    merged = index.merge(features, on='record_id', how='left', validate='one_to_one')
    merged['site'] = merged.url.map(site_key)
    merged['query'] = merged.search_term.map(lambda s: ' '.join(s.casefold().split()))
    popularity = pd.read_csv(paths['popularity'], names=['position', 'site'], compression=None)
    # The fixed Tranco list is aggregated at pay-level domain. Apply the same key to its
    # domains, retaining the most popular when the site's heuristic folds multiple rows.
    wanted = set(merged.site)
    scaled = np.maximum(0, 1 - np.log10(popularity.position.to_numpy()) / 6)
    popular_sites = {}
    for host, value in zip(popularity.site, scaled, strict=True):
        site = site_key(host)
        if site in wanted:
            popular_sites[site] = max(value, popular_sites.get(site, 0))
    return merged, popular_sites


def cases_and_counts(index, popularity):
    counts = {'archive_rows': len(index), 'archive_queries': index['query'].nunique(), 'complete_triples': 0,
              'queries_with_disjoint_rivals': 0, 'candidate_query_sites': 0, 'scorable_query_sites': 0,
              'google_query_sites_except_source': 0, 'google_query_sites_in_pool': 0}
    records = []
    for query, rows in index.groupby('query'):
        top = rows[rows['rank'].between(1, 10)]
        by_engine = dict(tuple(top.groupby('search_engine')))
        if set(by_engine) != {'google', 'brave', 'mojeek'}:
            continue
        if any(sorted(e['rank']) != list(range(1, 11)) or not e.site.all() for e in by_engine.values()):
            continue
        counts['complete_triples'] += 1
        brave = by_engine['brave']
        nominees = set(brave.site) - {'theguardian.com'}
        other = rows[rows.search_engine.eq('mojeek') & rows['rank'].between(1, 20)]
        rivals = set(other.site) - nominees - {'theguardian.com', ''}
        if not rivals:
            continue
        counts['queries_with_disjoint_rivals'] += 1
        google = set(by_engine['google'].site) - {'theguardian.com'}
        counts['candidate_query_sites'] += len(nominees)
        counts['google_query_sites_except_source'] += len(google)
        counts['google_query_sites_in_pool'] += len(google & nominees)
        strength = sum(popularity.get(s, 0) for s in sorted(rivals)) / len(rivals)
        native = brave[brave.site.isin(nominees)].dropna(subset=SEMANTICS).copy()
        native['match'] = native[SEMANTICS].mean(axis=1)
        native = native.sort_values(['match', 'url'], ascending=[False, True]).drop_duplicates('site')
        counts['scorable_query_sites'] += len(native)
        for row in native.itertuples():
            records.append((query, row.site, int(row.site in google), strength,
                            np.log1p(len(rivals)), row.sim_h1, row.sim_content))
    return pd.DataFrame(records, columns=['query', 'site', 'label', *CONTEXT, *SEMANTICS]), counts


def probabilities(train, test, columns):
    model = make_pipeline(StandardScaler(), LogisticRegression(C=1, solver='lbfgs', max_iter=500))
    model.fit(train[columns], train.label)
    return model.predict_proba(test[columns])[:, 1]


def calibration(data, probability):
    scored = data.assign(predicted=probability)
    bins = pd.cut(scored.predicted, np.linspace(0, 1, 6), include_lowest=True)
    return [{'interval': str(band), 'n': len(rows),
             'mean_forecast': float(rows.predicted.mean()) if len(rows) else None,
             'observed_rate': float(rows.label.mean()) if len(rows) else None}
            for band, rows in scored.groupby(bins, observed=False)]


def measure(paths):
    cases, counts = cases_and_counts(*load_inputs(paths))
    qtest = cases['query'].map(lambda q: bucket('news/query', q) == 0)
    stest = cases.site.map(lambda s: bucket('news/site', s) == 0)
    train = cases[~qtest & ~stest]
    test = cases[qtest & stest].copy()
    prior = np.full(len(test), train.label.mean())
    rival = probabilities(train, test, CONTEXT)
    semantic = probabilities(train, test, CONTEXT + SEMANTICS)
    comparisons = {}
    for name, reference, contender in [('rival_minus_prior', prior, rival),
                                       ('semantic_minus_rival', rival, semantic),
                                       ('semantic_minus_prior', prior, semantic)]:
        test['gain'] = (reference - test.label) ** 2 - (contender - test.label) ** 2
        comparisons[name] = {'mean_brier_gain': float(test.gain.mean()), 'query_bootstrap_95': interval(test, 'query'),
                             'site_bootstrap_95': interval(test, 'site')}
    return {'sources': DIGESTS, 'design_sha256': hashlib.sha256(Path(__file__).with_name('SEMANTIC_DESIGN.md').read_bytes()).hexdigest(),
            'coverage': counts, 'training': describe(train), 'test': describe(test),
            'crossed_cells_excluded': len(cases) - len(train) - len(test),
            'training_prevalence_model': scores(test.label, prior), 'rival_context_model': scores(test.label, rival),
            'rival_and_native_semantics_model': scores(test.label, semantic), 'comparisons': comparisons,
            'rival_calibration': calibration(test, rival), 'semantic_calibration': calibration(test, semantic)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in DIGESTS:
        parser.add_argument(name, type=Path)
    print(json.dumps(measure(vars(parser.parse_args())), indent=2, allow_nan=False))
