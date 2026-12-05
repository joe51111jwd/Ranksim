//! Deterministic SHA-256 hashing embeddings, cosine similarity, and vector ranking.

use std::fmt::Write;

use sha2::{Digest, Sha256};

use crate::textutil::for_each_search_token;

pub const DEFAULT_DIM: usize = 64;

/// Cosine similarity between two equal-length vectors. Returns 0.0 if either norm is 0.0.
pub fn cosine(left: &[f64], right: &[f64]) -> Result<f64, String> {
    if left.len() != right.len() {
        return Err("vectors must have the same dimension".to_string());
    }
    let mut dot = 0.0;
    let mut left_norm = 0.0;
    let mut right_norm = 0.0;
    for (&a, &b) in left.iter().zip(right.iter()) {
        dot += a * b;
        left_norm += a * a;
        right_norm += b * b;
    }
    if left_norm == 0.0 || right_norm == 0.0 {
        return Ok(0.0);
    }
    Ok(dot / (left_norm * right_norm).sqrt())
}

/// Return an L2-normalized copy of `vector`, or a copy unchanged if its norm is 0.0.
///
/// Uses Neumaier compensated summation for full precision (and exact parity with
/// Python 3.12's compensated `sum()`).
pub fn l2_normalize(vector: &[f64]) -> Vec<f64> {
    let mut sum_sq = 0.0_f64;
    let mut comp = 0.0_f64;
    for &value in vector {
        let sq = value * value;
        let t = sum_sq + sq;
        if sum_sq.abs() >= sq.abs() {
            comp += (sum_sq - t) + sq;
        } else {
            comp += (sq - t) + sum_sq;
        }
        sum_sq = t;
    }
    let norm = (sum_sq + comp).sqrt();
    if norm == 0.0 {
        return vector.to_vec();
    }
    vector.iter().map(|&value| value / norm).collect()
}

/// Deterministic signed feature-hashing embedding matching Python `hash_embed` bit-for-bit.
pub fn hash_embed(text: &str, dim: usize) -> Result<Vec<f64>, String> {
    if dim < 8 {
        return Err("embedding dim must be at least 8".to_string());
    }
    let mut vector = vec![0.0; dim];
    for_each_search_token(text, |token| {
        let digest = Sha256::digest(token.as_bytes());
        let index = u32::from_be_bytes([digest[0], digest[1], digest[2], digest[3]]) as usize % dim;
        let sign = if digest[4] % 2 == 0 { 1.0 } else { -1.0 };
        vector[index] += sign;
    });
    Ok(l2_normalize(&vector))
}

/// Format a float slice as a pgvector text literal, e.g. `[0.100000,-0.200000]`.
pub fn format_vector_literal(vector: &[f64]) -> String {
    let mut out = String::with_capacity(vector.len() * 10 + 2);
    out.push('[');
    for (idx, value) in vector.iter().enumerate() {
        if idx > 0 {
            out.push(',');
        }
        let _ = write!(out, "{value:.6}");
    }
    out.push(']');
    out
}

/// Rank documents by cosine similarity against `query_vector`, skipping dimension mismatches.
pub fn vector_rank(
    query_vector: &[f64],
    doc_ids: &[String],
    embeddings: &[Vec<f64>],
    ordinals: &[i64],
    min_cosine: f64,
) -> Result<Vec<String>, String> {
    if doc_ids.len() != embeddings.len() || doc_ids.len() != ordinals.len() {
        return Err("doc_ids, embeddings, and ordinals must be the same length".to_string());
    }
    let mut scored: Vec<(f64, i64, &str)> = Vec::new();
    for i in 0..doc_ids.len() {
        let embedding = &embeddings[i];
        if embedding.len() != query_vector.len() {
            continue;
        }
        let score = cosine(query_vector, embedding)?;
        if score >= min_cosine {
            scored.push((score, ordinals[i], doc_ids[i].as_str()));
        }
    }
    scored.sort_by(|a, b| {
        (-a.0)
            .total_cmp(&(-b.0))
            .then_with(|| a.1.cmp(&b.1))
            .then_with(|| a.2.cmp(b.2))
    });
    Ok(scored.into_iter().map(|(_, _, id)| id.to_owned()).collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cosine_and_normalize_handle_zeros_and_errors() {
        assert_eq!(
            cosine(&[1.0, 2.0], &[1.0]).unwrap_err(),
            "vectors must have the same dimension"
        );
        assert_eq!(cosine(&[0.0, 0.0], &[1.0, 2.0]).unwrap(), 0.0);
        assert_eq!(cosine(&[], &[]).unwrap(), 0.0);
        assert_eq!(l2_normalize(&[0.0, 0.0]), vec![0.0, 0.0]);
        assert_eq!(l2_normalize(&[3.0, 4.0]), vec![0.6, 0.8]);
    }

    #[test]
    fn hash_embed_matches_python_bit_for_bit() {
        assert_eq!(
            hash_embed("trail mix", 7).unwrap_err(),
            "embedding dim must be at least 8"
        );
        let left = hash_embed("Trail mix for hikes", DEFAULT_DIM).unwrap();
        let right = hash_embed("trail mix for hikes", DEFAULT_DIM).unwrap();
        assert_eq!(left, right);
        assert!((cosine(&left, &left).unwrap() - 1.0).abs() < 1e-15);

        let related = hash_embed("hikes trail mix almonds", DEFAULT_DIM).unwrap();
        let unrelated = hash_embed("municipal bond yields", DEFAULT_DIM).unwrap();
        let cos_related = cosine(&left, &related).unwrap();
        assert!((cos_related - 0.8660254037844388).abs() < 1e-15);
        assert!(cosine(&left, &unrelated).unwrap() < cos_related);

        let v8 = hash_embed("Trail mix for hikes", 8).unwrap();
        assert_eq!(
            format_vector_literal(&v8),
            "[0.000000,0.577350,0.000000,-0.577350,0.000000,-0.577350,0.000000,0.000000]"
        );

        let empty = hash_embed("the and or", 8).unwrap();
        assert_eq!(empty, vec![0.0; 8]);
    }

    #[test]
    fn format_vector_literal_edge_cases() {
        assert_eq!(format_vector_literal(&[]), "[]");
        assert_eq!(
            format_vector_literal(&[0.1, -0.2, 0.0]),
            "[0.100000,-0.200000,0.000000]"
        );
    }

    #[test]
    fn vector_rank_skips_mismatched_dims_and_breaks_ties() {
        let q = vec![1.0, 0.0];
        let ids = vec![
            "bad_dim".to_string(),
            "z_ord1".to_string(),
            "a_ord1".to_string(),
            "best".to_string(),
            "weak".to_string(),
        ];
        let embs = vec![
            vec![1.0, 0.0, 0.0],
            vec![0.6, 0.8],
            vec![0.6, 0.8],
            vec![1.0, 0.0],
            vec![0.1, 0.99],
        ];
        let ordinals = vec![0, 1, 1, 5, 2];
        let ranked = vector_rank(&q, &ids, &embs, &ordinals, 0.2).unwrap();
        // best has cosine 1.0; a_ord1 and z_ord1 tie on score 0.6 and ordinal 1 -> a_ord1 before z_ord1
        assert_eq!(ranked, vec!["best", "a_ord1", "z_ord1"]);
    }
}
