//! High-concurrency async polite HTTP crawler with SSRF protection and `robots.txt` enforcement.

pub mod crawler;
pub mod robots;
pub mod ssrf;

pub use crawler::{fetch_batch, CrawlConfig, CrawlRecord, PoliteCrawler};
pub use robots::RobotsRules;
pub use ssrf::{assert_safe_url, assert_safe_url_with_options, is_public_ip, SsrfError};
