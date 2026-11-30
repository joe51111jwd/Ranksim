"""Evaluate native content against top-ten membership in a separate Google archive."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from aeo.ranksim.forecast.content import ContentScorer, page_text_from_fields
from aeo.ranksim.preindex import score_contents
from aeo.ranksim.site_history import site_key

SOURCE_SHA256 = 'b5aa22da5d4fb19cbf42dfebe275e6d26320d0c12cf91926fd875e3643e278bc'
ENGINES = {'Google_DE', 'Bing_DE', 'DuckDuckGo_DE'}


def bucket(label: str, key: str) -> int:
    encoded = ('ranksim-preindex/v1/' + label + '/' + key).encode()
    return int.from_bytes(hashlib.sha256(encoded).digest(), 'big') % 3


def verified_archive(path: Path) -> pd.DataFrame:
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != SOURCE_SHA256:
            raise ValueError('Archive SHA-256 does not match the fixed source.')
    columns = ['query', 'searchengine', 'position', 'url', 'created_at', 'title_text', 'description_text']
    frame = pd.read_csv(path, usecols=columns, keep_default_na=False, low_memory=False)
    frame['query'] = frame['query'].map(lambda value: ' '.join(value.casefold().split()))
    frame['site'] = frame.url.map(site_key)
    frame['stamp'] = pd.to_datetime(frame.created_at, format='mixed', utc=True)
    return frame


def complete_lists(rows: pd.DataFrame) -> bool:
    if set(rows.searchengine) != ENGINES or rows.stamp.max() - rows.stamp.min() > pd.Timedelta(days=1):
        return False
    for _, group in rows.groupby('searchengine'):
        if sorted(group.position.tolist()) != list(range(1, 11)) or not group.site.all():
            return False
    return True


def candidate_cases(frame: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    scorer = ContentScorer('lexical', allow_download=False, value_from='page')
    query_counts = {'archive_rows': len(frame), 'archive_queries': frame['query'].nunique(), 'complete_queries': 0,
                    'candidate_query_sites': 0, 'scorable_query_sites': 0,
                    'observed_google_query_sites': 0, 'google_query_sites_in_candidate_pool': 0}
    rows = []
    for query, group in frame[frame.position.between(1, 10)].groupby('query'):
        if not complete_lists(group):
            continue
        query_counts['complete_queries'] += 1
        google = set(group.loc[group.searchengine.eq('Google_DE'), 'site'])
        peers = group[~group.searchengine.eq('Google_DE')]
        query_counts['candidate_query_sites'] += peers.site.nunique()
        query_counts['observed_google_query_sites'] += len(google)
        query_counts['google_query_sites_in_candidate_pool'] += len(google & set(peers.site))
        native = peers[peers.title_text.str.strip().ne('') | peers.description_text.str.strip().ne('')]
        native = native.sort_values(['url', 'stamp', 'title_text', 'description_text']).drop_duplicates('url')
        pages = [page_text_from_fields(url=r.url, title=r.title_text, h1=None,
                                       meta_description=r.description_text, body=None) for r in native.itertuples()]
        site_scores = {}
        for site, score in zip(native.site, score_contents(scorer, query, pages), strict=True):
            if score is not None and np.isfinite(score):
                site_scores[site] = max(site_scores.get(site, -np.inf), score)
        query_counts['scorable_query_sites'] += len(site_scores)
        for site, score in site_scores.items():
            rows.append((query, site, score, int(site in google)))
    return pd.DataFrame(rows, columns=['query', 'site', 'score', 'label']), query_counts


def scores(y, prob) -> dict:
    return {'brier': brier_score_loss(y, prob), 'log_loss': log_loss(y, prob),
            'auc': roc_auc_score(y, prob), 'average_precision': average_precision_score(y, prob)}


def interval(data, key) -> list:
    groups = data.groupby(key).gain.agg(['sum', 'size']).to_numpy()
    rng = np.random.default_rng(20261130)
    result = []
    for _ in range(2000):
        totals, size = groups[rng.integers(len(groups), size=len(groups))].sum(axis=0)
        result.append(totals / size)
    return np.quantile(result, [0.025, 0.975]).tolist()


def describe(data) -> dict:
    return {'query_sites': len(data), 'queries': int(data['query'].nunique()), 'sites': int(data.site.nunique()),
            'observed_top10': int(data.label.sum()), 'prevalence': float(data.label.mean())}


def evaluate(path: Path) -> dict:
    cases, coverage = candidate_cases(verified_archive(path))
    query_test = cases['query'].map(lambda q: bucket('query', q) == 0)
    site_test = cases.site.map(lambda s: bucket('site', s) == 0)
    train = cases[~query_test & ~site_test]
    test = cases[query_test & site_test].copy()
    model = make_pipeline(StandardScaler(), LogisticRegression(C=1, solver='lbfgs', max_iter=500))
    model.fit(train[['score']], train.label)
    test['probability'] = model.predict_proba(test[['score']])[:, 1]
    prior = np.full(len(test), train.label.mean())
    test['gain'] = (prior - test.label) ** 2 - (test.probability - test.label) ** 2
    bins = pd.cut(test.probability, np.linspace(0, 1, 6), include_lowest=True)
    calibration = []
    for band, group in test.groupby(bins, observed=False):
        calibration.append({'probability_interval': str(band), 'n': len(group),
                            'mean_prediction': float(group.probability.mean()) if len(group) else None,
                            'observed_rate': float(group.label.mean()) if len(group) else None})
    return {'source_sha256': SOURCE_SHA256, 'design_sha256': hashlib.sha256(Path(__file__).with_name('README.md').read_bytes()).hexdigest(),
            'population': 'German trend searches, sites selected by other engines, contemporaneous Google top ten',
            'scoring_mode': 'lexical, value_from=page, native title and meta only', 'coverage': coverage,
            'train': describe(train), 'test': describe(test), 'crossed_cells_excluded': len(cases) - len(train) - len(test),
            'prior': scores(test.label, prior), 'candidate_content': scores(test.label, test.probability),
            'mean_brier_gain': float(test.gain.mean()), 'brier_gain_query_bootstrap_95': interval(test, 'query'),
            'brier_gain_site_bootstrap_95': interval(test, 'site'), 'calibration': calibration}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv', type=Path, help='Pinned SearchStudies CSV from the README')
    args = parser.parse_args()
    print(json.dumps(evaluate(args.csv), indent=2, allow_nan=False))
