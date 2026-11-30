"""Post-hoc uncertainty check. Same deterministic forecasts, alternative clustering.
No settings or estimates from the original run are changed. Only aggregated
paired contributions, not new accuracy targets, are inspected. Run beside analogue.py.
"""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import StandardScaler, OneHotEncoder
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits
import analogue

BASE = Path(__file__).resolve().parent
DRAWS = 10000
SEED = 20261130

def reconstruct_predictions(path=None):
    original=json.loads((BASE/"result.json").read_text())["test"]
    d=analogue.load(path)
    train=pd.concat([analogue.make_rows(d,t) for t in analogue.TRAIN],ignore_index=True)
    test=pd.concat([analogue.make_rows(d,t) for t in analogue.TEST],ignore_index=True)
    numeric=["oldbreadth","oldfrequency","oldtarget","qoldcoverage","qrecentcoverage"]
    for key,extra in [("baseline",[]),("expanded",["rbreadth","retention"])]:
        tf=ColumnTransformer([("numeric",StandardScaler(),numeric+extra),("ids",OneHotEncoder(handle_unknown="ignore"),["h","q"])])
        xtr=tf.fit_transform(train)
        xte=tf.transform(test)
        fixed=LogisticRegression(C=1,solver="lbfgs",max_iter=1500,tol=1e-9)
        fixed.fit(xtr,train.y)
        assert max(fixed.n_iter_) < fixed.max_iter
        p=np.clip(fixed.predict_proba(xte)[:,1],1e-14,1-1e-14)
        test[key+"_loss"]=np.where(test.y,-np.log(p),-np.log1p(-p))
        assert abs(test[key+"_loss"].mean()-original[key+"_loss"])<1e-12
    test["gain"]=test.baseline_loss-test.expanded_loss
    assert abs(test.gain.mean()-original["loss_gain"])<1e-12
    assert len(test)==original["rows"] and test.y.sum()==original["events"]
    return test

def analyze_clusters(test,key):
    groups=test.groupby(key).agg(sum_gain=("gain","sum"),n=("gain","count"),events=("y","sum"))
    arr=groups[["sum_gain","n"]].to_numpy()
    rng=np.random.default_rng(SEED)
    draws=arr[rng.integers(0,len(groups),size=(DRAWS,len(groups)))].sum(axis=1)
    boot=draws[:,0]/draws[:,1]
    total_gain,n=arr.sum(axis=0)
    groups["point_gain"]=groups["sum_gain"]/groups["n"]
    groups["pct_of_net_gain"]=groups["sum_gain"]*100/total_gain
    groups["gain_without_group"]=(total_gain-groups["sum_gain"])/(n-groups["n"])
    def describe(name):
        return {"name":str(name),**{k:(int(v) if k in ["n","events"] else float(v)) for k,v in groups.loc[name].to_dict().items()}}
    result=dict(clusters=len(groups),clusters_positive=int(groups.sum_gain.gt(0).sum()),
        point_gain=float(total_gain/n),bootstrap_95=np.quantile(boot,[.025,.975]).tolist(),
        largest_positive_contribution=describe(groups.sum_gain.idxmax()),
        largest_negative_contribution=describe(groups.sum_gain.idxmin()),
        most_rows=describe(groups.n.idxmax()),
        leave_one_out_min=describe(groups.gain_without_group.idxmin()),
        leave_one_out_max=describe(groups.gain_without_group.idxmax()))
    if key=="t":
        result["each_origin"]=[describe(k) for k in groups.index]
    return result

if __name__=="__main__":
    with threadpool_limits(limits=2):
        test=reconstruct_predictions(analogue.parse_path(__doc__))
        report={"kind":"post-hoc sensitivity, original models reproduced identically",
            "seed":SEED,"draws":DRAWS,"hostname":analyze_clusters(test,"h"),
            "week":analyze_clusters(test,"t")}
        out=json.dumps(report,indent=2)
        print(out)
