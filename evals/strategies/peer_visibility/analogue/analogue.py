"""Lazer Lab historical analogue. Read DESIGN.md for the fixed design before running."""
import argparse
import io
import json
import hashlib
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.metrics import average_precision_score
from threadpoolctl import threadpool_limits

BASE = Path(__file__).resolve().parent
URL = "https://raw.githubusercontent.com/LazerLab/Google_Elected_Officials/722cac8ee8cda6b7ed27f0e4156fae60f41b7b1a/data/qry_day_url.parquet"
SHA = "8a30219354e24ec20a6f66b13c98e4cde91d117bbb44d57de81e5cd5a0fba976"
TRAIN = pd.date_range("2020-10-01", periods=4, freq="7D")
TEST = pd.date_range("2020-11-01", "2020-12-20", freq="7D")

def host(url):
    name = urlsplit(url).hostname
    return name.lower().removeprefix("www.") if name else None

def parse_path(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("path", nargs="?", type=Path, help="Local copy of the pinned parquet release")
    return parser.parse_args().path


def load(path=None):
    if path is None:
        with urllib.request.urlopen(URL, timeout=60) as response:
            raw = response.read()
    else:
        raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA:
        raise ValueError("Input SHA-256 differs from the frozen Lazer Lab release")
    g = pd.read_parquet(io.BytesIO(raw), filters=[("type","==","general")], columns=["crawl_id","qry","url","counts"])
    assert g.counts.gt(0).all()
    g["host"] = g.url.map({u:host(u) for u in g.url.dropna().unique()})
    assert g[["host","qry"]].notna().all().all()
    g["day"] = pd.to_datetime(g.crawl_id.astype(str), format="%Y%m%d")
    d = g.groupby(["day","qry","host"], as_index=False, sort=False).counts.sum()
    d["meaningful"] = d.counts * 100 >= d.groupby(["day","qry"]).counts.transform("sum")
    return d

def make_rows(d, t):
    def window(low,high):
        return d[d.day.between(t+pd.Timedelta(days=low), t+pd.Timedelta(days=high))]
    old, prev, recent, future = (window(*bounds) for bounds in [(-28,-8),(-14,-8),(-7,-1),(0,6)])
    qs = pd.Index(d.qry.unique())
    def cover(w):
        return w.groupby("qry").day.nunique().reindex(qs,fill_value=0).to_numpy()
    oc, pc, rc, fc = map(cover,(old,prev,recent,future))
    history_ok = (oc>=12) & (pc>=4) & (rc>=4)
    target_ok = history_ok & (fc>=4)
    hist = old[old.meaningful & old.qry.isin(qs[history_ok])]
    breadth = hist.groupby("host").qry.nunique()
    hs = breadth[breadth>=5].index
    def mat(w,only_mean=True):
        sel = w[w.host.isin(hs) & w.meaningful] if only_mean else w[w.host.isin(hs)]
        out = np.zeros((len(qs),len(hs)),dtype=np.int16)
        np.add.at(out, (qs.get_indexer(sel.qry),hs.get_indexer(sel.host)),1)
        return out
    od, pdays, rd, rr, fd = mat(old),mat(prev),mat(recent),mat(recent,False),mat(future)
    def others(matrix):
        return matrix[history_ok].sum(axis=0, dtype=np.int64) - np.where(history_ok[:,None],matrix,0)
    ob = others(od>0)
    oi, hi = np.nonzero(target_ok[:,None] & (rr==0) & (ob>=5))
    denom = others(pdays>0)
    shared = others((pdays>0) & (rd>0))
    return pd.DataFrame(dict(t=t,q=qs.to_numpy()[oi],h=hs.to_numpy()[hi],y=(fd[oi,hi]>=2).astype(np.uint8),
        oldbreadth=np.log1p(ob[oi,hi]),oldfrequency=np.log1p(others(od)[oi,hi]),oldtarget=np.log1p(od[oi,hi].astype(float)),
        qoldcoverage=oc[oi],qrecentcoverage=rc[oi],rbreadth=np.log1p(others(rd>0)[oi,hi]),
        retention=shared[oi,hi] / np.maximum(1,denom[oi,hi])))

def run(path=None):
    d=load(path)
    rows=pd.concat([make_rows(d,t) for t in TRAIN.append(TEST)],ignore_index=True)
    train=rows[rows.t.isin(TRAIN)].copy()
    test=rows[rows.t.isin(TEST)].copy()
    numeric=["oldbreadth","oldfrequency","oldtarget","qoldcoverage","qrecentcoverage"]
    output={}
    for key,extra in [("baseline",[]),("expanded",["rbreadth","retention"])]:
        tf=ColumnTransformer([("numeric",StandardScaler(),numeric+extra),("ids",OneHotEncoder(handle_unknown="ignore"),["h","q"])])
        xtr=tf.fit_transform(train)
        xte=tf.transform(test)
        model=LogisticRegression(C=1,solver="lbfgs",max_iter=1500,tol=1e-9)
        model.fit(xtr,train.y)
        assert max(model.n_iter_) < model.max_iter
        p=np.clip(model.predict_proba(xte)[:,1],1e-14,1-1e-14)
        test[key]=p
        test[key+"_loss"]=np.where(test.y,-np.log(p),-np.log1p(-p))
    test["gain"]=test.baseline_loss-test.expanded_loss
    def coverage(data):
        return dict(rows=len(data), events=int(data.y.sum()), rate=float(data.y.mean()),
                    hosts=data.h.nunique(),queries=data.q.nunique(),origins=[str(t.date()) for t in sorted(data.t.unique())])
    def stats(data):
        g=data.groupby("q").gain.agg(["sum","count"]).to_numpy()
        rng=np.random.default_rng(20261130)
        idx=rng.integers(len(g),size=(1000,len(g)))
        draws=g[idx].sum(axis=1)
        return {**coverage(data),"baseline_loss":float(data.baseline_loss.mean()),"expanded_loss":float(data.expanded_loss.mean()),
            "loss_gain":float(data.gain.mean()),"loss_gain_query_bootstrap_95":np.quantile(draws[:,0]/draws[:,1],[.025,.975]).tolist(),
            "baseline_average_precision":float(average_precision_score(data.y,data.baseline)),
            "expanded_average_precision":float(average_precision_score(data.y,data.expanded))}
    output={"design_sha256":hashlib.sha256((BASE/"DESIGN.md").read_bytes()).hexdigest(),
        "source":URL,"source_sha256":SHA,"files_first_last_days":[str(d.day.min().date()),str(d.day.max().date())],
        "source_queries":d.qry.nunique(),"source_hosts":d.host.nunique(),"source_observed_days":d.day.nunique(),
        "training":coverage(train),"test":stats(test),"November":stats(test[test.t.dt.month==11]),"December":stats(test[test.t.dt.month==12]),
        "per_origin":[coverage(sl) for _,sl in test.groupby("t")],
        "test_queries_seen_in_train":test.q.isin(train.q.unique()).mean(),"test_hosts_seen_in_train":test.h.isin(train.h.unique()).mean()}
    report=json.dumps(output,indent=2)
    print(report)
if __name__=="__main__":
    with threadpool_limits(limits=2):
        run(parse_path(__doc__))
