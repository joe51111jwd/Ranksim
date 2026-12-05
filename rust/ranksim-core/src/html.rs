//! Fast HTML extraction, anchor extraction, URL normalization, and passage chunking.

use std::collections::HashSet;
use std::sync::OnceLock;

use rayon::prelude::*;
use scraper::node::Node;
use scraper::{ElementRef, Html, Selector};
use serde_json::Value;
use url::Url;

#[derive(Debug, Clone, Default, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub struct Heading {
    pub level: u8,
    pub text: String,
}

#[derive(Debug, Clone, Default, PartialEq, serde::Serialize, serde::Deserialize)]
pub struct ExtractedPage {
    pub title: String,
    pub meta_description: String,
    pub canonical: String,
    pub h1: String,
    pub headings: Vec<Heading>,
    pub schema_objects: Vec<Value>,
    pub links: Vec<String>,
    pub published: Option<String>,
    pub updated: Option<String>,
    pub main_text: String,
    pub sections: Vec<(String, String)>,
    pub word_count: usize,
}

struct Selectors {
    title: Selector,
    meta: Selector,
    link: Selector,
    h1: Selector,
    h2: Selector,
    h3: Selector,
    script: Selector,
    time: Selector,
    a_href: Selector,
    main: Selector,
    article: Selector,
    body: Selector,
}

fn selectors() -> &'static Selectors {
    static SELECTORS: OnceLock<Selectors> = OnceLock::new();
    SELECTORS.get_or_init(|| Selectors {
        title: Selector::parse("title").expect("valid selector"),
        meta: Selector::parse("meta").expect("valid selector"),
        link: Selector::parse("link").expect("valid selector"),
        h1: Selector::parse("h1").expect("valid selector"),
        h2: Selector::parse("h2").expect("valid selector"),
        h3: Selector::parse("h3").expect("valid selector"),
        script: Selector::parse("script").expect("valid selector"),
        time: Selector::parse("time").expect("valid selector"),
        a_href: Selector::parse("a[href]").expect("valid selector"),
        main: Selector::parse("main").expect("valid selector"),
        article: Selector::parse("article").expect("valid selector"),
        body: Selector::parse("body").expect("valid selector"),
    })
}

#[inline]
fn is_junk_tag(name: &str) -> bool {
    name.eq_ignore_ascii_case("script")
        || name.eq_ignore_ascii_case("style")
        || name.eq_ignore_ascii_case("noscript")
        || name.eq_ignore_ascii_case("nav")
        || name.eq_ignore_ascii_case("footer")
        || name.eq_ignore_ascii_case("form")
        || name.eq_ignore_ascii_case("svg")
        || name.eq_ignore_ascii_case("iframe")
}

#[inline]
fn is_junk_or_in_junk(el: ElementRef<'_>) -> bool {
    if is_junk_tag(el.value().name()) {
        return true;
    }
    el.ancestors().any(|ancestor| {
        ancestor
            .value()
            .as_element()
            .is_some_and(|e| is_junk_tag(e.name()))
    })
}

#[inline]
fn starts_with_ignored_href_prefix(href: &str) -> bool {
    let bytes = href.as_bytes();
    bytes.starts_with(b"#")
        || bytes
            .get(..7)
            .is_some_and(|b| b.eq_ignore_ascii_case(b"mailto:"))
        || bytes
            .get(..11)
            .is_some_and(|b| b.eq_ignore_ascii_case(b"javascript:"))
        || bytes
            .get(..4)
            .is_some_and(|b| b.eq_ignore_ascii_case(b"tel:"))
}

fn resolve_url(base_url: &str, href: &str) -> Option<String> {
    let mut resolved = match Url::parse(base_url) {
        Ok(base) => base.join(href).ok()?,
        Err(_) => Url::parse(href).ok()?,
    };
    resolved.set_fragment(None);
    Some(resolved.into())
}

/// Normalize an HTTP/HTTPS URL, matching `src/aeo/crawl/urls.py::normalize_url`.
pub fn normalize_url(raw: &str, keep_trailing_slash: bool) -> Result<String, String> {
    let trimmed = raw.trim();
    let parsed = Url::parse(trimmed).map_err(|err| format!("Invalid URL: {err}"))?;
    let scheme = parsed.scheme();
    if scheme != "http" && scheme != "https" {
        return Err("Only http and https URLs are supported".to_string());
    }
    if !parsed.username().is_empty() || parsed.password().is_some() {
        return Err("URLs with credentials are not allowed".to_string());
    }
    let host = parsed
        .host_str()
        .filter(|h| !h.is_empty())
        .ok_or_else(|| "URL is missing a host".to_string())?
        .to_ascii_lowercase();
    let netloc = match parsed.port() {
        Some(port)
            if !((scheme == "http" && port == 80) || (scheme == "https" && port == 443)) =>
        {
            format!("{host}:{port}")
        }
        _ => host,
    };
    let mut path = parsed.path();
    if path.is_empty() {
        path = "/";
    }
    if path != "/" && path.ends_with('/') && !keep_trailing_slash {
        path = &path[..path.len() - 1];
    }
    let mut out = format!("{scheme}://{netloc}{path}");
    if let Some(query) = parsed.query() {
        if !query.is_empty() {
            out.push('?');
            out.push_str(query);
        }
    }
    Ok(out)
}

fn get_text_joined(el: ElementRef<'_>, sep: &str) -> String {
    let mut out = String::new();
    for piece in el.text() {
        let trimmed = piece.trim();
        if trimmed.is_empty() {
            continue;
        }
        if !out.is_empty() && !sep.is_empty() {
            out.push_str(sep);
        }
        out.push_str(trimmed);
    }
    out
}

fn whitespace_joined_text(el: ElementRef<'_>) -> String {
    let mut out = String::new();
    for piece in el.text() {
        for word in piece.split_whitespace() {
            if !out.is_empty() {
                out.push(' ');
            }
            out.push_str(word);
        }
    }
    out
}

fn append_non_junk_joined_text(el: ElementRef<'_>, sep: &str, out: &mut String) {
    for node in el.children() {
        match node.value() {
            Node::Text(text) => {
                let trimmed = text.trim();
                if !trimmed.is_empty() {
                    if !out.is_empty() && !sep.is_empty() {
                        out.push_str(sep);
                    }
                    out.push_str(trimmed);
                }
            }
            Node::Element(child_el) => {
                if !is_junk_tag(child_el.name()) {
                    if let Some(child_ref) = ElementRef::wrap(node) {
                        append_non_junk_joined_text(child_ref, sep, out);
                    }
                }
            }
            _ => {}
        }
    }
}

fn non_junk_get_text(el: ElementRef<'_>, sep: &str) -> String {
    let mut out = String::new();
    append_non_junk_joined_text(el, sep, &mut out);
    out
}

fn append_non_junk_ws_text(el: ElementRef<'_>, out: &mut String) {
    for node in el.children() {
        match node.value() {
            Node::Text(text) => {
                for word in text.split_whitespace() {
                    if !out.is_empty() {
                        out.push(' ');
                    }
                    out.push_str(word);
                }
            }
            Node::Element(child_el) => {
                if !is_junk_tag(child_el.name()) {
                    if let Some(child_ref) = ElementRef::wrap(node) {
                        append_non_junk_ws_text(child_ref, out);
                    }
                }
            }
            _ => {}
        }
    }
}

fn non_junk_ws_text(el: ElementRef<'_>) -> String {
    let mut out = String::new();
    append_non_junk_ws_text(el, &mut out);
    out
}

#[derive(Default)]
struct FoundDates {
    published: Option<String>,
    updated: Option<String>,
}

fn walk_dates(node: &Value, found: &mut FoundDates) {
    match node {
        Value::Object(map) => {
            for (key, value) in map {
                let lowered = key.to_ascii_lowercase();
                if (lowered == "datepublished" || lowered == "datecreated") && value.is_string() {
                    if found.published.is_none() {
                        if let Some(s) = value.as_str() {
                            found.published = Some(s.trim().to_string());
                        }
                    }
                } else if (lowered == "datemodified" || lowered == "uploaddate")
                    && value.is_string()
                {
                    if found.updated.is_none() {
                        if let Some(s) = value.as_str() {
                            found.updated = Some(s.trim().to_string());
                        }
                    }
                } else {
                    walk_dates(value, found);
                }
            }
        }
        Value::Array(items) => {
            for item in items {
                walk_dates(item, found);
            }
        }
        _ => {}
    }
}

fn find_root(document: &Html) -> ElementRef<'_> {
    let sel = selectors();
    if let Some(main_el) = document.select(&sel.main).find(|el| !is_junk_or_in_junk(*el)) {
        return main_el;
    }
    if let Some(article_el) = document
        .select(&sel.article)
        .find(|el| !is_junk_or_in_junk(*el))
    {
        return article_el;
    }
    if let Some(body_el) = document.select(&sel.body).find(|el| !is_junk_or_in_junk(*el)) {
        return body_el;
    }
    document.root_element()
}

struct SectionBuilder {
    stack: Vec<String>,
    current: String,
    buffer: Vec<String>,
    sections: Vec<(String, String)>,
}

impl SectionBuilder {
    fn new() -> Self {
        Self {
            stack: Vec::new(),
            current: String::new(),
            buffer: Vec::new(),
            sections: Vec::new(),
        }
    }

    fn flush(&mut self) {
        let joined = self
            .buffer
            .iter()
            .filter(|part| !part.is_empty())
            .map(String::as_str)
            .collect::<Vec<_>>()
            .join("\n");
        let body = joined.trim();
        let text = if !self.current.is_empty() && !body.is_empty() {
            format!("{}\n{}", self.current, body)
        } else if !body.is_empty() {
            body.to_string()
        } else {
            self.current.clone()
        };
        if !text.is_empty() {
            self.sections.push((self.current.clone(), text));
        }
    }

    fn visit_children(&mut self, parent: ElementRef<'_>, inside_block: bool) {
        for node in parent.children() {
            let Some(el) = ElementRef::wrap(node) else {
                continue;
            };
            let tag = el.value().name();
            if is_junk_tag(tag) {
                continue;
            }
            if tag.eq_ignore_ascii_case("h1")
                || tag.eq_ignore_ascii_case("h2")
                || tag.eq_ignore_ascii_case("h3")
            {
                self.flush();
                self.buffer.clear();
                let level: usize = match tag.as_bytes().get(1) {
                    Some(b'1') => 1,
                    Some(b'2') => 2,
                    _ => 3,
                };
                let title = non_junk_ws_text(el);
                self.stack.truncate(level - 1);
                while self.stack.len() < level - 1 {
                    self.stack.push(String::new());
                }
                self.stack.push(title);
                self.current = self
                    .stack
                    .iter()
                    .filter(|part| !part.is_empty())
                    .map(String::as_str)
                    .collect::<Vec<_>>()
                    .join(" > ");
                self.visit_children(el, inside_block);
            } else if tag.eq_ignore_ascii_case("p")
                || tag.eq_ignore_ascii_case("li")
                || tag.eq_ignore_ascii_case("blockquote")
                || tag.eq_ignore_ascii_case("pre")
            {
                if !inside_block {
                    let text = non_junk_get_text(el, " ");
                    if !text.is_empty() {
                        self.buffer.push(text);
                    }
                }
                self.visit_children(el, true);
            } else {
                self.visit_children(el, inside_block);
            }
        }
    }
}

fn sections_from(root: ElementRef<'_>) -> Vec<(String, String)> {
    let mut builder = SectionBuilder::new();
    builder.visit_children(root, false);
    builder.flush();
    if !builder.sections.is_empty() {
        return builder.sections;
    }
    let fallback = non_junk_get_text(root, "\n");
    if !fallback.is_empty() {
        return vec![(String::new(), fallback)];
    }
    Vec::new()
}

/// Extract metadata, headings, schema JSON-LD, links, and sections from raw HTML.
pub fn extract_html(html: &str, base_url: &str) -> ExtractedPage {
    let document = Html::parse_document(html);
    let sel = selectors();
    let mut extracted = ExtractedPage::default();

    if let Some(title_el) = document.select(&sel.title).next() {
        extracted.title = get_text_joined(title_el, " ");
    }

    for tag in document.select(&sel.meta) {
        let name = tag
            .value()
            .attr("name")
            .filter(|s| !s.is_empty())
            .or_else(|| tag.value().attr("property"))
            .unwrap_or("")
            .trim()
            .to_ascii_lowercase();
        let content = tag.value().attr("content").unwrap_or("").trim();
        if content.is_empty() {
            continue;
        }
        if (name == "description" || name == "og:description")
            && extracted.meta_description.is_empty()
        {
            extracted.meta_description = content.to_string();
        }
        if matches!(name.as_str(), "article:published_time" | "date" | "pubdate")
            && extracted.published.is_none()
        {
            extracted.published = Some(content.to_string());
        }
        if matches!(name.as_str(), "article:modified_time" | "og:updated_time")
            && extracted.updated.is_none()
        {
            extracted.updated = Some(content.to_string());
        }
    }

    for link in document.select(&sel.link) {
        let Some(rel) = link.value().attr("rel") else {
            continue;
        };
        let is_canonical = rel
            .split_whitespace()
            .any(|token| token.eq_ignore_ascii_case("canonical"));
        if !is_canonical {
            continue;
        }
        if let Some(href) = link.value().attr("href").filter(|h| !h.is_empty()) {
            if let Some(resolved) = resolve_url(base_url, href) {
                extracted.canonical = resolved;
            }
            break;
        }
    }

    for (level, heading_sel) in [(1u8, &sel.h1), (2u8, &sel.h2), (3u8, &sel.h3)] {
        for heading in document.select(heading_sel) {
            let text = whitespace_joined_text(heading);
            if text.is_empty() {
                continue;
            }
            if level == 1 && extracted.h1.is_empty() {
                extracted.h1 = text.clone();
            }
            extracted.headings.push(Heading { level, text });
        }
    }

    let mut dates = FoundDates::default();
    for script in document.select(&sel.script) {
        let script_type = script.value().attr("type").unwrap_or("");
        if !script_type.to_ascii_lowercase().contains("ld+json") {
            continue;
        }
        let raw: String = script.text().collect();
        let Ok(data) = serde_json::from_str::<Value>(raw.trim()) else {
            continue;
        };
        walk_dates(&data, &mut dates);
        extracted.schema_objects.push(data);
    }
    if extracted.published.is_none() {
        extracted.published = dates.published.filter(|s| !s.is_empty());
    }
    if extracted.updated.is_none() {
        extracted.updated = dates.updated.filter(|s| !s.is_empty());
    }

    if extracted.published.is_none() {
        if let Some(time_el) = document.select(&sel.time).next() {
            let dt = time_el
                .value()
                .attr("datetime")
                .filter(|s| !s.is_empty())
                .map(str::to_string)
                .unwrap_or_else(|| get_text_joined(time_el, ""));
            let trimmed = dt.trim();
            if !trimmed.is_empty() {
                extracted.published = Some(trimmed.to_string());
            }
        }
    }

    let mut seen_links = HashSet::new();
    for anchor in document.select(&sel.a_href) {
        let href = anchor.value().attr("href").unwrap_or("").trim();
        if href.is_empty() || starts_with_ignored_href_prefix(href) {
            continue;
        }
        let Some(absolute) = resolve_url(base_url, href) else {
            continue;
        };
        if !absolute.starts_with("http://") && !absolute.starts_with("https://") {
            continue;
        }
        if seen_links.insert(absolute.clone()) {
            extracted.links.push(absolute);
        }
    }

    let root = find_root(&document);
    let mut sections = sections_from(root);
    let mut structured = sections
        .iter()
        .map(|(_, text)| text.as_str())
        .collect::<Vec<_>>()
        .join("\n\n")
        .trim()
        .to_string();

    let plain = non_junk_ws_text(root);
    let structured_words = crate::textutil::word_count(&structured);
    let plain_words = crate::textutil::word_count(&plain);
    if structured_words < 40 && plain_words >= structured_words + 80 {
        sections = vec![(String::new(), plain.clone())];
        structured = plain;
    }

    extracted.sections = sections;
    extracted.main_text = structured;
    extracted.word_count = crate::textutil::word_count(&extracted.main_text);
    extracted
}

/// Extract a batch of `(html, base_url)` pairs, using Rayon when `items.len() >= 8`.
pub fn extract_html_batch(items: &[(String, String)]) -> Vec<ExtractedPage> {
    if items.len() >= 8 {
        items
            .par_iter()
            .map(|(html, base_url)| extract_html(html, base_url))
            .collect()
    } else {
        items
            .iter()
            .map(|(html, base_url)| extract_html(html, base_url))
            .collect()
    }
}

/// Extract deduplicated normalized `(target_url, anchor_text)` edges from raw HTML.
pub fn extract_anchors(html: &str, base_url: &str) -> Vec<(String, String)> {
    let document = Html::parse_document(html);
    let sel = selectors();
    let mut found = Vec::new();
    let mut seen = HashSet::new();
    for anchor in document.select(&sel.a_href) {
        let href = anchor.value().attr("href").unwrap_or("").trim();
        if href.is_empty() || starts_with_ignored_href_prefix(href) {
            continue;
        }
        let Some(absolute) = resolve_url(base_url, href) else {
            continue;
        };
        if !absolute.starts_with("http://") && !absolute.starts_with("https://") {
            continue;
        }
        let Ok(target) = normalize_url(&absolute, false) else {
            continue;
        };
        if target == base_url || !seen.insert(target.clone()) {
            continue;
        }
        let collapsed = whitespace_joined_text(anchor);
        let text: String = collapsed.chars().take(180).collect();
        found.push((target, text));
    }
    found
}

/// Split extracted sections into passage-sized chunks, matching `src/aeo/crawl/chunk.py`.
pub fn chunk_sections(
    sections: &[(String, String)],
    max_chars: usize,
    overlap: usize,
    limit: usize,
) -> Vec<(String, String)> {
    if limit == 0 || max_chars == 0 {
        return Vec::new();
    }
    let mut chunks = Vec::new();
    for (heading, raw) in sections {
        let text = crate::textutil::normalize_space(raw);
        if text.is_empty() {
            continue;
        }
        let chars: Vec<char> = text.chars().collect();
        let n_chars = chars.len();
        if n_chars <= max_chars {
            chunks.push((heading.clone(), text));
            if chunks.len() >= limit {
                return chunks;
            }
            continue;
        }
        let mut char_byte_offsets: Vec<usize> = text.char_indices().map(|(i, _)| i).collect();
        char_byte_offsets.push(text.len());

        let mut start = 0usize;
        while start < n_chars && chunks.len() < limit {
            let mut end = n_chars.min(start + max_chars);
            if end < n_chars {
                if let Some(rel) = chars[start + 1..end].iter().rposition(|&c| c == ' ') {
                    let space = start + 1 + rel;
                    if space > start {
                        end = space;
                    }
                }
            }
            let piece = text[char_byte_offsets[start]..char_byte_offsets[end]].trim();
            if !piece.is_empty() {
                chunks.push((heading.clone(), piece.to_string()));
            }
            if end >= n_chars {
                break;
            }
            let mut next_start = end.saturating_sub(overlap);
            if next_start <= start {
                next_start = end;
            }
            start = next_start;
        }
        if chunks.len() >= limit {
            return chunks;
        }
    }
    chunks
}

#[cfg(test)]
mod tests {
    use super::*;

    const PAGE: &str = r#"<!doctype html>
<html><head>
<title>Best trail mix for long hikes | Northwind</title>
<meta name="description" content="Salt, carbs, and weight.">
<link rel="canonical" href="/trail-mix">
<meta property="article:modified_time" content="2026-01-15">
<script type="application/ld+json">{"@type":"Article","datePublished":"2026-01-01","headline":"Best trail mix"}</script>
</head>
<body>
<nav>Skip this navigation sentence.</nav>
<header><h1>Best trail mix for long hikes</h1></header>
<main>
<p>The best trail mix for long hikes is almonds and salt.</p>
<h2>How to pack it</h2>
<p>Keep the pouch outside the sleeping bag.</p>
</main>
<a href="/secret">nope</a>
<a href="https://other.example/away">away</a>
</body></html>"#;

    const SAMPLE_HTML: &str = r#"<!doctype html>
<html>
<head>
  <title>Best Emergency Plumbing Software | Northwind</title>
  <meta name="description" content="Dispatch and job costing for plumbing crews.">
  <link rel="canonical" href="/plumbing-software#top">
  <meta property="article:modified_time" content="2026-11-15">
  <script type="application/ld+json">
    {"@context": "https://schema.org", "@type": "Article", "datePublished": "2026-10-01", "headline": "Plumbing Guide"}
  </script>
</head>
<body>
  <nav><a href="/nav-ignored">Navigation menu item</a></nav>
  <main>
    <h1>Emergency Plumbing Dispatch Software</h1>
    <p>Field crews need fast dispatch, invoicing, and job costing on mobile.</p>
    <h2>Pricing and Setup</h2>
    <ul>
      <li>Transparent monthly pricing for 5 to 50 trucks.</li>
      <li>QuickBooks sync out of the box.</li>
    </ul>
    <p>Compare <a href="/compare/servicetitan#pricing">ServiceTitan alternatives</a> and
       <a href="https://rival.example/guide/">industry guides</a>.</p>
  </main>
  <footer>Copyright 2026 Footer noise</footer>
</body>
</html>"#;

    #[test]
    fn extracts_raw_html_fields_and_drops_nav() {
        let extracted = extract_html(PAGE, "https://northwind.example/trail-mix");
        assert!(extracted.title.starts_with("Best trail mix"));
        assert!(extracted.meta_description.starts_with("Salt"));
        assert_eq!(extracted.canonical, "https://northwind.example/trail-mix");
        assert_eq!(extracted.h1, "Best trail mix for long hikes");
        assert_eq!(extracted.updated.as_deref(), Some("2026-01-15"));
        assert_eq!(extracted.published.as_deref(), Some("2026-01-01"));
        assert_eq!(extracted.schema_objects.len(), 1);
        assert_eq!(extracted.schema_objects[0]["@type"], "Article");
        assert!(!extracted.main_text.contains("navigation"));
        assert!(extracted.main_text.contains("almonds"));
        assert!(extracted.main_text.contains("How to pack it"));
        assert!(extracted
            .links
            .contains(&"https://northwind.example/secret".to_string()));
        assert!(extracted
            .links
            .contains(&"https://other.example/away".to_string()));
        assert!(extracted.word_count > 5);
        assert_eq!(
            extracted.headings,
            vec![
                Heading {
                    level: 1,
                    text: "Best trail mix for long hikes".to_string()
                },
                Heading {
                    level: 2,
                    text: "How to pack it".to_string()
                },
            ]
        );
    }

    #[test]
    fn div_text_is_kept_when_paragraphs_are_only_a_stub() {
        let words = vec!["dirtwork"; 100].join(" ");
        let html = format!(
            "<html><head><title>HCSS alternatives</title></head><body><p>See more</p><div>{words}</div></body></html>"
        );
        let extracted = extract_html(
            &html,
            "https://www.facebook.com/fb-answers/hcss-software-alternative/",
        );
        assert!(extracted.word_count > 80);
        assert!(extracted.main_text.contains("dirtwork"));
        assert_eq!(extracted.sections.len(), 1);
        assert_eq!(extracted.sections[0].0, "");
    }

    #[test]
    fn extracts_sample_html_and_anchors() {
        let base = "https://northwind.example/plumbing-software";
        let extracted = extract_html(SAMPLE_HTML, base);
        assert_eq!(
            extracted.title,
            "Best Emergency Plumbing Software | Northwind"
        );
        assert_eq!(
            extracted.canonical,
            "https://northwind.example/plumbing-software"
        );
        assert_eq!(extracted.h1, "Emergency Plumbing Dispatch Software");
        assert_eq!(extracted.published.as_deref(), Some("2026-10-01"));
        assert_eq!(extracted.updated.as_deref(), Some("2026-11-15"));
        assert!(!extracted.main_text.to_lowercase().contains("navigation"));
        assert!(!extracted.main_text.to_lowercase().contains("footer noise"));
        assert!(extracted.main_text.contains("QuickBooks"));
        assert_eq!(
            extracted.links,
            vec![
                "https://northwind.example/nav-ignored",
                "https://northwind.example/compare/servicetitan",
                "https://rival.example/guide/",
            ]
        );

        let anchors = extract_anchors(SAMPLE_HTML, base);
        assert_eq!(
            anchors,
            vec![
                (
                    "https://northwind.example/nav-ignored".to_string(),
                    "Navigation menu item".to_string()
                ),
                (
                    "https://northwind.example/compare/servicetitan".to_string(),
                    "ServiceTitan alternatives".to_string()
                ),
                (
                    "https://rival.example/guide".to_string(),
                    "industry guides".to_string()
                ),
            ]
        );
    }

    #[test]
    fn extract_anchors_skips_self_and_truncates_utf8() {
        let long_anchor = "é".repeat(200);
        let html = format!(
            r##"
            <a href="#frag">frag</a>
            <a href="mailto:test@example.com">mail</a>
            <a href="javascript:void(0)">js</a>
            <a href="tel:12345">tel</a>
            <a href="https://example.com/base/">self</a>
            <a href="/other">{long_anchor}</a>
            <a href="/other">duplicate</a>
            "##
        );
        let anchors = extract_anchors(&html, "https://example.com/base");
        assert_eq!(anchors.len(), 1);
        assert_eq!(anchors[0].0, "https://example.com/other");
        assert_eq!(anchors[0].1.chars().count(), 180);
    }

    #[test]
    fn extract_html_batch_preserves_order_and_uses_rayon() {
        let items: Vec<(String, String)> = (0..10)
            .map(|i| {
                (
                    format!("<html><title>Page {i}</title><body><p>Body {i}</p></body></html>"),
                    format!("https://example.com/p/{i}"),
                )
            })
            .collect();
        let results = extract_html_batch(&items);
        assert_eq!(results.len(), 10);
        for (i, page) in results.iter().enumerate() {
            assert_eq!(page.title, format!("Page {i}"));
            assert_eq!(page.main_text, format!("Body {i}"));
        }
    }

    #[test]
    fn chunk_sections_splits_long_sections_and_handles_utf8() {
        let text = "word ".repeat(400);
        let chunks = chunk_sections(&[("Packing".to_string(), text)], 200, 20, 40);
        assert!(chunks.len() > 1);
        assert!(chunks.len() <= 40);
        assert!(chunks.iter().all(|(h, _)| h == "Packing"));

        let utf8_text = "café ".repeat(50);
        let utf8_chunks = chunk_sections(&[("Café".to_string(), utf8_text)], 30, 5, 40);
        assert!(utf8_chunks.len() > 1);
        assert!(utf8_chunks
            .iter()
            .all(|(_, body)| body.chars().count() <= 30));
    }

    #[test]
    fn normalize_url_matches_python_rules() {
        assert_eq!(
            normalize_url("  HTTPS://Example.COM:443/a/#top  ", false).unwrap(),
            "https://example.com/a"
        );
        assert_eq!(
            normalize_url("https://example.com/a/", true).unwrap(),
            "https://example.com/a/"
        );
        assert_eq!(
            normalize_url("http://example.com:80?q=1#frag", false).unwrap(),
            "http://example.com/?q=1"
        );
        assert_eq!(
            normalize_url("https://example.com:8443/path/?x=1", false).unwrap(),
            "https://example.com:8443/path?x=1"
        );
        assert!(normalize_url("ftp://example.com/file", false).is_err());
        assert!(normalize_url("https://user:pass@example.com/", false).is_err());
        assert!(normalize_url("https://user@example.com/", false).is_err());
        assert!(normalize_url("not-a-url", false).is_err());
    }
}
