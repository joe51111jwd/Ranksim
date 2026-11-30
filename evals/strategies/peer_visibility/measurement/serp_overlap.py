"""Descriptive query-balanced, consecutive-day URL and host overlap, Lazer Lab.
Run with Python 3, pandas and pyarrow. Path to a local copy is optional.
No RankSim labels or forecasts enter this calculation.
"""
from pathlib import Path
import argparse
import hashlib
import io
import json
import urllib.request
from urllib.parse import urlsplit
import pandas as pd

REV = "722cac8ee8cda6b7ed27f0e4156fae60f41b7b1a"
SRC = f"https://raw.githubusercontent.com/LazerLab/Google_Elected_Officials/{REV}/data/qry_day_url.parquet"
SHA = "8a30219354e24ec20a6f66b13c98e4cde91d117bbb44d57de81e5cd5a0fba976"

def hostname(url):
    if not isinstance(url, str):
        return None
    try:
        host = urlsplit(url).hostname
        return host.lower().removeprefix("www.") if host else None
    except ValueError:
        return None

def overlap(daily, key, eligible):
    masses = daily.groupby(["qry","date",key], as_index=False)["counts"].sum()
    masses["mass"] = masses["counts"] / masses.groupby(["qry","date"])["counts"].transform("sum")
    early = masses[["qry","date",key,"mass"]].copy()
    early["date"] += pd.Timedelta(days=1)
    joined = early.merge(masses[["qry","date",key,"mass"]], on=["qry","date",key], how="inner")
    joined['shared'] = joined[['mass_x','mass_y']].min(axis=1)
    return joined.groupby(["qry","date"])['shared'].sum().reindex(eligible, fill_value=0)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path', type=Path, nargs='?', help='Optional local parquet input')
    parser.add_argument('--general-only', action='store_true', help='Secondary check excluding specialized result panels')
    args = parser.parse_args()
    if args.path is None:
        with urllib.request.urlopen(SRC, timeout=45) as response:
            raw = response.read()
    else:
        raw = args.path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA:
        raise ValueError("Input SHA-256 differs from the frozen Lazer Lab release")
    df = pd.read_parquet(io.BytesIO(raw))
    if args.general_only:
        df = df.loc[df['type'] == 'general'].copy()
    df['date'] = pd.to_datetime(df['crawl_id'].astype(str),format="%Y%m%d")
    lookup = {url:hostname(url) for url in df.url.unique()}
    df['host'] = df.url.map(lookup)
    assert df['counts'].gt(0).all()
    mask = df['host'].notna() & df['qry'].notna()
    d = df[mask]
    dates = d[['qry','date']].drop_duplicates()
    shifted = dates.copy()
    shifted['date'] += pd.Timedelta(days=1)
    pairs = pd.MultiIndex.from_frame(dates.merge(shifted,on=['qry','date']))
    results = pd.DataFrame({k:overlap(d,k,pairs) for k in ('url','host')})
    results['host_minus_url'] = results['host'] - results['url']
    assert results['host_minus_url'].min() >= -1e-10
    assert results.min().min() >= -1e-10 and results.max().max() <= 1+1e-10
    queries = results.groupby('qry').mean()
    print(json.dumps(dict(
        dates=[str(d.date.min().date()),str(d.date.max().date())], dates_observed=int(d.date.nunique()),
        source_rows=len(df), excluded_appearances=int(df.loc[~mask,'counts'].sum()),
        total_appearances=int(df['counts'].sum()), eligible_appearances=int(d['counts'].sum()),
        source_queries=int(df.qry.nunique()), analysed_queries=len(queries),
        consecutive_query_days=len(results), query_balanced_means=queries.mean().to_dict(),
        query_interquartiles=queries.quantile([.25,.75]).to_dict(),
        component_types={str(k):int(v) for k,v in d.groupby('type')['counts'].sum().items()}
    ),indent=2))

if __name__=='__main__':
    main()
