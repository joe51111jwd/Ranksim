//! Compiled Rust working layer for Ranksim.

pub mod bm25;
pub mod features;
pub mod graph;
pub mod html;
pub mod rrf;
pub mod textutil;
pub mod vectors;

#[cfg(feature = "python")]
mod py_bindings {
    use std::collections::HashMap;

    use pyo3::exceptions::PyValueError;
    use pyo3::prelude::*;
    use pyo3::types::{PyDict, PyList};

    #[pyfunction]
    fn backend_info(py: Python<'_>) -> PyResult<Py<PyDict>> {
        let dict = PyDict::new(py);
        dict.set_item("backend", "rust")?;
        dict.set_item("crate", "ranksim-core")?;
        dict.set_item("version", env!("CARGO_PKG_VERSION"))?;
        Ok(dict.unbind())
    }

    // ---- textutil ----

    #[pyfunction]
    fn tokenize(text: &str) -> Vec<String> {
        crate::textutil::tokenize(text)
    }

    #[pyfunction]
    fn tokenize_for_search(text: &str) -> Vec<String> {
        crate::textutil::tokenize_for_search(text)
    }

    #[pyfunction]
    fn salient_terms(text: &str) -> Vec<String> {
        crate::textutil::salient_terms(text)
    }

    #[pyfunction]
    fn word_count(text: &str) -> usize {
        crate::textutil::word_count(text)
    }

    #[pyfunction]
    fn normalize_space(text: &str) -> String {
        crate::textutil::normalize_space(text)
    }

    // ---- bm25 ----

    #[pyfunction]
    #[pyo3(signature = (query, documents, k1 = 1.5, b = 0.75))]
    fn bm25_scores(
        py: Python<'_>,
        query: &str,
        documents: Vec<String>,
        k1: f64,
        b: f64,
    ) -> Vec<f64> {
        py.allow_threads(|| crate::bm25::bm25_scores(query, &documents, k1, b))
    }

    #[pyfunction]
    fn bm25_rank(
        py: Python<'_>,
        query: &str,
        doc_ids: Vec<String>,
        documents: Vec<String>,
    ) -> PyResult<Vec<String>> {
        py.allow_threads(|| crate::bm25::bm25_rank(query, &doc_ids, &documents))
            .map_err(PyValueError::new_err)
    }

    #[pyfunction]
    fn bm25f_scores(
        py: Python<'_>,
        query: &str,
        documents: Vec<HashMap<String, String>>,
    ) -> Vec<f64> {
        py.allow_threads(|| crate::bm25::bm25f_scores(query, &documents))
    }

    // ---- vectors ----

    #[pyfunction]
    fn cosine(left: Vec<f64>, right: Vec<f64>) -> PyResult<f64> {
        crate::vectors::cosine(&left, &right).map_err(PyValueError::new_err)
    }

    #[pyfunction]
    fn l2_normalize(vector: Vec<f64>) -> Vec<f64> {
        crate::vectors::l2_normalize(&vector)
    }

    #[pyfunction]
    #[pyo3(signature = (text, dim = 64))]
    fn hash_embed(text: &str, dim: usize) -> PyResult<Vec<f64>> {
        crate::vectors::hash_embed(text, dim).map_err(PyValueError::new_err)
    }

    #[pyfunction]
    fn format_vector_literal(vector: Vec<f64>) -> String {
        crate::vectors::format_vector_literal(&vector)
    }

    #[pyfunction]
    #[pyo3(signature = (query_vector, doc_ids, embeddings, ordinals, min_cosine = 0.2))]
    fn vector_rank(
        py: Python<'_>,
        query_vector: Vec<f64>,
        doc_ids: Vec<String>,
        embeddings: Vec<Vec<f64>>,
        ordinals: Vec<i64>,
        min_cosine: f64,
    ) -> PyResult<Vec<String>> {
        py.allow_threads(|| {
            crate::vectors::vector_rank(&query_vector, &doc_ids, &embeddings, &ordinals, min_cosine)
        })
        .map_err(PyValueError::new_err)
    }

    // ---- rrf ----

    #[pyfunction]
    #[pyo3(signature = (rankings, k = 60))]
    fn reciprocal_rank_fusion(
        rankings: Vec<Vec<String>>,
        k: usize,
    ) -> PyResult<Vec<(String, f64)>> {
        crate::rrf::reciprocal_rank_fusion(&rankings, k).map_err(PyValueError::new_err)
    }

    // ---- graph ----

    #[pyfunction]
    fn domain_of(url: &str) -> String {
        crate::graph::domain_of(url)
    }

    #[pyfunction]
    #[pyo3(signature = (edges, damping = 0.85, iterations = 30))]
    fn pagerank(
        py: Python<'_>,
        edges: Vec<(String, String)>,
        damping: f64,
        iterations: usize,
    ) -> HashMap<String, f64> {
        py.allow_threads(|| crate::graph::pagerank(&edges, damping, iterations))
    }

    #[pyfunction]
    #[pyo3(signature = (edges, damping = 0.85, iterations = 30))]
    fn domain_pagerank(
        py: Python<'_>,
        edges: Vec<(String, String)>,
        damping: f64,
        iterations: usize,
    ) -> HashMap<String, f64> {
        py.allow_threads(|| crate::graph::domain_pagerank(&edges, damping, iterations))
    }

    // ---- html ----

    #[pyfunction]
    #[pyo3(signature = (url, keep_trailing_slash = false))]
    fn normalize_url(url: &str, keep_trailing_slash: bool) -> PyResult<String> {
        crate::html::normalize_url(url, keep_trailing_slash).map_err(PyValueError::new_err)
    }

    #[pyfunction]
    fn extract_html_json(py: Python<'_>, html: &str, base_url: &str) -> PyResult<String> {
        let page = py.allow_threads(|| crate::html::extract_html(html, base_url));
        serde_json::to_string(&page).map_err(|err| PyValueError::new_err(err.to_string()))
    }

    #[pyfunction]
    fn extract_html_dict(py: Python<'_>, html: &str, base_url: &str) -> PyResult<Py<PyDict>> {
        let page = py.allow_threads(|| crate::html::extract_html(html, base_url));
        let dict = PyDict::new(py);
        dict.set_item("title", page.title)?;
        dict.set_item("meta_description", page.meta_description)?;
        dict.set_item("canonical", page.canonical)?;
        dict.set_item("h1", page.h1)?;

        let headings_list = PyList::empty(py);
        for heading in page.headings {
            let item = PyDict::new(py);
            item.set_item("level", heading.level)?;
            item.set_item("text", heading.text)?;
            headings_list.append(item)?;
        }
        dict.set_item("headings", headings_list)?;

        let schema_objects_json = serde_json::to_string(&page.schema_objects)
            .map_err(|err| PyValueError::new_err(err.to_string()))?;
        dict.set_item("schema_objects_json", schema_objects_json)?;
        dict.set_item("links", page.links)?;
        dict.set_item("published", page.published)?;
        dict.set_item("updated", page.updated)?;
        dict.set_item("main_text", page.main_text)?;
        dict.set_item("sections", page.sections)?;
        dict.set_item("word_count", page.word_count)?;
        Ok(dict.unbind())
    }

    #[pyfunction]
    fn extract_html_batch_json(
        py: Python<'_>,
        items: Vec<(String, String)>,
    ) -> PyResult<String> {
        let pages = py.allow_threads(|| crate::html::extract_html_batch(&items));
        serde_json::to_string(&pages).map_err(|err| PyValueError::new_err(err.to_string()))
    }

    #[pyfunction]
    fn extract_anchors(py: Python<'_>, html: &str, base_url: &str) -> Vec<(String, String)> {
        py.allow_threads(|| crate::html::extract_anchors(html, base_url))
    }

    #[pyfunction]
    #[pyo3(signature = (sections, max_chars = 900, overlap = 120, limit = 40))]
    fn chunk_sections(
        sections: Vec<(String, String)>,
        max_chars: usize,
        overlap: usize,
        limit: usize,
    ) -> Vec<(String, String)> {
        crate::html::chunk_sections(&sections, max_chars, overlap, limit)
    }

    // ---- features ----

    #[pyfunction]
    fn originality_scores(py: Python<'_>, texts: Vec<String>) -> Vec<f64> {
        py.allow_threads(|| crate::features::originality_scores(&texts))
    }

    #[pyfunction]
    #[pyo3(signature = (domains, texts, dim = 64))]
    fn site_focus_scores(
        py: Python<'_>,
        domains: Vec<String>,
        texts: Vec<String>,
        dim: usize,
    ) -> PyResult<(Vec<f64>, Vec<f64>)> {
        if domains.len() != texts.len() {
            return Err(PyValueError::new_err(
                "domains and texts must have the same length",
            ));
        }
        if dim < 8 {
            return Err(PyValueError::new_err(
                "embedding dim must be at least 8",
            ));
        }
        Ok(py.allow_threads(|| crate::features::site_focus_scores(&domains, &texts, dim)))
    }

    #[pyfunction]
    fn readability_score(text: &str) -> f64 {
        crate::features::readability_score(text)
    }

    #[pyfunction]
    fn content_effort_score(body: &str, word_count: usize) -> f64 {
        crate::features::content_effort_score(body, word_count)
    }

    #[pyfunction]
    fn topic_coverage_score(query: &str, page_text: &str, peer_texts: Vec<String>) -> f64 {
        crate::features::topic_coverage_score(query, page_text, &peer_texts)
    }

    pub(super) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
        m.add_function(wrap_pyfunction!(backend_info, m)?)?;
        m.add_function(wrap_pyfunction!(tokenize, m)?)?;
        m.add_function(wrap_pyfunction!(tokenize_for_search, m)?)?;
        m.add_function(wrap_pyfunction!(salient_terms, m)?)?;
        m.add_function(wrap_pyfunction!(word_count, m)?)?;
        m.add_function(wrap_pyfunction!(normalize_space, m)?)?;
        m.add_function(wrap_pyfunction!(bm25_scores, m)?)?;
        m.add_function(wrap_pyfunction!(bm25_rank, m)?)?;
        m.add_function(wrap_pyfunction!(bm25f_scores, m)?)?;
        m.add_function(wrap_pyfunction!(cosine, m)?)?;
        m.add_function(wrap_pyfunction!(l2_normalize, m)?)?;
        m.add_function(wrap_pyfunction!(hash_embed, m)?)?;
        m.add_function(wrap_pyfunction!(format_vector_literal, m)?)?;
        m.add_function(wrap_pyfunction!(vector_rank, m)?)?;
        m.add_function(wrap_pyfunction!(reciprocal_rank_fusion, m)?)?;
        m.add_function(wrap_pyfunction!(domain_of, m)?)?;
        m.add_function(wrap_pyfunction!(pagerank, m)?)?;
        m.add_function(wrap_pyfunction!(domain_pagerank, m)?)?;
        m.add_function(wrap_pyfunction!(normalize_url, m)?)?;
        m.add_function(wrap_pyfunction!(extract_html_json, m)?)?;
        m.add_function(wrap_pyfunction!(extract_html_dict, m)?)?;
        m.add_function(wrap_pyfunction!(extract_html_batch_json, m)?)?;
        m.add_function(wrap_pyfunction!(extract_anchors, m)?)?;
        m.add_function(wrap_pyfunction!(chunk_sections, m)?)?;
        m.add_function(wrap_pyfunction!(originality_scores, m)?)?;
        m.add_function(wrap_pyfunction!(site_focus_scores, m)?)?;
        m.add_function(wrap_pyfunction!(readability_score, m)?)?;
        m.add_function(wrap_pyfunction!(content_effort_score, m)?)?;
        m.add_function(wrap_pyfunction!(topic_coverage_score, m)?)?;
        Ok(())
    }
}

#[cfg(feature = "python")]
use pyo3::prelude::*;

#[cfg(feature = "python")]
#[pymodule]
fn ranksim_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    py_bindings::register(m)
}
