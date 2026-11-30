import csv, importlib.util, json, subprocess, sys, tempfile
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import TestCase, main
from sys import modules

P = Path(__file__).resolve().with_name('peer_entry.py')
spec = importlib.util.spec_from_file_location('ranksim_research_peer_entry', P)
m = importlib.util.module_from_spec(spec)
modules[spec.name] = m
spec.loader.exec_module(m)
BASE = date(2026, 1, 1)
def moment(delta, hour=10):
    return datetime.combine(BASE + timedelta(days=delta), datetime.min.time(), timezone.utc).replace(hour=hour).isoformat()
def row(site, start, query, family, d14, d30, d90, baseline=.3):
    r = dict(site=site, query=query, family=family, launched_at=moment(start),
             registered_at=moment(start-2), forecast_at=moment(start + 30, 15),
             baseline_p=str(baseline), baseline_at=moment(start+30, 14))
    for d,v in [(14,d14), (30,d30), (90,d90)]:
        r.update({f'rank_d{d}': str(v) if v is not None else '',
                  f'taken_d{d}_at': moment(start+d) if v is not None else '',
                  f'known_d{d}_at': moment(start+d, 12) if v is not None else ''})
    return r
def site_rows(site, start, peer, outcome):
    return [row(site,start,'target','own',51,51,outcome),row(site,start,'other','peer',peer,peer,None)]
def bysite(rs):
    groups = {}
    for r in map(m.parse_target, rs):
        groups.setdefault(r.site, []).append(r)
    return groups

class Checks(TestCase):
    def setUp(self):
        self.rows = site_rows('a',0,10,9) + site_rows('b',0,51,51) + site_rows('c',140,9,51)
        self.obs = m.timestamp(moment(400))
    def test_walkforward(self):
        result, preds = m.run(bysite(self.rows), self.obs)
        target=next(x for x in preds if x['query']=='target')
        self.assertEqual((target['train_sites'],target['train_queries'],target['peer_share']), (2,2,1))
        self.assertEqual(result['paired_scores']['scored_queries'],1)
        self.assertGreater(target['peer_p'],target['intercept_only_p'])
        early = m.run(bysite(self.rows),m.timestamp(moment(180)))[1]
        self.assertEqual(early[0]['peer_p'],preds[0]['peer_p'])
        self.assertIsNone(early[0]['outcome'])
    def test_delayed_label_and_holdout_outcome_excluded(self):
        base = next(p for p in m.run(bysite(self.rows),self.obs)[1] if p['query']=='target')['peer_p']
        self.rows[4]['rank_d90']='1'
        self.assertEqual(base,next(p for p in m.run(bysite(self.rows),self.obs)[1] if p['query']=='target')['peer_p'])
        self.rows[0]['known_d90_at'] = self.rows[4]['forecast_at']
        result,preds = m.run(bysite(self.rows),self.obs)
        self.assertFalse(preds)
        self.assertGreater(result['query_disposition']['fewer_than_two_mature_training_sites'],0)
    def test_missing_and_target_family_excluded(self):
        extra=[row('c',140,'second target','own',51,51,None),
               row('c',140,'incomplete','another',None,51,None)]
        cells=m.make_cells(bysite(self.rows+extra),self.obs,Counter())
        t = next(c for c in cells if c.target.site=='c' and c.target.query=='target')
        self.assertEqual((t.peers_total,t.peers_complete,t.share),(2,1,1))
        extra[0]['rank_d14']='4'
        self.assertFalse([c for c in m.make_cells(bysite(self.rows+extra),self.obs,Counter())
                          if c.target.site=='c' and c.target.query=='target'])
    def test_late_peer_and_frozen_baseline(self):
        self.rows[5]['known_d30_at']=moment(171)
        cnt=Counter()
        cells=m.make_cells(bysite(self.rows),self.obs,cnt)
        self.assertFalse([c for c in cells if c.target.site=='c'])
        self.assertEqual(cnt['no_complete_peer_family'],1)
        self.rows[5]['known_d30_at']=moment(170,14)
        self.rows[4]['baseline_at']=moment(171,14)
        cnt=Counter()
        m.make_cells(bysite(self.rows),self.obs,cnt)
        self.assertEqual(cnt['baseline_missing_or_late'],1)
    def test_cli_with_real_files_and_site_weights(self):
        # Identical additional target queries on one site must not multiply its training weight.
        duplicate=dict(self.rows[0],query='target clone')
        ps=m.run(bysite(self.rows),self.obs)[1]
        with tempfile.TemporaryDirectory() as tmp:
            inp,out=(Path(tmp)/name for name in ('in.csv','out.csv'))
            with inp.open('w',newline='') as f:
                w=csv.DictWriter(f,m.COLUMNS); w.writeheader();w.writerows(self.rows+[duplicate])
            result=subprocess.run([sys.executable,str(P),str(inp),'--as-of',self.obs.isoformat(),'--rows',str(out)],
                                  capture_output=True,text=True,check=True)
            self.assertEqual(json.loads(result.stdout)['paired_scores']['scored_queries'],1)
            with out.open() as f: p=list(csv.DictReader(f))[0]
            self.assertAlmostEqual(float(p['peer_p']),ps[0]['peer_p'])
            result=subprocess.run([sys.executable,str(P),str(inp),'--as-of',self.obs.isoformat(),'--rows',str(out)],
                                  capture_output=True,text=True)
            self.assertEqual(result.returncode,2)
    def test_bad_labels_and_dates(self):
        for key,v in [('registered_at',moment(7)),('baseline_p','nan'),('taken_d14_at',moment(13)),
                      ('known_d30_at',moment(29)),('rank_d30','0'),('rank_d14',''),('forecast_at',moment(17))]:
            with self.subTest(key=key),self.assertRaises(ValueError):
                m.parse_target(dict(self.rows[0], **{key:v}))
    def test_score_equal_site_weight(self):
        def scored(site,p):
            return dict(site=site,peers_complete=1,peers_total=1,baseline_p=p,intercept_only_p=p,peer_p=p,outcome=1)
        result=m.summarize([scored('a',1),scored('b',0),scored('b',0)])
        self.assertEqual(result['brier_equal_site_weight']['peer_p'],.5)

if __name__=='__main__': main()
