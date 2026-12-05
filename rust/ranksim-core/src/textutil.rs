//! Token helpers shared by ranking, fan-out, and on-page checks.

use std::collections::HashSet;

#[inline]
fn is_stopword(token: &str) -> bool {
    matches!(
        token,
        "a" | "an"
            | "and"
            | "are"
            | "as"
            | "at"
            | "be"
            | "by"
            | "for"
            | "from"
            | "how"
            | "in"
            | "is"
            | "it"
            | "of"
            | "on"
            | "or"
            | "that"
            | "the"
            | "this"
            | "to"
            | "was"
            | "were"
            | "what"
            | "when"
            | "where"
            | "which"
            | "who"
            | "why"
            | "with"
    )
}

#[inline]
fn for_each_raw_token<F: FnMut(&str)>(text: &str, mut f: F) {
    let mut buf = String::new();
    if text.is_ascii() {
        let bytes = text.as_bytes();
        let len = bytes.len();
        let mut i = 0;
        while i < len {
            if bytes[i].is_ascii_alphanumeric() {
                let start = i;
                i += 1;
                while i < len && bytes[i].is_ascii_alphanumeric() {
                    i += 1;
                }
                buf.clear();
                buf.reserve(i - start);
                for &b in &bytes[start..i] {
                    buf.push(b.to_ascii_lowercase() as char);
                }
                f(&buf);
            } else {
                i += 1;
            }
        }
    } else {
        for ch in text.chars().flat_map(char::to_lowercase) {
            if matches!(ch, 'a'..='z' | '0'..='9') {
                buf.push(ch);
            } else if !buf.is_empty() {
                f(&buf);
                buf.clear();
            }
        }
        if !buf.is_empty() {
            f(&buf);
        }
    }
}

pub(crate) fn for_each_search_token<F: FnMut(&str)>(text: &str, mut f: F) {
    for_each_raw_token(text, |token| {
        if token.len() > 1 && !is_stopword(token) {
            f(token);
        }
    });
}

/// Extract lowercase ASCII `[a-z0-9]+` tokens after Unicode lowercasing,
/// matching Python's `re.compile(r"[a-z0-9]+").findall(text.lower())`.
pub fn tokenize(text: &str) -> Vec<String> {
    let mut tokens = Vec::new();
    for_each_raw_token(text, |token| tokens.push(token.to_owned()));
    tokens
}

/// Extract search tokens: lowercase `[a-z0-9]+`, length > 1, excluding stopwords.
pub fn tokenize_for_search(text: &str) -> Vec<String> {
    let mut tokens = Vec::new();
    for_each_search_token(text, |token| tokens.push(token.to_owned()));
    tokens
}

/// Extract unique search terms with length >= 3, preserving insertion order.
pub fn salient_terms(text: &str) -> Vec<String> {
    let mut seen = HashSet::new();
    let mut terms = Vec::new();
    for_each_search_token(text, |token| {
        if token.len() >= 3 && !seen.contains(token) {
            let owned = token.to_owned();
            seen.insert(owned.clone());
            terms.push(owned);
        }
    });
    terms
}

/// Count tokens matching `tokenize(text).len()` without allocating Strings.
pub fn word_count(text: &str) -> usize {
    let mut count = 0usize;
    let mut in_token = false;
    if text.is_ascii() {
        for &b in text.as_bytes() {
            if b.is_ascii_alphanumeric() {
                if !in_token {
                    count += 1;
                    in_token = true;
                }
            } else {
                in_token = false;
            }
        }
    } else {
        for ch in text.chars().flat_map(char::to_lowercase) {
            if matches!(ch, 'a'..='z' | '0'..='9') {
                if !in_token {
                    count += 1;
                    in_token = true;
                }
            } else {
                in_token = false;
            }
        }
    }
    count
}

/// Collapse runs of whitespace into single spaces and trim ends.
pub fn normalize_space(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for (idx, part) in text.split_whitespace().enumerate() {
        if idx > 0 {
            out.push(' ');
        }
        out.push_str(part);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tokenize_basic_and_unicode_parity() {
        assert_eq!(tokenize(""), Vec::<String>::new());
        assert_eq!(
            tokenize("Best Trail-Mix 2026!"),
            vec!["best", "trail", "mix", "2026"]
        );
        // Matches Python: tokenize("A\u0130B \u212a9!") -> ['ai', 'b', 'k9']
        assert_eq!(tokenize("A\u{0130}B \u{212a}9!"), vec!["ai", "b", "k9"]);
        // Non-ASCII letters are skipped, acting as delimiters
        assert_eq!(tokenize("café—latte"), vec!["caf", "latte"]);
    }

    #[test]
    fn tokenize_for_search_filters_stopwords_and_short_tokens() {
        assert_eq!(
            tokenize_for_search("The a1 an x-ray is in the box 2026"),
            vec!["a1", "ray", "box", "2026"]
        );
        let all_stops = "a an and are as at be by for from how in is it of on or that the this to was were what when where which who why with";
        assert!(tokenize_for_search(all_stops).is_empty());
    }

    #[test]
    fn salient_terms_preserves_order_and_dedupes() {
        assert_eq!(
            salient_terms("Cat dog cat a1 x23 doggo x23"),
            vec!["cat", "dog", "x23", "doggo"]
        );
        assert!(salient_terms("to be or at in on").is_empty());
    }

    #[test]
    fn word_count_matches_tokenize_len() {
        let samples = [
            "",
            "   ---   ",
            "Hello, world! 123 go.",
            "A\u{0130}B \u{212a}9 café—latte",
            "single",
        ];
        for s in samples {
            assert_eq!(word_count(s), tokenize(s).len(), "failed for {s:?}");
        }
    }

    #[test]
    fn normalize_space_collapses_whitespace() {
        assert_eq!(normalize_space(""), "");
        assert_eq!(normalize_space("   \t\n  "), "");
        assert_eq!(normalize_space("  hello\t\n world   ! "), "hello world !");
    }
}
