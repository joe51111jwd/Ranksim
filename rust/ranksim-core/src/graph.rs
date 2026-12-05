//! URL domain extraction and PageRank over crawled link graphs.

use std::collections::HashMap;

use url::Url;

fn fallback_host(raw_url: &str) -> String {
    let Some(scheme_end) = raw_url.find("://") else {
        return String::new();
    };
    let scheme = &raw_url[..scheme_end];
    if scheme.is_empty()
        || !scheme
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'+' | b'-' | b'.'))
    {
        return String::new();
    }
    let after_scheme = &raw_url[scheme_end + 3..];
    let authority_end = after_scheme
        .find(['/', '?', '#'])
        .unwrap_or(after_scheme.len());
    let authority = &after_scheme[..authority_end];
    let host_port = match authority.rsplit_once('@') {
        Some((_, hp)) => hp,
        None => authority,
    };
    if host_port.is_empty() {
        return String::new();
    }
    let host = if let Some(rest) = host_port.strip_prefix('[') {
        match rest.find(']') {
            Some(end) => &rest[..end],
            None => return String::new(),
        }
    } else {
        match host_port.rsplit_once(':') {
            Some((h, _)) => h,
            None => host_port,
        }
    };
    host.to_lowercase()
}

/// Extract lowercased hostname with one leading `"www."` stripped, matching `urls.py::domain_of`.
pub fn domain_of(raw_url: &str) -> String {
    let parsed = Url::parse(raw_url).or_else(|err| {
        if raw_url.starts_with("//") {
            Url::parse(&format!("http:{raw_url}"))
        } else {
            Err(err)
        }
    });
    let host = match parsed {
        Ok(ref url) => match url.host_str() {
            Some(h) => h.to_lowercase(),
            None => return String::new(),
        },
        Err(_) => fallback_host(raw_url),
    };
    if host.is_empty() {
        return host;
    }
    let trimmed = host
        .strip_prefix('[')
        .and_then(|s| s.strip_suffix(']'))
        .unwrap_or(&host);
    trimmed.strip_prefix("www.").unwrap_or(trimmed).to_string()
}

/// Standard PageRank matching `src/aeo/ranksim/graph.py::pagerank`.
///
/// Empty endpoints and self-loops (`source == target`) are ignored. Duplicate
/// edges are collapsed to a single directed edge. Nodes with no out-links
/// distribute their mass evenly across all nodes.
pub fn pagerank(
    edges: &[(String, String)],
    damping: f64,
    iterations: usize,
) -> HashMap<String, f64> {
    let mut node_to_id: HashMap<&str, usize> = HashMap::new();
    let mut id_to_node: Vec<&str> = Vec::new();
    let mut outgoing: Vec<Vec<usize>> = Vec::new();

    for (source, target) in edges {
        if source.is_empty() || target.is_empty() || source == target {
            continue;
        }
        let src_id = if let Some(&id) = node_to_id.get(source.as_str()) {
            id
        } else {
            let id = id_to_node.len();
            node_to_id.insert(source.as_str(), id);
            id_to_node.push(source.as_str());
            outgoing.push(Vec::new());
            id
        };
        let tgt_id = if let Some(&id) = node_to_id.get(target.as_str()) {
            id
        } else {
            let id = id_to_node.len();
            node_to_id.insert(target.as_str(), id);
            id_to_node.push(target.as_str());
            outgoing.push(Vec::new());
            id
        };
        outgoing[src_id].push(tgt_id);
    }

    let count = id_to_node.len();
    if count == 0 {
        return HashMap::new();
    }

    let mut dangling_nodes: Vec<usize> = Vec::new();
    for (node_id, targets) in outgoing.iter_mut().enumerate() {
        if targets.is_empty() {
            dangling_nodes.push(node_id);
        } else {
            targets.sort_unstable();
            targets.dedup();
        }
    }

    let count_f = count as f64;
    let mut rank = vec![1.0 / count_f; count];
    let mut updated = vec![0.0; count];
    let teleport = (1.0 - damping) / count_f;

    for _ in 0..iterations {
        let dangling: f64 = dangling_nodes.iter().map(|&node_id| rank[node_id]).sum();
        let share_dangling = damping * dangling / count_f;
        updated.fill(teleport + share_dangling);

        for (source, targets) in outgoing.iter().enumerate() {
            if targets.is_empty() {
                continue;
            }
            let portion = damping * rank[source] / targets.len() as f64;
            for &target in targets {
                updated[target] += portion;
            }
        }
        std::mem::swap(&mut rank, &mut updated);
    }

    id_to_node
        .into_iter()
        .zip(rank)
        .map(|(node, score)| (node.to_owned(), score))
        .collect()
}

/// Domain-level PageRank using `domain_of` on each edge endpoint.
pub fn domain_pagerank(
    edges: &[(String, String)],
    damping: f64,
    iterations: usize,
) -> HashMap<String, f64> {
    let mut domain_edges = Vec::with_capacity(edges.len());
    for (source, target) in edges {
        let left = domain_of(source);
        let right = domain_of(target);
        if !left.is_empty() && !right.is_empty() {
            domain_edges.push((left, right));
        }
    }
    pagerank(&domain_edges, damping, iterations)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn domain_of_matches_python_urlsplit() {
        assert_eq!(domain_of(""), "");
        assert_eq!(domain_of("not a url"), "");
        assert_eq!(domain_of("www.example.com/foo"), "");
        assert_eq!(domain_of("mailto:user@example.com"), "");
        assert_eq!(domain_of("https://www.Example.COM/path"), "example.com");
        assert_eq!(
            domain_of("http://sub.www.example.com:8080/a"),
            "sub.www.example.com"
        );
        assert_eq!(domain_of("//www.example.com/a"), "example.com");
        assert_eq!(domain_of("https://[::1]:8080/a"), "::1");
        assert_eq!(
            domain_of("https://user@WWW.Example.com:8443/foo"),
            "example.com"
        );
        assert_eq!(
            domain_of("https://WWW.WWW.example.com/"),
            "www.example.com"
        );
        // Fallback path when port is malformed
        assert_eq!(
            domain_of("https://WWW.Example.com:badport/path"),
            "example.com"
        );
    }

    #[test]
    fn pagerank_sends_mass_and_matches_python() {
        assert!(pagerank(&[], 0.85, 30).is_empty());
        assert!(pagerank(&[("a".to_string(), "a".to_string())], 0.85, 30).is_empty());
        assert!(pagerank(&[("".to_string(), "b".to_string())], 0.85, 30).is_empty());

        let simple = pagerank(
            &[(
                "https://a.example/".to_string(),
                "https://b.example/".to_string(),
            )],
            0.85,
            30,
        );
        assert!(simple["https://b.example/"] > simple["https://a.example/"]);

        let edges = vec![
            ("a".to_string(), "b".to_string()),
            ("a".to_string(), "b".to_string()), // duplicate collapsed
            ("a".to_string(), "a".to_string()), // self-loop ignored
            ("b".to_string(), "c".to_string()),
            ("c".to_string(), "a".to_string()),
            ("c".to_string(), "d".to_string()),
        ];
        let ranks = pagerank(&edges, 0.85, 30);
        assert!((ranks["a"] - 0.21376235269194255).abs() < 1e-12);
        assert!((ranks["b"] - 0.26462193497318964).abs() < 1e-12);
        assert!((ranks["c"] - 0.30785335964292526).abs() < 1e-12);
        assert!((ranks["d"] - 0.21376235269194255).abs() < 1e-12);
        let total: f64 = ranks.values().sum();
        assert!((total - 1.0).abs() < 1e-12);
    }

    #[test]
    fn domain_pagerank_ignores_same_domain_links_and_matches_python() {
        let edges = vec![
            (
                "https://www.a.com/1".to_string(),
                "https://b.com/2".to_string(),
            ),
            (
                "https://a.com/3".to_string(),
                "https://www.a.com/4".to_string(),
            ),
        ];
        let ranks = domain_pagerank(&edges, 0.85, 30);
        assert_eq!(ranks.len(), 2);
        assert!((ranks["a.com"] - 0.35087719298351594).abs() < 1e-12);
        assert!((ranks["b.com"] - 0.6491228070164841).abs() < 1e-12);
    }
}
