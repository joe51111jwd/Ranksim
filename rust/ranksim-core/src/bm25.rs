//! Okapi BM25 and fielded BM25F scoring over an in-memory corpus.

use std::collections::HashMap;

use rayon::prelude::*;

use crate::textutil::{for_each_search_token, tokenize_for_search};

pub const K1: f64 = 1.5;
pub const B: f64 = 0.75;

const B_FIELD: f64 = 0.75;
const RAYON_THRESHOLD: usize = 64;

const FIELD_NAMES: [&str; 6] = ["title", "h1", "headings", "url", "anchor", "body"];
const FIELD_WEIGHTS: [f64; 6] = [5.0, 4.0, 2.0, 3.0, 4.0, 1.0];

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Bm25fDoc {
    pub title: String,
    pub h1: String,
    pub headings: String,
    pub url: String,
    pub anchor: String,
    pub body: String,
}

fn build_query_index(query: &str) -> (Vec<String>, Vec<usize>) {
    let query_terms = tokenize_for_search(query);
    let mut unique_terms: Vec<String> = Vec::new();
    let mut term_to_idx: HashMap<String, usize> = HashMap::new();
    let mut query_term_indices = Vec::with_capacity(query_terms.len());
    for term in query_terms {
        if let Some(&idx) = term_to_idx.get(&term) {
            query_term_indices.push(idx);
        } else {
            let idx = unique_terms.len();
            term_to_idx.insert(term.clone(), idx);
            unique_terms.push(term);
            query_term_indices.push(idx);
        }
    }
    (unique_terms, query_term_indices)
}

fn extract_doc_tf(doc: &str, term_to_idx: &HashMap<&str, usize>, n_unique: usize) -> (usize, Vec<usize>) {
    let mut dl = 0usize;
    let mut tf = vec![0usize; n_unique];
    for_each_search_token(doc, |token| {
        dl += 1;
        if let Some(&q_idx) = term_to_idx.get(token) {
            tf[q_idx] += 1;
        }
    });
    (dl, tf)
}

/// Return one Okapi BM25 score per document, aligned with `documents`.
pub fn bm25_scores(query: &str, documents: &[String], k1: f64, b: f64) -> Vec<f64> {
    let n_docs = documents.len();
    if n_docs == 0 {
        return Vec::new();
    }
    let (unique_terms, query_term_indices) = build_query_index(query);
    if query_term_indices.is_empty() {
        return vec![0.0; n_docs];
    }

    let term_to_idx: HashMap<&str, usize> = unique_terms
        .iter()
        .enumerate()
        .map(|(i, term)| (term.as_str(), i))
        .collect();
    let n_unique = unique_terms.len();

    let doc_stats: Vec<(usize, Vec<usize>)> = if n_docs >= RAYON_THRESHOLD {
        documents
            .par_iter()
            .map(|doc| extract_doc_tf(doc, &term_to_idx, n_unique))
            .collect()
    } else {
        documents
            .iter()
            .map(|doc| extract_doc_tf(doc, &term_to_idx, n_unique))
            .collect()
    };

    let total_len: usize = doc_stats.iter().map(|(dl, _)| *dl).sum();
    let avgdl = total_len as f64 / n_docs as f64;
    if avgdl == 0.0 {
        return vec![0.0; n_docs];
    }

    let mut df = vec![0usize; n_unique];
    for (_, tf) in &doc_stats {
        for (q_idx, &count) in tf.iter().enumerate() {
            if count > 0 {
                df[q_idx] += 1;
            }
        }
    }

    let n_docs_f = n_docs as f64;
    let idfs: Vec<f64> = df
        .iter()
        .map(|&doc_freq| {
            let doc_freq_f = doc_freq as f64;
            (1.0 + (n_docs_f - doc_freq_f + 0.5) / (doc_freq_f + 0.5)).ln()
        })
        .collect();

    let score_doc = |(dl, tf): &(usize, Vec<usize>)| -> f64 {
        if *dl == 0 {
            return 0.0;
        }
        let dl_f = *dl as f64;
        let mut score = 0.0;
        for &q_idx in &query_term_indices {
            let freq = tf[q_idx];
            if freq == 0 {
                continue;
            }
            let freq_f = freq as f64;
            let denom = freq_f + k1 * (1.0 - b + b * dl_f / avgdl);
            score += idfs[q_idx] * (freq_f * (k1 + 1.0)) / denom;
        }
        score
    };

    if n_docs >= RAYON_THRESHOLD {
        doc_stats.par_iter().map(score_doc).collect()
    } else {
        doc_stats.iter().map(score_doc).collect()
    }
}

/// Document IDs with a positive BM25 score, best first.
///
/// Ties break on original index, then `doc_id`. Documents with score <= 0.0 are omitted.
pub fn bm25_rank(
    query: &str,
    doc_ids: &[String],
    documents: &[String],
) -> Result<Vec<String>, String> {
    if doc_ids.len() != documents.len() {
        return Err("doc_ids and documents must be the same length".to_string());
    }
    let scores = bm25_scores(query, documents, K1, B);
    let mut order: Vec<usize> = (0..doc_ids.len())
        .filter(|&index| scores[index] > 0.0)
        .collect();
    order.sort_by(|&a, &b| {
        (-scores[a])
            .total_cmp(&(-scores[b]))
            .then_with(|| a.cmp(&b))
            .then_with(|| doc_ids[a].cmp(&doc_ids[b]))
    });
    Ok(order.into_iter().map(|index| doc_ids[index].clone()).collect())
}

struct FieldStats {
    len: usize,
    counts: HashMap<usize, usize>,
}

fn extract_field_stats(text: &str, term_to_idx: &HashMap<&str, usize>) -> FieldStats {
    let mut len = 0usize;
    let mut counts: HashMap<usize, usize> = HashMap::new();
    for_each_search_token(text, |token| {
        len += 1;
        if let Some(&q_idx) = term_to_idx.get(token) {
            *counts.entry(q_idx).or_insert(0) += 1;
        }
    });
    FieldStats { len, counts }
}

fn bm25f_scores_impl<'a, F>(query: &str, n_docs: usize, fields_at: F) -> Vec<f64>
where
    F: Fn(usize) -> [&'a str; 6] + Sync,
{
    if n_docs == 0 {
        return Vec::new();
    }
    let (unique_terms, query_term_indices) = build_query_index(query);
    if query_term_indices.is_empty() {
        return vec![0.0; n_docs];
    }

    let term_to_idx: HashMap<&str, usize> = unique_terms
        .iter()
        .enumerate()
        .map(|(i, term)| (term.as_str(), i))
        .collect();
    let n_unique = unique_terms.len();

    let extract_doc = |index: usize| -> [FieldStats; 6] {
        let fields = fields_at(index);
        [
            extract_field_stats(fields[0], &term_to_idx),
            extract_field_stats(fields[1], &term_to_idx),
            extract_field_stats(fields[2], &term_to_idx),
            extract_field_stats(fields[3], &term_to_idx),
            extract_field_stats(fields[4], &term_to_idx),
            extract_field_stats(fields[5], &term_to_idx),
        ]
    };

    let tokenized: Vec<[FieldStats; 6]> = if n_docs >= RAYON_THRESHOLD {
        (0..n_docs).into_par_iter().map(extract_doc).collect()
    } else {
        (0..n_docs).map(extract_doc).collect()
    };

    let mut averages = [0.0f64; 6];
    for (f_idx, avg) in averages.iter_mut().enumerate() {
        let total_len: usize = tokenized.iter().map(|doc| doc[f_idx].len).sum();
        *avg = total_len as f64 / n_docs as f64;
    }

    let mut doc_freq = vec![0usize; n_unique];
    for fields in &tokenized {
        for (q_idx, df) in doc_freq.iter_mut().enumerate() {
            if fields.iter().any(|field| field.counts.contains_key(&q_idx)) {
                *df += 1;
            }
        }
    }

    let n_docs_f = n_docs as f64;
    let idfs: Vec<f64> = doc_freq
        .iter()
        .map(|&df| {
            let df_f = df as f64;
            (1.0 + (n_docs_f - df_f + 0.5) / (df_f + 0.5)).ln()
        })
        .collect();

    let score_doc = |fields: &[FieldStats; 6]| -> f64 {
        let mut score = 0.0;
        for &q_idx in &query_term_indices {
            let mut weighted_tf = 0.0;
            for (f_idx, &weight) in FIELD_WEIGHTS.iter().enumerate() {
                let field = &fields[f_idx];
                if field.len == 0 {
                    continue;
                }
                let tf = match field.counts.get(&q_idx) {
                    Some(&count) if count > 0 => count,
                    _ => continue,
                };
                let average = if averages[f_idx] == 0.0 {
                    1.0
                } else {
                    averages[f_idx]
                };
                let mut norm = 1.0 + B_FIELD * ((field.len as f64 / average) - 1.0);
                if norm <= 0.0 {
                    norm = 1.0;
                }
                weighted_tf += weight * (tf as f64 / norm);
            }
            if weighted_tf == 0.0 {
                continue;
            }
            score += idfs[q_idx] * (weighted_tf * (K1 + 1.0)) / (K1 + weighted_tf);
        }
        score
    };

    if n_docs >= RAYON_THRESHOLD {
        tokenized.par_iter().map(score_doc).collect()
    } else {
        tokenized.iter().map(score_doc).collect()
    }
}

/// Score structured documents represented as field-name to text maps.
pub fn bm25f_scores(query: &str, documents: &[HashMap<String, String>]) -> Vec<f64> {
    bm25f_scores_impl(query, documents.len(), |index| {
        let doc = &documents[index];
        [
            doc.get(FIELD_NAMES[0]).map(String::as_str).unwrap_or(""),
            doc.get(FIELD_NAMES[1]).map(String::as_str).unwrap_or(""),
            doc.get(FIELD_NAMES[2]).map(String::as_str).unwrap_or(""),
            doc.get(FIELD_NAMES[3]).map(String::as_str).unwrap_or(""),
            doc.get(FIELD_NAMES[4]).map(String::as_str).unwrap_or(""),
            doc.get(FIELD_NAMES[5]).map(String::as_str).unwrap_or(""),
        ]
    })
}

/// Score structured `Bm25fDoc` records.
pub fn bm25f_scores_structured(query: &str, documents: &[Bm25fDoc]) -> Vec<f64> {
    bm25f_scores_impl(query, documents.len(), |index| {
        let doc = &documents[index];
        [
            doc.title.as_str(),
            doc.h1.as_str(),
            doc.headings.as_str(),
            doc.url.as_str(),
            doc.anchor.as_str(),
            doc.body.as_str(),
        ]
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bm25_scores_match_python_and_ignore_stopwords() {
        let docs = vec!["trail mix".to_string(), "office cat".to_string()];
        let scores = bm25_scores("the trail", &docs, K1, B);
        assert_eq!(scores[1], 0.0);
        assert!((scores[0] - 2.0f64.ln()).abs() < 1e-15);

        assert_eq!(bm25_scores("the", &[docs[0].clone()], K1, B), vec![0.0]);
        assert_eq!(bm25_scores("trail", &[], K1, B), Vec::<f64>::new());
        assert_eq!(
            bm25_scores("trail", &["".to_string(), "   ".to_string()], K1, B),
            vec![0.0, 0.0]
        );
    }

    #[test]
    fn bm25_scores_duplicate_query_terms_parity() {
        let docs = vec![
            "trail mix hikes".to_string(),
            "mix only".to_string(),
            "".to_string(),
        ];
        let scores = bm25_scores("trail trail mix", &docs, K1, B);
        assert!((scores[0] - 1.7879868641685208).abs() < 1e-15);
        assert!((scores[1] - 0.43119599013370247).abs() < 1e-15);
        assert_eq!(scores[2], 0.0);
    }

    #[test]
    fn bm25_scores_parallel_rayon_path_matches_sequential() {
        let mut docs = Vec::with_capacity(80);
        for i in 0..80 {
            if i % 5 == 0 {
                docs.push(format!("trail mix hike item {i}"));
            } else {
                docs.push(format!("office supplies stapler {i}"));
            }
        }
        let scores = bm25_scores("trail hike", &docs, K1, B);
        assert_eq!(scores.len(), 80);
        for (i, &score) in scores.iter().enumerate() {
            if i % 5 == 0 {
                assert!(score > 0.0);
            } else {
                assert_eq!(score, 0.0);
            }
        }
        // Identical matching documents get identical scores
        assert_eq!(scores[0], scores[5]);
    }

    #[test]
    fn bm25_rank_validates_lengths_and_breaks_ties() {
        let err = bm25_rank("trail", &["a".to_string()], &[]).unwrap_err();
        assert_eq!(err, "doc_ids and documents must be the same length");

        let ids = vec![
            "z".to_string(),
            "a".to_string(),
            "miss".to_string(),
            "b".to_string(),
        ];
        let docs = vec![
            "trail mix".to_string(),
            "trail mix".to_string(),
            "office plants".to_string(),
            "trail mix hike".to_string(),
        ];
        let ranked = bm25_rank("trail mix", &ids, &docs).unwrap();
        // z and a have identical score -> tie breaks on original index (0 before 1)
        assert_eq!(ranked, vec!["z", "a", "b"]);
    }

    #[test]
    fn bm25f_scores_match_python_and_structured_variant() {
        let d0 = HashMap::from([
            ("title".to_string(), "dirtwork software".to_string()),
            ("body".to_string(), "hello".to_string()),
        ]);
        let d1 = HashMap::from([
            ("title".to_string(), "hello".to_string()),
            ("body".to_string(), "dirtwork software".to_string()),
        ]);
        let d2 = HashMap::from([
            ("h1".to_string(), "dirtwork".to_string()),
            ("headings".to_string(), "software guide".to_string()),
            ("url".to_string(), "dirtwork-software".to_string()),
            ("anchor".to_string(), "best dirtwork".to_string()),
            (
                "body".to_string(),
                "dirtwork software tools for crews".to_string(),
            ),
        ]);
        let map_scores = bm25f_scores("dirtwork software", &[d0, d1, d2]);
        assert!((map_scores[0] - 0.4378078446705658).abs() < 1e-15);
        assert!((map_scores[1] - 0.2854106101898192).abs() < 1e-15);
        assert!((map_scores[2] - 0.47059416342736315).abs() < 1e-15);
        assert!(map_scores[0] > map_scores[1]);

        let structured = vec![
            Bm25fDoc {
                title: "dirtwork software".to_string(),
                body: "hello".to_string(),
                ..Default::default()
            },
            Bm25fDoc {
                title: "hello".to_string(),
                body: "dirtwork software".to_string(),
                ..Default::default()
            },
            Bm25fDoc {
                h1: "dirtwork".to_string(),
                headings: "software guide".to_string(),
                url: "dirtwork-software".to_string(),
                anchor: "best dirtwork".to_string(),
                body: "dirtwork software tools for crews".to_string(),
                ..Default::default()
            },
        ];
        let struct_scores = bm25f_scores_structured("dirtwork software", &structured);
        assert_eq!(map_scores, struct_scores);
    }

    #[test]
    fn bm25f_parallel_rayon_path_matches_expected() {
        let mut docs = Vec::with_capacity(70);
        for i in 0..70 {
            docs.push(Bm25fDoc {
                title: if i == 3 {
                    "dirtwork software".to_string()
                } else {
                    "other".to_string()
                },
                body: "general construction notes".to_string(),
                ..Default::default()
            });
        }
        let scores = bm25f_scores_structured("dirtwork software", &docs);
        assert_eq!(scores.len(), 70);
        assert!(scores[3] > 0.0);
        assert_eq!(scores[0], 0.0);
    }
}
