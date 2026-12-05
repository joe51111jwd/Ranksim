//! Lightweight RFC 9309-style `robots.txt` parser and matcher.

#[derive(Debug, Clone, PartialEq, Eq)]
struct Rule {
    pattern: String,
    allow: bool,
}

#[derive(Debug, Default)]
struct Group {
    agents: Vec<String>,
    rules: Vec<Rule>,
    crawl_delay: Option<f64>,
}

/// Parsed `robots.txt` rules evaluated for a specific crawler user-agent.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct RobotsRules {
    rules: Vec<Rule>,
    crawl_delay: Option<f64>,
}

impl RobotsRules {
    /// Returns permissive rules that allow every path with no crawl delay.
    pub fn allow_all() -> Self {
        Self::default()
    }

    /// Parses `body` and selects the most specific matching rule group for `user_agent`,
    /// falling back to `User-agent: *` when no specific token matches.
    pub fn parse(body: &str, user_agent: &str) -> Self {
        let content = body.strip_prefix('\u{feff}').unwrap_or(body);
        let mut groups: Vec<Group> = Vec::new();
        let mut current: Option<Group> = None;
        let mut saw_rule = false;

        for raw_line in content.lines() {
            let line = raw_line.split('#').next().unwrap_or("").trim();
            if line.is_empty() {
                continue;
            }
            let Some((raw_field, raw_value)) = line.split_once(':') else {
                continue;
            };
            let field = raw_field.trim().to_ascii_lowercase();
            let value = raw_value.trim();

            match field.as_str() {
                "user-agent" => {
                    if saw_rule {
                        if let Some(group) = current.take() {
                            groups.push(group);
                        }
                        saw_rule = false;
                    }
                    let group = current.get_or_insert_with(Group::default);
                    if !value.is_empty() {
                        group.agents.push(value.to_ascii_lowercase());
                    }
                }
                "allow" => {
                    if let Some(group) = current.as_mut() {
                        saw_rule = true;
                        if !value.is_empty() {
                            group.rules.push(Rule {
                                pattern: value.to_string(),
                                allow: true,
                            });
                        }
                    }
                }
                "disallow" => {
                    if let Some(group) = current.as_mut() {
                        saw_rule = true;
                        if !value.is_empty() {
                            group.rules.push(Rule {
                                pattern: value.to_string(),
                                allow: false,
                            });
                        }
                    }
                }
                "crawl-delay" => {
                    if let Some(group) = current.as_mut() {
                        saw_rule = true;
                        if let Ok(delay) = value.parse::<f64>() {
                            if delay.is_finite() && delay >= 0.0 {
                                group.crawl_delay = Some(delay);
                            }
                        }
                    }
                }
                _ => {}
            }
        }

        if let Some(group) = current {
            groups.push(group);
        }

        let ua_tokens = extract_ua_tokens(user_agent);

        let mut max_specific = 0usize;
        let mut group_scores: Vec<(usize, bool)> = Vec::with_capacity(groups.len());
        for group in &groups {
            let mut best_spec = 0usize;
            let mut has_wildcard = false;
            for agent in &group.agents {
                if agent == "*" {
                    has_wildcard = true;
                } else if agent_matches(&ua_tokens, agent) {
                    best_spec = best_spec.max(agent.len());
                }
            }
            if best_spec > max_specific {
                max_specific = best_spec;
            }
            group_scores.push((best_spec, has_wildcard));
        }

        let mut selected_rules = Vec::new();
        let mut selected_delay: Option<f64> = None;
        let mut wildcard_delay: Option<f64> = None;

        for (group, (spec, has_wildcard)) in groups.into_iter().zip(group_scores) {
            if has_wildcard && wildcard_delay.is_none() {
                wildcard_delay = group.crawl_delay;
            }
            let selected = if max_specific > 0 {
                spec == max_specific
            } else {
                has_wildcard
            };
            if selected {
                selected_rules.extend(group.rules);
                if group.crawl_delay.is_some() {
                    selected_delay = group.crawl_delay;
                }
            }
        }

        Self {
            rules: selected_rules,
            crawl_delay: selected_delay.or(wildcard_delay),
        }
    }

    /// Returns `true` if the path (and optional query string) is allowed by these rules.
    ///
    /// Uses longest-match precedence, with `Allow` winning ties of equal pattern length.
    pub fn is_allowed(&self, path_and_query: &str) -> bool {
        let normalized = normalize_path_and_query(path_and_query);
        let mut best: Option<(usize, bool)> = None;

        for rule in &self.rules {
            if pattern_matches(&rule.pattern, &normalized) {
                let candidate = (rule.pattern.len(), rule.allow);
                match best {
                    None => best = Some(candidate),
                    Some(prev) if candidate > prev => best = Some(candidate),
                    _ => {}
                }
            }
        }

        best.map(|(_, allow)| allow).unwrap_or(true)
    }

    /// Returns the parsed `Crawl-delay` directive in seconds, if specified.
    pub fn crawl_delay_secs(&self) -> Option<f64> {
        self.crawl_delay
    }
}

fn extract_ua_tokens(user_agent: &str) -> Vec<String> {
    let lower = user_agent.trim().to_ascii_lowercase();
    let mut tokens = Vec::new();
    for part in lower.split(|c: char| c.is_whitespace() || matches!(c, '(' | ')' | ';' | ',')) {
        let tok = part.trim();
        if tok.is_empty() {
            continue;
        }
        tokens.push(tok.to_string());
        if let Some((product, _)) = tok.split_once('/') {
            if !product.is_empty() && product != tok {
                tokens.push(product.to_string());
            }
        }
    }
    tokens
}

fn agent_matches(ua_tokens: &[String], agent_token: &str) -> bool {
    if agent_token.is_empty() {
        return false;
    }
    ua_tokens
        .iter()
        .any(|tok| tok == agent_token || tok.starts_with(agent_token))
}

fn normalize_path_and_query(raw: &str) -> String {
    let trimmed = raw.trim();
    let lower = trimmed.to_ascii_lowercase();
    let extracted = if lower.starts_with("http://") || lower.starts_with("https://") {
        if let Ok(parsed) = url::Url::parse(trimmed) {
            match parsed.query() {
                Some(q) => format!("{}?{}", parsed.path(), q),
                None => parsed.path().to_string(),
            }
        } else {
            trimmed.to_string()
        }
    } else {
        trimmed.split('#').next().unwrap_or("").to_string()
    };

    if extracted.is_empty() {
        "/".to_string()
    } else if extracted.starts_with('/') {
        extracted
    } else {
        format!("/{extracted}")
    }
}

fn pattern_matches(pattern: &str, text: &str) -> bool {
    let anchored_end = pattern.ends_with('$');
    let pat = if anchored_end {
        &pattern[..pattern.len() - 1]
    } else {
        pattern
    };
    wildcard_match(pat.as_bytes(), text.as_bytes(), anchored_end)
}

fn wildcard_match(pat: &[u8], text: &[u8], anchored_end: bool) -> bool {
    let mut ti = 0usize;
    let mut pi = 0usize;
    let mut star_pi: Option<usize> = None;
    let mut star_ti = 0usize;

    while ti < text.len() {
        if pi < pat.len() && pat[pi] == b'*' {
            star_pi = Some(pi);
            star_ti = ti;
            pi += 1;
        } else if pi < pat.len() && pat[pi] == text[ti] {
            pi += 1;
            ti += 1;
        } else if pi == pat.len() && !anchored_end {
            return true;
        } else if let Some(sp) = star_pi {
            pi = sp + 1;
            star_ti += 1;
            ti = star_ti;
        } else {
            return false;
        }
    }

    while pi < pat.len() && pat[pi] == b'*' {
        pi += 1;
    }
    pi == pat.len()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn longest_match_and_allow_beats_disallow_on_tie() {
        let body = "\
User-agent: *
Disallow: /
Allow: /public
Disallow: /public/secret
Allow: /public/secret/open.html
Allow: /tie
Disallow: /tie
";
        let rules = RobotsRules::parse(body, "RanksimCrawler/0.1");
        assert!(!rules.is_allowed("/"));
        assert!(!rules.is_allowed("/private"));
        assert!(rules.is_allowed("/public"));
        assert!(rules.is_allowed("/public/index.html"));
        assert!(!rules.is_allowed("/public/secret"));
        assert!(!rules.is_allowed("/public/secret/file"));
        assert!(rules.is_allowed("/public/secret/open.html"));
        assert!(rules.is_allowed("/tie"));
    }

    #[test]
    fn wildcards_and_end_anchors() {
        let body = "\
User-agent: *
Disallow: /*.php$
Disallow: /search?*sort=
Allow: /$
Disallow: /
";
        let rules = RobotsRules::parse(body, "RanksimCrawler/0.1");
        assert!(rules.is_allowed("/"));
        assert!(!rules.is_allowed("/other"));
        assert!(!rules.is_allowed("/index.php"));
        assert!(!rules.is_allowed("/dir/admin.php"));
        assert!(!rules.is_allowed("/search?q=rust&sort=asc"));

        let php_query_body = "\
User-agent: *
Disallow: /*.php$
";
        let php_rules = RobotsRules::parse(php_query_body, "RanksimCrawler/0.1");
        assert!(!php_rules.is_allowed("/test.php"));
        assert!(php_rules.is_allowed("/test.php?foo=1"));
        assert!(php_rules.is_allowed("/test.php/extra"));
    }

    #[test]
    fn user_agent_matching_specificity_and_fallback() {
        let body = "\
# Global defaults
User-agent: *
Disallow: /
Crawl-delay: 5

User-agent: Ranksim
Disallow: /tmp
Crawl-delay: 1.5

User-agent: RanksimCrawler
Allow: /
Disallow: /admin
Crawl-delay: 0.5
";
        let specific = RobotsRules::parse(body, "RanksimCrawler/0.1");
        assert!(specific.is_allowed("/"));
        assert!(specific.is_allowed("/tmp"));
        assert!(!specific.is_allowed("/admin"));
        assert_eq!(specific.crawl_delay_secs(), Some(0.5));

        let other = RobotsRules::parse(body, "OtherBot/1.0");
        assert!(!other.is_allowed("/"));
        assert_eq!(other.crawl_delay_secs(), Some(5.0));
    }

    #[test]
    fn handles_empty_comments_and_empty_disallow() {
        let body = "\
\u{feff}# Leading comment
# Another comment

User-agent: *
# Allow everything via empty Disallow
Disallow:
";
        let rules = RobotsRules::parse(body, "RanksimCrawler/0.1");
        assert!(rules.is_allowed("/"));
        assert!(rules.is_allowed("/anything/at/all"));
        assert_eq!(rules.crawl_delay_secs(), None);

        let empty = RobotsRules::parse("", "RanksimCrawler/0.1");
        assert!(empty.is_allowed("/anything"));
        assert_eq!(empty.crawl_delay_secs(), None);
    }

    #[test]
    fn grouped_user_agents_and_crawl_delay_fallback() {
        let body = "\
User-agent: *
Crawl-delay: 2.5

User-agent: Googlebot
User-agent: RanksimCrawler
Disallow: /private # inline comment
";
        let rules = RobotsRules::parse(body, "Mozilla/5.0 (compatible; RanksimCrawler/0.1)");
        assert!(rules.is_allowed("/public"));
        assert!(!rules.is_allowed("/private"));
        assert_eq!(rules.crawl_delay_secs(), Some(2.5));
    }
}
