//! On-page ranking feature helpers matching `src/aeo/ranksim/features.py`.

use std::collections::{HashMap, HashSet};

use crate::textutil::{for_each_search_token, salient_terms};
use crate::vectors::{cosine, hash_embed, l2_normalize};

/// Piecewise word count quality score matching `features.py::word_count_score`.
pub fn word_count_score(count: usize) -> f64 {
    if count < 150 {
        if count > 0 {
            0.4 * (count as f64 / 150.0)
        } else {
            0.0
        }
    } else if count < 800 {
        0.4 + 0.6 * ((count - 150) as f64 / 650.0)
    } else if count <= 2500 {
        1.0
    } else {
        (1.0 - (count - 2500) as f64 / 5000.0).max(0.3)
    }
}

/// Fraction of each document's search trigrams (first 400 tokens) unique across the corpus.
///
/// Computed in O(N) time via corpus-wide trigram document frequencies:
/// a trigram in document `i` is absent from all other documents iff `doc_freq[gram] == 1`.
pub fn originality_scores(texts: &[String]) -> Vec<f64> {
    if texts.is_empty() {
        return Vec::new();
    }
    let mut token_ids: HashMap<String, u32> = HashMap::new();
    let mut next_id = 0u32;
    let mut doc_grams: Vec<Vec<[u32; 3]>> = Vec::with_capacity(texts.len());
    let mut doc_freq: HashMap<[u32; 3], usize> = HashMap::new();

    for text in texts {
        let mut ids: Vec<u32> = Vec::new();
        for_each_search_token(text, |token| {
            if ids.len() >= 400 {
                return;
            }
            let id = if let Some(&existing) = token_ids.get(token) {
                existing
            } else {
                let id = next_id;
                next_id += 1;
                token_ids.insert(token.to_owned(), id);
                id
            };
            ids.push(id);
        });
        if ids.len() < 3 {
            doc_grams.push(Vec::new());
            continue;
        }
        let mut grams: Vec<[u32; 3]> = ids.windows(3).map(|w| [w[0], w[1], w[2]]).collect();
        grams.sort_unstable();
        grams.dedup();
        for &gram in &grams {
            *doc_freq.entry(gram).or_insert(0) += 1;
        }
        doc_grams.push(grams);
    }

    doc_grams
        .into_iter()
        .map(|grams| {
            if grams.is_empty() {
                0.0
            } else {
                let unique_count = grams.iter().filter(|gram| doc_freq[*gram] == 1).count();
                unique_count as f64 / grams.len() as f64
            }
        })
        .collect()
}

/// Compute `(site_focus, site_radius)` grouped by domain using `hash_embed` centroids.
///
/// Single-page domains receive `(1.0, 0.0)`.
pub fn site_focus_scores(domains: &[String], texts: &[String], dim: usize) -> (Vec<f64>, Vec<f64>) {
    if domains.is_empty() && texts.is_empty() {
        return (Vec::new(), Vec::new());
    }
    assert_eq!(
        domains.len(),
        texts.len(),
        "domains and texts must have the same length"
    );
    let vectors: Vec<Vec<f64>> = texts
        .iter()
        .map(|text| hash_embed(text, dim).unwrap_or_else(|err| panic!("{err}")))
        .collect();

    let n = texts.len();
    let mut focus = vec![0.0; n];
    let mut radius = vec![0.0; n];
    let mut grouped: HashMap<&str, Vec<usize>> = HashMap::new();
    for (index, domain) in domains.iter().enumerate() {
        grouped.entry(domain.as_str()).or_default().push(index);
    }

    for indexes in grouped.values() {
        if indexes.len() < 2 {
            for &index in indexes {
                focus[index] = 1.0;
                radius[index] = 0.0;
            }
            continue;
        }
        let mut centroid = vec![0.0; dim];
        for &index in indexes {
            for (d, &value) in vectors[index].iter().enumerate() {
                centroid[d] += value;
            }
        }
        let count_f = indexes.len() as f64;
        for value in &mut centroid {
            *value /= count_f;
        }
        let centroid = l2_normalize(&centroid);
        for &index in indexes {
            let similarity = cosine(&vectors[index], &centroid).unwrap_or(0.0);
            focus[index] = similarity;
            radius[index] = 1.0 - similarity;
        }
    }

    (focus, radius)
}

/// Sentence-length readability score peaking at 18 words per sentence.
pub fn readability_score(text: &str) -> f64 {
    let mut chunk_count = 0usize;
    let mut total_words = 0usize;
    for part in text.split(['.', '!', '?']) {
        if !part.trim().is_empty() {
            chunk_count += 1;
            total_words += part.split_whitespace().count();
        }
    }
    if chunk_count == 0 {
        return 0.0;
    }
    let average = total_words as f64 / chunk_count as f64;
    1.0 / (1.0 + (average - 18.0).abs() / 18.0)
}

/// Lexical diversity (`unique_search_tokens / total_search_tokens`) scaled by `word_count_score`.
pub fn content_effort_score(body: &str, word_count_val: usize) -> f64 {
    let mut total = 0usize;
    let mut unique: HashSet<String> = HashSet::new();
    for_each_search_token(body, |token| {
        total += 1;
        if !unique.contains(token) {
            unique.insert(token.to_owned());
        }
    });
    if total == 0 {
        return 0.0;
    }
    let unique_ratio = unique.len() as f64 / total as f64;
    unique_ratio * word_count_score(word_count_val)
}

/// Fraction of query + common peer salient terms covered in `page_text`.
pub fn topic_coverage_score(query: &str, page_text: &str, peer_texts: &[String]) -> f64 {
    let mut terms = salient_terms(query);
    let mut term_set: HashSet<String> = terms.iter().cloned().collect();

    if !peer_texts.is_empty() {
        let peer_text = peer_texts.join(" ");
        let peer_lower = peer_text.to_lowercase();
        for term in salient_terms(&peer_text) {
            if peer_lower.matches(term.as_str()).take(2).count() >= 2
                && term_set.insert(term.clone())
            {
                terms.push(term);
            }
        }
    }

    if terms.is_empty() {
        return 0.0;
    }

    let mut page_terms: HashSet<String> = HashSet::new();
    for_each_search_token(page_text, |token| {
        if token.len() >= 3 && !page_terms.contains(token) {
            page_terms.insert(token.to_owned());
        }
    });

    let covered = terms.iter().filter(|term| page_terms.contains(*term)).count();
    covered as f64 / terms.len() as f64
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::vectors::DEFAULT_DIM;

    #[test]
    fn word_count_score_pieces_match_python() {
        assert_eq!(word_count_score(0), 0.0);
        assert!((word_count_score(75) - 0.2).abs() < 1e-15);
        assert!((word_count_score(150) - 0.4).abs() < 1e-15);
        assert!((word_count_score(800) - 1.0).abs() < 1e-15);
        assert_eq!(word_count_score(2500), 1.0);
        assert!((word_count_score(5000) - 0.5).abs() < 1e-15);
        assert_eq!(word_count_score(10000), 0.3);
    }

    #[test]
    fn originality_scores_match_python_on_overlapping_and_short_docs() {
        assert_eq!(originality_scores(&[]), Vec::<f64>::new());
        assert_eq!(originality_scores(&["too short".to_string()]), vec![0.0]);
        assert_eq!(originality_scores(&["one two three".to_string()]), vec![1.0]);

        let texts = vec![
            "Best trail mix Trail mix guide almonds salt raisins chocolate peanuts oats honey"
                .to_string(),
            "Best trail mix Trail mix guide almonds salt raisins cashews pecans maple syrup"
                .to_string(),
            "Tax filing Small business tax quarterly payroll tax forms and deductions".to_string(),
        ];
        let scores = originality_scores(&texts);
        assert!((scores[0] - 0.36363636363636365).abs() < 1e-15);
        assert!((scores[1] - 0.36363636363636365).abs() < 1e-15);
        assert!((scores[2] - 1.0).abs() < 1e-15);
    }

    #[test]
    fn originality_truncates_to_400_search_tokens_and_handles_repeated_trigrams() {
        let mut prefix = String::new();
        for i in 0..400 {
            prefix.push_str(&format!("tok{i} "));
        }
        let doc_a = format!("{prefix}tailone tailtwo tailthree");
        let doc_b = format!("{prefix}diffone difftwo diffthree");
        // Tokens beyond 400 are truncated, so doc_a and doc_b are identical in first 400 tokens.
        assert_eq!(originality_scores(&[doc_a, doc_b]), vec![0.0, 0.0]);

        // Duplicate trigrams within a single doc still count as doc_freq == 1 if absent elsewhere.
        let dup_internal = vec!["alpha beta gamma alpha beta gamma".to_string()];
        assert_eq!(originality_scores(&dup_internal), vec![1.0]);
    }

    #[test]
    fn site_focus_scores_match_python() {
        assert_eq!(site_focus_scores(&[], &[], DEFAULT_DIM), (vec![], vec![]));

        let domains = vec![
            "a.example".to_string(),
            "a.example".to_string(),
            "b.example".to_string(),
        ];
        let texts = vec![
            "Best trail mix Trail mix guide almonds salt raisins chocolate peanuts oats honey"
                .to_string(),
            "Best trail mix Trail mix guide almonds salt raisins cashews pecans maple syrup"
                .to_string(),
            "Tax filing Small business tax quarterly payroll tax forms and deductions".to_string(),
        ];
        let (focus, radius) = site_focus_scores(&domains, &texts, DEFAULT_DIM);
        assert!((focus[0] - 0.9511897312113416).abs() < 1e-15);
        assert!((focus[1] - 0.9511897312113418).abs() < 1e-15);
        assert_eq!(focus[2], 1.0);
        assert!((radius[0] - 0.04881026878865835).abs() < 1e-15);
        assert!((radius[1] - 0.04881026878865824).abs() < 1e-15);
        assert_eq!(radius[2], 0.0);
    }

    #[test]
    fn readability_effort_and_topic_coverage_match_python() {
        assert_eq!(readability_score(""), 0.0);
        assert_eq!(readability_score("... ! ? "), 0.0);
        assert!(
            (readability_score("Hello world! How are you? One two three four.")
                - 0.5454545454545454)
                .abs()
                < 1e-15
        );

        assert_eq!(content_effort_score("", 100), 0.0);
        assert_eq!(content_effort_score("the and or", 100), 0.0);
        assert!(
            (content_effort_score("almonds salt raisins chocolate peanuts oats honey", 7)
                - 0.018666666666666668)
                .abs()
                < 1e-15
        );
        assert!(
            (content_effort_score("quarterly payroll tax forms and deductions", 6) - 0.016).abs()
                < 1e-15
        );

        let page_text =
            "Best trail mix Trail mix guide Packing almonds salt raisins chocolate peanuts oats honey";
        let peer_texts = vec![
            "Best trail mix Trail mix guide".to_string(),
            "Tax filing Small business tax".to_string(),
        ];
        assert!(
            (topic_coverage_score("trail mix", page_text, &peer_texts) - 0.6666666666666666)
                .abs()
                < 1e-15
        );
        assert_eq!(topic_coverage_score("the and", "trail mix", &[]), 0.0);
    }
}
