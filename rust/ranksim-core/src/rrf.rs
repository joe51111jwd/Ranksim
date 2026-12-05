//! Reciprocal rank fusion.

use std::collections::{HashMap, HashSet};

/// Fuse ranked ID lists with `1.0 / (k + rank)` using 1-based ranks.
///
/// Duplicate IDs within a single ranking list are ignored after their first
/// occurrence without incrementing the rank counter. Ties break ascending by `doc_id`.
pub fn reciprocal_rank_fusion(
    rankings: &[Vec<String>],
    k: usize,
) -> Result<Vec<(String, f64)>, String> {
    if k < 1 {
        return Err("k must be at least 1".to_string());
    }
    let k_f = k as f64;
    let mut scores: HashMap<&str, f64> = HashMap::new();
    for ranking in rankings {
        let mut seen: HashSet<&str> = HashSet::with_capacity(ranking.len());
        let mut rank = 0usize;
        for doc_id in ranking {
            if !seen.insert(doc_id.as_str()) {
                continue;
            }
            rank += 1;
            let entry = scores.entry(doc_id.as_str()).or_insert(0.0);
            *entry += 1.0 / (k_f + rank as f64);
        }
    }
    let mut fused: Vec<(String, f64)> = scores
        .into_iter()
        .map(|(doc_id, score)| (doc_id.to_owned(), score))
        .collect();
    fused.sort_by(|a, b| (-a.1).total_cmp(&(-b.1)).then_with(|| a.0.cmp(&b.0)));
    Ok(fused)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rrf_rejects_zero_k() {
        assert_eq!(
            reciprocal_rank_fusion(&[], 0).unwrap_err(),
            "k must be at least 1"
        );
    }

    #[test]
    fn rrf_order_and_scores_match_python() {
        let rankings = vec![
            vec!["d1".to_string(), "d2".to_string(), "d3".to_string()],
            vec!["d3".to_string(), "d2".to_string(), "d4".to_string()],
        ];
        let fused = reciprocal_rank_fusion(&rankings, 60).unwrap();
        let ids: Vec<&str> = fused.iter().map(|(id, _)| id.as_str()).collect();
        assert_eq!(ids, vec!["d3", "d2", "d1", "d4"]);
        let map: HashMap<String, f64> = fused.into_iter().collect();
        assert_eq!(map["d1"], 1.0 / 61.0);
        assert_eq!(map["d2"], 1.0 / 62.0 + 1.0 / 62.0);
        assert_eq!(map["d3"], 1.0 / 63.0 + 1.0 / 61.0);
        assert_eq!(map["d4"], 1.0 / 63.0);
    }

    #[test]
    fn rrf_dedupes_within_list_without_advancing_rank() {
        let rankings = vec![vec!["a".to_string(), "a".to_string(), "b".to_string()]];
        let fused = reciprocal_rank_fusion(&rankings, 60).unwrap();
        assert_eq!(
            fused,
            vec![
                ("a".to_string(), 1.0 / 61.0),
                ("b".to_string(), 1.0 / 62.0)
            ]
        );
    }

    #[test]
    fn rrf_breaks_ties_lexicographically() {
        let rankings = vec![
            vec!["b".to_string(), "a".to_string()],
            vec!["a".to_string(), "b".to_string()],
        ];
        let fused = reciprocal_rank_fusion(&rankings, 1).unwrap();
        assert_eq!(fused[0].0, "a");
        assert_eq!(fused[1].0, "b");
        assert_eq!(fused[0].1, fused[1].1);
    }
}
