//! High-concurrency async polite HTTP crawler with SSRF checks and robots caching.

use std::collections::HashMap;
use std::pin::pin;
use std::sync::{Arc, Mutex as StdMutex};
use std::time::Duration;

use futures_util::StreamExt;
use reqwest::header::{ACCEPT, CONTENT_TYPE, LOCATION};
use reqwest::{Client, Response};
use serde::{Deserialize, Serialize};
use tokio::sync::{Mutex, Semaphore};
use tokio::time::{sleep, Instant};
use url::Url;

use crate::robots::RobotsRules;
use crate::ssrf::assert_safe_url_with_options;

const ACCEPT_HEADER: &str = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8";
const MAX_ROBOTS_DELAY_SECS: f64 = 10.0;

/// Configuration for [`PoliteCrawler`] and [`fetch_batch`].
#[derive(Debug, Clone)]
pub struct CrawlConfig {
    pub user_agent: String,
    pub concurrency: usize,
    pub delay_ms: u64,
    pub timeout_secs: u64,
    pub max_bytes: usize,
    pub max_redirects: usize,
    pub allow_private: bool,
    pub respect_robots: bool,
    pub extract: bool,
}

impl Default for CrawlConfig {
    fn default() -> Self {
        Self {
            user_agent: "RanksimCrawler/0.1".to_string(),
            concurrency: 16,
            delay_ms: 250,
            timeout_secs: 20,
            max_bytes: 2_000_000,
            max_redirects: 5,
            allow_private: false,
            respect_robots: true,
            extract: false,
        }
    }
}

/// Output record for a single crawled URL.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CrawlRecord {
    pub url: String,
    pub final_url: String,
    pub status_code: u16,
    pub html: String,
    pub error: Option<String>,
    pub blocked: bool,
    pub robots_status: String,
    pub content_type: String,
    pub fetch_ms: f64,
    pub extracted: Option<ranksim_core::html::ExtractedPage>,
}

#[derive(Debug, Clone)]
enum RobotsCacheEntry {
    Parsed(RobotsRules),
    Unavailable,
}

enum HopOutcome {
    Redirect {
        next_url: String,
    },
    Response {
        final_url: String,
        status_code: u16,
        content_type: String,
        html: String,
        body_error: Option<String>,
    },
}

enum FetchError {
    PolicyBlocked {
        message: String,
        blocked: bool,
    },
    Http(String),
}

/// Concurrent polite HTTP crawler sharing per-host rate limits and `robots.txt` cache.
pub struct PoliteCrawler {
    config: CrawlConfig,
    client: Result<Client, String>,
    semaphore: Arc<Semaphore>,
    host_gates: Arc<StdMutex<HashMap<String, Arc<Mutex<Option<Instant>>>>>>,
    robots_cache: Arc<StdMutex<HashMap<String, Arc<Mutex<Option<RobotsCacheEntry>>>>>>,
}

impl PoliteCrawler {
    /// Creates a new crawler with `redirect::Policy::none()` so every redirect hop
    /// can be validated for SSRF before connecting.
    pub fn new(config: CrawlConfig) -> Self {
        let timeout = Duration::from_secs(config.timeout_secs.max(1));
        let client = Client::builder()
            .redirect(reqwest::redirect::Policy::none())
            .timeout(timeout)
            .user_agent(&config.user_agent)
            .build()
            .map_err(|err| format!("Failed to initialize HTTP client: {err}"));

        let permits = config.concurrency.max(1);
        Self {
            config,
            client,
            semaphore: Arc::new(Semaphore::new(permits)),
            host_gates: Arc::new(StdMutex::new(HashMap::new())),
            robots_cache: Arc::new(StdMutex::new(HashMap::new())),
        }
    }

    /// Fetches a single URL respecting SSRF guards, `robots.txt`, redirects, and per-host delays.
    pub async fn fetch(&self, raw_url: &str) -> CrawlRecord {
        let started = Instant::now();

        let current = match assert_safe_url_with_options(
            raw_url,
            self.config.allow_private,
            true,
            false,
        )
        .await
        {
            Ok(url) => url,
            Err(err) => {
                return CrawlRecord {
                    url: raw_url.to_string(),
                    final_url: raw_url.to_string(),
                    status_code: 0,
                    html: String::new(),
                    error: Some(err.to_string()),
                    blocked: err.is_policy_block(),
                    robots_status: "skipped".to_string(),
                    content_type: String::new(),
                    fetch_ms: elapsed_ms(started),
                    extracted: None,
                };
            }
        };

        let (robots_status, robots_delay_ms) = if self.config.respect_robots {
            let (origin, path_and_query) = match Url::parse(&current) {
                Ok(parsed) => (origin_of_url(&parsed), path_and_query_of(&parsed)),
                Err(err) => {
                    return CrawlRecord {
                        url: current.clone(),
                        final_url: current,
                        status_code: 0,
                        html: String::new(),
                        error: Some(format!("Invalid URL: {err}")),
                        blocked: false,
                        robots_status: "skipped".to_string(),
                        content_type: String::new(),
                        fetch_ms: elapsed_ms(started),
                        extracted: None,
                    };
                }
            };

            match self.robots_for(&origin).await {
                RobotsCacheEntry::Parsed(rules) => {
                    if !rules.is_allowed(&path_and_query) {
                        return CrawlRecord {
                            url: current.clone(),
                            final_url: current,
                            status_code: 0,
                            html: String::new(),
                            error: Some("Blocked by robots.txt".to_string()),
                            blocked: true,
                            robots_status: "disallowed".to_string(),
                            content_type: String::new(),
                            fetch_ms: elapsed_ms(started),
                            extracted: None,
                        };
                    }
                    let delay = rules
                        .crawl_delay_secs()
                        .map(|secs| (secs.clamp(0.0, MAX_ROBOTS_DELAY_SECS) * 1000.0).round() as u64);
                    ("allowed".to_string(), delay)
                }
                RobotsCacheEntry::Unavailable => ("unavailable".to_string(), None),
            }
        } else {
            ("skipped".to_string(), None)
        };

        let effective_delay =
            Duration::from_millis(self.config.delay_ms.max(robots_delay_ms.unwrap_or(0)));

        match self
            .get_following_redirects(&current, effective_delay, true, true)
            .await
        {
            Ok(resp) => {
                if let Some(body_err) = resp.body_error {
                    return CrawlRecord {
                        url: current,
                        final_url: resp.final_url,
                        status_code: resp.status_code,
                        html: String::new(),
                        error: Some(body_err),
                        blocked: false,
                        robots_status,
                        content_type: resp.content_type,
                        fetch_ms: elapsed_ms(started),
                        extracted: None,
                    };
                }

                if resp.status_code >= 400 {
                    return CrawlRecord {
                        url: current,
                        final_url: resp.final_url,
                        status_code: resp.status_code,
                        html: String::new(),
                        error: Some(format!("HTTP {}", resp.status_code)),
                        blocked: false,
                        robots_status,
                        content_type: resp.content_type,
                        fetch_ms: elapsed_ms(started),
                        extracted: None,
                    };
                }

                if !is_supported_content_type(&resp.content_type) {
                    let short_ct = resp
                        .content_type
                        .split(';')
                        .next()
                        .unwrap_or(&resp.content_type)
                        .trim();
                    return CrawlRecord {
                        url: current,
                        final_url: resp.final_url,
                        status_code: resp.status_code,
                        html: String::new(),
                        error: Some(format!("Unsupported content type {short_ct}")),
                        blocked: false,
                        robots_status,
                        content_type: resp.content_type,
                        fetch_ms: elapsed_ms(started),
                        extracted: None,
                    };
                }

                let extracted = if self.config.extract && resp.status_code < 400 && !resp.html.is_empty() {
                    Some(ranksim_core::html::extract_html(&resp.html, &resp.final_url))
                } else {
                    None
                };

                CrawlRecord {
                    url: current,
                    final_url: resp.final_url,
                    status_code: resp.status_code,
                    html: resp.html,
                    error: None,
                    blocked: false,
                    robots_status,
                    content_type: resp.content_type,
                    fetch_ms: elapsed_ms(started),
                    extracted,
                }
            }
            Err(FetchError::PolicyBlocked { message, blocked }) => CrawlRecord {
                url: current.clone(),
                final_url: current,
                status_code: 0,
                html: String::new(),
                error: Some(message),
                blocked,
                robots_status,
                content_type: String::new(),
                fetch_ms: elapsed_ms(started),
                extracted: None,
            },
            Err(FetchError::Http(message)) => CrawlRecord {
                url: current.clone(),
                final_url: current,
                status_code: 0,
                html: String::new(),
                error: Some(message),
                blocked: false,
                robots_status,
                content_type: String::new(),
                fetch_ms: elapsed_ms(started),
                extracted: None,
            },
        }
    }

    fn host_gate(&self, origin: &str) -> Arc<Mutex<Option<Instant>>> {
        let mut map = self.host_gates.lock().unwrap_or_else(|e| e.into_inner());
        Arc::clone(
            map.entry(origin.to_string())
                .or_insert_with(|| Arc::new(Mutex::new(None))),
        )
    }

    async fn robots_for(&self, origin: &str) -> RobotsCacheEntry {
        let entry_lock = {
            let mut map = self.robots_cache.lock().unwrap_or_else(|e| e.into_inner());
            Arc::clone(
                map.entry(origin.to_string())
                    .or_insert_with(|| Arc::new(Mutex::new(None))),
            )
        };

        let mut guard = entry_lock.lock().await;
        if let Some(cached) = guard.as_ref() {
            return cached.clone();
        }

        let robots_url = format!("{origin}/robots.txt");
        let delay = Duration::from_millis(self.config.delay_ms);
        let fetched = match self
            .get_following_redirects(&robots_url, delay, false, false)
            .await
        {
            Ok(resp) if resp.body_error.is_none() => {
                if resp.status_code == 404 {
                    RobotsCacheEntry::Parsed(RobotsRules::allow_all())
                } else if resp.status_code >= 400 {
                    RobotsCacheEntry::Unavailable
                } else {
                    RobotsCacheEntry::Parsed(RobotsRules::parse(&resp.html, &self.config.user_agent))
                }
            }
            _ => RobotsCacheEntry::Unavailable,
        };

        *guard = Some(fetched.clone());
        fetched
    }

    async fn get_following_redirects(
        &self,
        initial_url: &str,
        initial_delay: Duration,
        initial_already_validated: bool,
        check_content_type: bool,
    ) -> Result<FinalResponse, FetchError> {
        let client = self
            .client
            .as_ref()
            .map_err(|err| FetchError::Http(err.clone()))?;

        let mut current = initial_url.to_string();

        for hop in 0..=self.config.max_redirects {
            if hop > 0 || !initial_already_validated {
                current = assert_safe_url_with_options(
                    &current,
                    self.config.allow_private,
                    true,
                    true,
                )
                .await
                .map_err(|err| FetchError::PolicyBlocked {
                    message: err.to_string(),
                    blocked: err.is_policy_block(),
                })?;
            }

            let delay = if hop == 0 {
                initial_delay
            } else {
                Duration::from_millis(self.config.delay_ms)
            };

            let outcome = self
                .fetch_single_hop(client, &current, delay, check_content_type)
                .await?;

            match outcome {
                HopOutcome::Redirect { next_url } => {
                    if hop == self.config.max_redirects {
                        return Err(FetchError::Http(format!(
                            "Too many redirects (exceeded {})",
                            self.config.max_redirects
                        )));
                    }
                    let base = Url::parse(&current)
                        .map_err(|err| FetchError::Http(format!("Invalid redirect base URL: {err}")))?;
                    let joined = base.join(&next_url).map_err(|err| {
                        FetchError::Http(format!("Invalid redirect location {next_url}: {err}"))
                    })?;
                    current = joined.to_string();
                }
                HopOutcome::Response {
                    final_url,
                    status_code,
                    content_type,
                    html,
                    body_error,
                } => {
                    return Ok(FinalResponse {
                        final_url,
                        status_code,
                        content_type,
                        html,
                        body_error,
                    });
                }
            }
        }

        Err(FetchError::Http(format!(
            "Too many redirects (exceeded {})",
            self.config.max_redirects
        )))
    }

    async fn fetch_single_hop(
        &self,
        client: &Client,
        url: &str,
        delay: Duration,
        check_content_type: bool,
    ) -> Result<HopOutcome, FetchError> {
        let origin = origin_for_str(url);
        let gate = self.host_gate(&origin);
        let mut last_fetch = gate.lock().await;

        if !delay.is_zero() {
            if let Some(prev) = *last_fetch {
                let elapsed = prev.elapsed();
                if elapsed < delay {
                    sleep(delay - elapsed).await;
                }
            }
        }

        let permit = self
            .semaphore
            .acquire()
            .await
            .map_err(|err| FetchError::Http(format!("Crawler semaphore error: {err}")))?;

        let response_result = client.get(url).header(ACCEPT, ACCEPT_HEADER).send().await;

        let response = match response_result {
            Ok(resp) => resp,
            Err(err) => {
                *last_fetch = Some(Instant::now());
                drop(permit);
                return Err(FetchError::Http(format!("Fetch failed: {err}")));
            }
        };

        let status_code = response.status().as_u16();
        if is_redirect_status(status_code) {
            if let Some(loc) = response
                .headers()
                .get(LOCATION)
                .and_then(|v| v.to_str().ok())
                .map(|s| s.trim().to_string())
                .filter(|s| !s.is_empty())
            {
                *last_fetch = Some(Instant::now());
                drop(permit);
                return Ok(HopOutcome::Redirect { next_url: loc });
            }
        }

        let content_type = response
            .headers()
            .get(CONTENT_TYPE)
            .and_then(|v| v.to_str().ok())
            .unwrap_or("")
            .to_string();

        if status_code >= 400 || (check_content_type && !is_supported_content_type(&content_type)) {
            *last_fetch = Some(Instant::now());
            drop(permit);
            return Ok(HopOutcome::Response {
                final_url: url.to_string(),
                status_code,
                content_type,
                html: String::new(),
                body_error: None,
            });
        }

        let body_res = read_capped_body(response, self.config.max_bytes).await;
        *last_fetch = Some(Instant::now());
        drop(permit);

        match body_res {
            Ok(html) => Ok(HopOutcome::Response {
                final_url: url.to_string(),
                status_code,
                content_type,
                html,
                body_error: None,
            }),
            Err(err) => Ok(HopOutcome::Response {
                final_url: url.to_string(),
                status_code,
                content_type,
                html: String::new(),
                body_error: Some(format!("Fetch failed reading body: {err}")),
            }),
        }
    }
}

struct FinalResponse {
    final_url: String,
    status_code: u16,
    content_type: String,
    html: String,
    body_error: Option<String>,
}

/// Fetches a batch of URLs concurrently while enforcing politeness and preserving input order.
pub async fn fetch_batch(urls: Vec<String>, config: CrawlConfig) -> Vec<CrawlRecord> {
    if urls.is_empty() {
        return Vec::new();
    }

    let crawler = Arc::new(PoliteCrawler::new(config));
    let total = urls.len();
    let mut handles = Vec::with_capacity(total);

    for (idx, url) in urls.into_iter().enumerate() {
        let crawler = Arc::clone(&crawler);
        handles.push((
            idx,
            url.clone(),
            tokio::spawn(async move { crawler.fetch(&url).await }),
        ));
    }

    let mut ordered: Vec<Option<CrawlRecord>> = vec![None; total];
    for (idx, fallback_url, handle) in handles {
        let record = match handle.await {
            Ok(rec) => rec,
            Err(err) => CrawlRecord {
                url: fallback_url.clone(),
                final_url: fallback_url,
                status_code: 0,
                html: String::new(),
                error: Some(format!("Crawler task failed: {err}")),
                blocked: false,
                robots_status: "skipped".to_string(),
                content_type: String::new(),
                fetch_ms: 0.0,
                extracted: None,
            },
        };
        ordered[idx] = Some(record);
    }

    ordered.into_iter().flatten().collect()
}

async fn read_capped_body(response: Response, max_bytes: usize) -> Result<String, reqwest::Error> {
    let mut buf = Vec::with_capacity(max_bytes.min(64 * 1024));
    let mut stream = pin!(response.bytes_stream());
    while let Some(chunk) = stream.next().await {
        let chunk = chunk?;
        let remaining = max_bytes.saturating_sub(buf.len());
        if remaining == 0 {
            break;
        }
        if chunk.len() >= remaining {
            buf.extend_from_slice(&chunk[..remaining]);
            break;
        }
        buf.extend_from_slice(&chunk);
    }
    Ok(String::from_utf8_lossy(&buf).into_owned())
}

fn is_redirect_status(status: u16) -> bool {
    matches!(status, 301 | 302 | 303 | 307 | 308)
}

fn is_supported_content_type(content_type: &str) -> bool {
    let lower = content_type.trim().to_ascii_lowercase();
    if lower.is_empty() {
        return true;
    }
    lower.contains("html") || lower.contains("xml") || lower.contains("text/plain")
}

fn origin_of_url(parsed: &Url) -> String {
    match parsed.port() {
        Some(port) => format!(
            "{}://{}:{}",
            parsed.scheme(),
            parsed.host_str().unwrap_or(""),
            port
        ),
        None => format!("{}://{}", parsed.scheme(), parsed.host_str().unwrap_or("")),
    }
}

fn origin_for_str(raw: &str) -> String {
    Url::parse(raw)
        .map(|u| origin_of_url(&u))
        .unwrap_or_else(|_| raw.to_string())
}

fn path_and_query_of(parsed: &Url) -> String {
    match parsed.query() {
        Some(q) => format!("{}?{}", parsed.path(), q),
        None => parsed.path().to_string(),
    }
}

fn elapsed_ms(started: Instant) -> f64 {
    started.elapsed().as_secs_f64() * 1000.0
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    use tokio::net::TcpListener;

    async fn spawn_test_server<F>(handler: F) -> String
    where
        F: Fn(&str) -> (u16, &'static str, Vec<(&'static str, String)>, String)
            + Send
            + Sync
            + 'static,
    {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let addr = listener.local_addr().unwrap();
        let handler = Arc::new(handler);
        tokio::spawn(async move {
            loop {
                let Ok((mut socket, _)) = listener.accept().await else {
                    break;
                };
                let handler = Arc::clone(&handler);
                tokio::spawn(async move {
                    let mut buf = vec![0u8; 4096];
                    let mut read = 0usize;
                    loop {
                        match socket.read(&mut buf[read..]).await {
                            Ok(0) | Err(_) => return,
                            Ok(n) => {
                                read += n;
                                if buf[..read].windows(4).any(|w| w == b"\r\n\r\n")
                                    || read == buf.len()
                                {
                                    break;
                                }
                            }
                        }
                    }
                    let req = String::from_utf8_lossy(&buf[..read]);
                    let path = req
                        .lines()
                        .next()
                        .and_then(|line| line.split_whitespace().nth(1))
                        .unwrap_or("/");
                    let (status, reason, headers, body) = handler(path);
                    let mut resp = format!(
                        "HTTP/1.1 {status} {reason}\r\nContent-Length: {}\r\nConnection: close\r\n",
                        body.len()
                    );
                    for (k, v) in headers {
                        resp.push_str(&format!("{k}: {v}\r\n"));
                    }
                    resp.push_str("\r\n");
                    resp.push_str(&body);
                    let _ = socket.write_all(resp.as_bytes()).await;
                    let _ = socket.shutdown().await;
                });
            }
        });
        format!("http://127.0.0.1:{}", addr.port())
    }

    #[tokio::test]
    async fn blocks_ssrf_targets_before_connecting() {
        let cfg = CrawlConfig {
            allow_private: false,
            ..CrawlConfig::default()
        };
        let records = fetch_batch(
            vec![
                "http://127.0.0.1/admin".to_string(),
                "http://169.254.169.254/latest/meta-data".to_string(),
                "file:///etc/passwd".to_string(),
            ],
            cfg,
        )
        .await;

        assert_eq!(records.len(), 3);
        for rec in records {
            assert!(rec.blocked, "expected blocked=true for {}", rec.url);
            assert_eq!(rec.status_code, 0);
            assert!(rec.error.is_some());
        }
    }

    #[tokio::test]
    async fn obeys_robots_caches_it_and_preserves_order() {
        let robots_hits = Arc::new(AtomicUsize::new(0));
        let secret_hits = Arc::new(AtomicUsize::new(0));
        let robots_hits_srv = Arc::clone(&robots_hits);
        let secret_hits_srv = Arc::clone(&secret_hits);

        let base = spawn_test_server(move |path| match path {
            "/robots.txt" => {
                robots_hits_srv.fetch_add(1, Ordering::SeqCst);
                (
                    200,
                    "OK",
                    vec![("Content-Type", "text/plain".to_string())],
                    "User-agent: *\nDisallow: /secret\n".to_string(),
                )
            }
            "/secret" => {
                secret_hits_srv.fetch_add(1, Ordering::SeqCst);
                (
                    200,
                    "OK",
                    vec![("Content-Type", "text/html".to_string())],
                    "<html><body>secret</body></html>".to_string(),
                )
            }
            "/a" => (
                200,
                "OK",
                vec![("Content-Type", "text/html".to_string())],
                "<html><head><title>Page A</title></head><body><h1>A</h1><p>Body A</p></body></html>"
                    .to_string(),
            ),
            "/b" => (
                200,
                "OK",
                vec![("Content-Type", "text/html".to_string())],
                "<html><head><title>Page B</title></head><body><h1>B</h1><p>Body B</p></body></html>"
                    .to_string(),
            ),
            _ => (404, "Not Found", vec![], "missing".to_string()),
        })
        .await;

        let cfg = CrawlConfig {
            concurrency: 4,
            delay_ms: 0,
            allow_private: true,
            respect_robots: true,
            extract: true,
            ..CrawlConfig::default()
        };

        let urls = vec![
            format!("{base}/a"),
            format!("{base}/secret"),
            format!("{base}/b"),
        ];
        let records = fetch_batch(urls, cfg).await;

        assert_eq!(records.len(), 3);
        assert_eq!(robots_hits.load(Ordering::SeqCst), 1);
        assert_eq!(secret_hits.load(Ordering::SeqCst), 0);

        assert_eq!(records[0].status_code, 200);
        assert!(records[0].url.ends_with("/a"));
        assert!(!records[0].blocked);
        assert_eq!(records[0].robots_status, "allowed");
        assert!(records[0].extracted.is_some());

        assert!(records[1].url.ends_with("/secret"));
        assert!(records[1].blocked);
        assert_eq!(records[1].robots_status, "disallowed");

        assert_eq!(records[2].status_code, 200);
        assert!(records[2].url.ends_with("/b"));
        assert!(records[2].extracted.is_some());
    }

    #[tokio::test]
    async fn follows_redirects_caps_bytes_and_checks_content_type() {
        let base = spawn_test_server(|path| match path {
            "/old" => (
                302,
                "Found",
                vec![("Location", "/new".to_string())],
                String::new(),
            ),
            "/new" => (
                200,
                "OK",
                vec![("Content-Type", "text/html; charset=utf-8".to_string())],
                "<html><body>redirected</body></html>".to_string(),
            ),
            "/doc.pdf" => (
                200,
                "OK",
                vec![("Content-Type", "application/pdf".to_string())],
                "%PDF-1.4".to_string(),
            ),
            "/big" => (
                200,
                "OK",
                vec![("Content-Type", "text/html".to_string())],
                "x".repeat(512),
            ),
            _ => (404, "Not Found", vec![], String::new()),
        })
        .await;

        let cfg = CrawlConfig {
            concurrency: 4,
            delay_ms: 0,
            max_bytes: 64,
            allow_private: true,
            respect_robots: false,
            ..CrawlConfig::default()
        };

        let records = fetch_batch(
            vec![
                format!("{base}/old"),
                format!("{base}/doc.pdf"),
                format!("{base}/big"),
            ],
            cfg,
        )
        .await;

        assert_eq!(records[0].status_code, 200);
        assert!(records[0].final_url.ends_with("/new"));
        assert!(records[0].html.contains("redirected"));

        assert_eq!(records[1].status_code, 200);
        assert!(records[1]
            .error
            .as_deref()
            .unwrap_or("")
            .contains("Unsupported content type"));
        assert!(records[1].html.is_empty());

        assert_eq!(records[2].status_code, 200);
        assert_eq!(records[2].html.len(), 64);
    }

    #[tokio::test]
    async fn enforces_per_host_politeness_delay() {
        let base = spawn_test_server(|_path| {
            (
                200,
                "OK",
                vec![("Content-Type", "text/html".to_string())],
                "<html><body>ok</body></html>".to_string(),
            )
        })
        .await;

        let cfg = CrawlConfig {
            concurrency: 8,
            delay_ms: 80,
            allow_private: true,
            respect_robots: false,
            ..CrawlConfig::default()
        };

        let started = Instant::now();
        let records = fetch_batch(
            vec![
                format!("{base}/1"),
                format!("{base}/2"),
                format!("{base}/3"),
            ],
            cfg,
        )
        .await;
        let elapsed = started.elapsed();

        assert_eq!(records.len(), 3);
        assert!(records.iter().all(|r| r.status_code == 200));
        assert!(
            elapsed >= Duration::from_millis(140),
            "expected at least ~160ms across 3 sequential same-host fetches, got {elapsed:?}"
        );
    }
}
