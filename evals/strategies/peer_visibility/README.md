# Peer visibility across searches

Can early appearances on other search families help forecast whether a newly launched site will enter the top 50 on a target search by day 90? This package contains a launch-cohort scoring prototype, an exploratory test of a related signal on a public archive, a measurement of daily overlap, and a synthetic study-size calculation. The launch-cohort question remains unscored.

## Evidence in this directory

| Analysis | Population and outcome | Result |
| --- | --- | --- |
| External analogue | Established hosts absent from a politician-name search for the prior seven days. The outcome was at least 1% of the search’s organic appearance counts on at least two days the next week. | Across 117,350 test cases and 523 events, recent breadth and retention on other searches reduced log loss from 0.02638310417 to 0.02604611877. Average precision increased from 0.055827 to 0.059267. |
| Sensitivity of the analogue | The same forecasts across 420 searches, 55 hosts, and eight forecast weeks. | The mean log-loss reduction was 0.00033698540. Its 95% bootstrap intervals were [0.00024848, 0.00042680] by search, [0.00004196, 0.00071729] by host, and [0.00016407, 0.00056782] by week. The latter two checks were post hoc. All eight weeks and 28 of 55 hosts contributed positively. Twitter accounted for 40.22% of the net gain. |
| Daily overlap | Query-balanced shared appearance mass across 45,243 consecutive query-day pairs. | Across all result components, shared mass was 0.840159 for URLs and 0.912351 for hosts. For general organic results alone it was 0.931142 and 0.936508. The archive aggregates appearances across locations and contains no exact rank in this calculation. |
| Synthetic study size | A five-percentage-point gain, 20 searches per site, paired discordance 0.30 and within-site correlation 0.15. | With 4,000 simulations per scenario, power for a hit-rate comparison was 0.0898 at 10 sites and 0.7945 at 180. At 10% eligibility for page-one recall, power was 0.7988 at 601 sites. At 5% eligibility it was 0.7982 at 1,068 sites. Brier-score improvement would need its own power calculation. |

The external analogue used the September–December 2020 Lazer Lab Google elected-officials archive. Two of four planned October training origins met coverage requirements, yielding 20,191 rows and 68 events. The eight November–December test origins include the US election. All test queries and roughly three quarters of test rows’ hosts appeared during training. The result supports testing the signal on independent site launches. [Frozen design](analogue/DESIGN.md) · [Archive](https://github.com/LazerLab/Google_Elected_Officials/tree/722cac8ee8cda6b7ed27f0e4156fae60f41b7b1a) · [Primary result](analogue/result.json) · [Sensitivity](analogue/sensitivity.json)

## Reproduce the archive results and study sizes

Run these commands from the repository root. The reference environment used Python 3.12.14 and the versions in [requirements.txt](requirements.txt). The commands save regenerated outputs in a fresh temporary directory. Every archive script verifies the SHA-256 of the input against `8a30219354e24ec20a6f66b13c98e4cde91d117bbb44d57de81e5cd5a0fba976`.

```bash
study_dir=evals/strategies/peer_visibility
study_out=$(mktemp -d)
python3.12 -m venv "$study_out/venv"
. "$study_out/venv/bin/activate"
python -m pip install -r "$study_dir/requirements.txt"

archive="$study_out/qry_day_url.parquet"
curl --fail --location --output "$archive" https://raw.githubusercontent.com/LazerLab/Google_Elected_Officials/722cac8ee8cda6b7ed27f0e4156fae60f41b7b1a/data/qry_day_url.parquet
python "$study_dir/analogue/analogue.py" "$archive" > "$study_out/result.json"
python "$study_dir/analogue/sensitivity.py" "$archive" > "$study_out/sensitivity.json"
python "$study_dir/measurement/serp_overlap.py" "$archive" > "$study_out/serp_overlap.json"
python "$study_dir/measurement/serp_overlap.py" --general-only "$archive" > "$study_out/serp_overlap_general.json"
python "$study_dir/study_size/paired_power.py" --output "$study_out/paired_power.csv"

cmp "$study_out/result.json" "$study_dir/analogue/result.json"
cmp "$study_out/sensitivity.json" "$study_dir/analogue/sensitivity.json"
cmp "$study_out/serp_overlap.json" "$study_dir/measurement/serp_overlap.json"
cmp "$study_out/serp_overlap_general.json" "$study_dir/measurement/serp_overlap_general.json"
cmp "$study_out/paired_power.csv" "$study_dir/study_size/paired_power.csv"
```

Each archive script also accepts the path to an existing parquet file. Omitting the path fetches the pinned release. The original design and outputs preserve the original seeds. Floating-point output can differ slightly across numerical libraries and hardware.

## Test the launch prototype

Python 3.11 or newer is sufficient. These commands work from the repository root with the standard library alone.

```bash
python -m unittest discover -s evals/strategies/peer_visibility/prototype -v
python evals/strategies/peer_visibility/prototype/peer_entry.py --help
```

With a cohort CSV, substitute the file path and the evaluation cutoff in this example.

```bash
python evals/strategies/peer_visibility/prototype/peer_entry.py launches.csv --as-of 2027-06-01T00:00:00Z
```

Use all preregistered queries for each launch, including searches the site never entered. The inline help specifies observation timestamps, frozen baseline probabilities, and how to encode verified absence and missing readings. The day-30 predictor tests target families observed outside the top 50 on both days 14 and 30. It scores against the exact day-90 reading and reports equal-site-weighted Brier scores on matched rows. Both the frozen baseline and the intercept-only adjustment are comparators. Commercial validation should also score RankSim’s defined outcome window.
