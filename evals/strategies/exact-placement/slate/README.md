# Conditional placement of a cold domain in a Google result list

Across 227 held-out placements for 124 searches and 169 previously unseen registered domains, the structural slate model recovered 17 exact positions (7.49%). The strongest single constant, slot 10, recovered 29 (12.78%). The training sample also selected slot 10, so that comparison was available before seeing the test set. The model supplied no sufficiently confident exact-position calls.

## What was measured

The source is the traditional Google result list in the public 2026 SIGIR AIO benchmark. Its ORCAS cohort contains 5,000 real user queries sampled from Bing logs and submitted to Google. We read the release's ordered links_serp array. The authors' relevance metric also treats that order as its reference. The CSV contains URLs in sequence without separate per-result numeric Google positions. [Dataset and methods](https://github.com/rag24/AIO/tree/58f57d7db8c932bc67dcd9b94474db3223d65452)

A test example removes one singleton site from the first ten URLs. Its remaining nine incumbent URLs stay in their recorded order. The model scores all ten positions for reinsertion, including after the final incumbent. The test site was blocked from every training board and every fitted site-history feature. The model knows only the candidate URL and query plus its observed rivals. No candidate's prior rank, result title or snippet enters the model. This is a cross-sectional reconstruction of previously visible pages. It cannot measure initial admission, how an unpublished site would rank or which page leaves a future live top ten.

Of 2,536 ORCAS rows in this investigator's odd-hash partition, 1,968 had fewer than ten links and one had duplicate URLs in the first ten. Of the 567 qualifying boards, 171 entered the held query partition and 124 contained at least one eligible held site. For training, 388 boards retained sufficient depth after removing all test-domain rows, yielding 2,460 singleton placements. The most common held candidate domain supplied 25 of 227 examples. The models investigator reserved the even-hash half for a different study. Neither this study nor its thresholds were refit on test outcomes.

The structural model fits the conditional likelihood of the true insertion boundary. At each possible position it accumulates candidate-versus-incumbent feature differences above that boundary. Features include query-to-domain lexical brand match, URL depth and overlap, root page, source type, training-fold rival frequency and relative rank, and whether the insertion would split adjacent same-site results. Brand matches are a proxy for official sites. The archived data offers no independent verification of ownership or official status. The order-blind ablation uses average rival features and discards adjacency. See [frozen design](DESIGN.md) for the exact splits and metrics.

| Method | Exact slot | Mean absolute error, modal slot | Mean absolute error, median slot | Correct side of each rival, modal slot |
|---|---:|---:|---:|---:|
| Structural slate | 17/227 (7.49%) | 3.352 | 2.533 | 62.75% |
| Order-blind ablation | 26/227 (11.45%) | 3.352 | 2.542 | 62.75% |
| Midpoint, #5 | 24/227 (10.57%) | 2.524 | 2.524 | 71.95% |
| Training median, #6 | 19/227 (8.37%) | 2.546 | 2.546 | 71.71% |
| Training mode and hindsight-best constant, #10 | 29/227 (12.78%) | 4.511 | 4.511 | 49.88% |

Exact accuracy against the training-selected constant declined by 5.29 percentage points. The separate 95% paired bootstrap intervals were −9.91 to −0.41 points by query and −10.42 to 0.00 points by site. For median absolute error, the model exceeded midpoint by 0.009 slots. Here the query bootstrap interval for the model's reduction was −0.160 to +0.142 slots and the site interval was −0.182 to +0.185.

The model correctly named the URL immediately below the hypothetical insertion on 15 of 195 named calls (7.69%) and correctly identified 2 of 32 predicted appends. It called rank one four times, with two hits out of 26 genuine first-place examples. Its largest fitted slot score was 0.239. At each prespecified cutoff of 0.30, 0.50 and 0.90 it abstained on all 227 examples. The 90% cutoff has zero coverage and its achieved precision is undefined. Only four examples had the candidate's brand matched by the query. No reliable official-domain subgroup estimate follows.

## Reproduction

Use Python 3.12, NumPy 2.3.5, SciPy 1.17.0 and system libpsl 0.21.2 (compiled public suffix data SHA-1 4fbf845143fc9b0c7bb11d3956a13ab0d8ff3bd3, including private suffixes). On Debian-based systems the library package is libpsl5. From the folder containing this README, set a fresh output directory and run the following commands. The input archive is about 9 MB. The portable package contains aggregate results only. The fetcher verifies the immutable ZIP hash and the study checks it again.

~~~sh
python -m pip install 'numpy==2.3.5' 'scipy==1.17.0'
out_dir="$(mktemp -d)"
python fetch_data.py "$out_dir/benchmark_dataset_links.zip"
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python study.py --zip "$out_dir/benchmark_dataset_links.zip" --out "$out_dir"
python checks.py
cmp results.json "$out_dir/results.json"
~~~

The last command compares the full aggregate output. The run also writes a local per-example CSV containing source URLs. Preserve [results.json](results.json) for subgroup counts, paired intervals and all denominators. Frozen design SHA-256 is 7219a2df15d35d4758e8c9ca8c3095e8bf3d5c18b7db753940ed50218850b5fd. Source ZIP SHA-256 is 8f3f045c4c5d54cbf6864e3df068a1b84b010260721e16b7685a71897839d201.
