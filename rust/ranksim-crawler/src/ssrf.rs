//! URL validation and SSRF protection matching `src/aeo/crawl/urls.py`.

use std::fmt;
use std::net::{IpAddr, Ipv4Addr, Ipv6Addr};

use url::{Host, Url};

/// Errors produced when validating or resolving a crawl target URL.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SsrfError {
    InvalidUrl(String),
    UnsupportedScheme(String),
    CredentialsNotAllowed,
    NonPublicHost(String),
    NonPublicAddress(String),
    ResolutionFailed { host: String, reason: String },
}

impl SsrfError {
    /// Returns `true` when the error represents an explicit security/policy block
    /// (as opposed to malformed syntax or transient DNS failure).
    pub fn is_policy_block(&self) -> bool {
        matches!(
            self,
            Self::UnsupportedScheme(_)
                | Self::CredentialsNotAllowed
                | Self::NonPublicHost(_)
                | Self::NonPublicAddress(_)
        )
    }
}

impl fmt::Display for SsrfError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidUrl(msg) => write!(f, "Invalid URL: {msg}"),
            Self::UnsupportedScheme(scheme) => {
                write!(f, "Only http and https URLs are supported (got {scheme})")
            }
            Self::CredentialsNotAllowed => {
                write!(f, "URLs with credentials are not allowed")
            }
            Self::NonPublicHost(host) => write!(f, "Refusing non-public host {host}"),
            Self::NonPublicAddress(addr) => write!(f, "Refusing non-public address {addr}"),
            Self::ResolutionFailed { host, reason } => {
                write!(f, "Could not resolve host {host}: {reason}")
            }
        }
    }
}

impl std::error::Error for SsrfError {}

/// Returns `true` iff `ip` is a globally routable public IP address.
///
/// Blocks all private, loopback, link-local, CGNAT, unspecified, multicast,
/// reserved, broadcast, documentation, and benchmarking IPv4/IPv6 ranges,
/// including IPv4-mapped IPv6 addresses (`::ffff:0:0/96`).
pub fn is_public_ip(ip: IpAddr) -> bool {
    match ip {
        IpAddr::V4(v4) => is_public_ipv4(v4),
        IpAddr::V6(v6) => is_public_ipv6(v6),
    }
}

fn is_public_ipv4(ip: Ipv4Addr) -> bool {
    let [a, b, c, _d] = ip.octets();

    // 0.0.0.0/8 ("this network" / unspecified)
    if a == 0 {
        return false;
    }
    // 10.0.0.0/8 (RFC 1918 private)
    if a == 10 {
        return false;
    }
    // 100.64.0.0/10 (RFC 6598 CGNAT / shared address space)
    if a == 100 && (64..=127).contains(&b) {
        return false;
    }
    // 127.0.0.0/8 (loopback)
    if a == 127 {
        return false;
    }
    // 169.254.0.0/16 (link-local + cloud instance metadata)
    if a == 169 && b == 254 {
        return false;
    }
    // 172.16.0.0/12 (RFC 1918 private)
    if a == 172 && (16..=31).contains(&b) {
        return false;
    }
    // 192.0.0.0/24 (RFC 6890 IETF protocol assignments)
    if a == 192 && b == 0 && c == 0 {
        return false;
    }
    // 192.0.2.0/24 (RFC 5737 TEST-NET-1 documentation)
    if a == 192 && b == 0 && c == 2 {
        return false;
    }
    // 192.88.99.0/24 (RFC 7526 deprecated 6to4 relay anycast)
    if a == 192 && b == 88 && c == 99 {
        return false;
    }
    // 192.168.0.0/16 (RFC 1918 private)
    if a == 192 && b == 168 {
        return false;
    }
    // 198.18.0.0/15 (RFC 2544 benchmarking)
    if a == 198 && (b == 18 || b == 19) {
        return false;
    }
    // 198.51.100.0/24 (RFC 5737 TEST-NET-2 documentation)
    if a == 198 && b == 51 && c == 100 {
        return false;
    }
    // 203.0.113.0/24 (RFC 5737 TEST-NET-3 documentation)
    if a == 203 && b == 0 && c == 113 {
        return false;
    }
    // 224.0.0.0/4 (multicast) and 240.0.0.0/4 (reserved + 255.255.255.255 broadcast)
    if a >= 224 {
        return false;
    }

    true
}

fn is_public_ipv6(ip: Ipv6Addr) -> bool {
    // Check IPv4-mapped IPv6 addresses (::ffff:0:0/96) against IPv4 rules.
    if let Some(v4) = ip.to_ipv4_mapped() {
        return is_public_ipv4(v4);
    }

    if ip.is_unspecified() || ip.is_loopback() || ip.is_multicast() {
        return false;
    }

    let seg = ip.segments();

    // Deprecated IPv4-compatible IPv6 addresses (::/96)
    if seg[0] == 0 && seg[1] == 0 && seg[2] == 0 && seg[3] == 0 && seg[4] == 0 && seg[5] == 0 {
        return false;
    }
    // Unique local addresses (fc00::/7)
    if (seg[0] & 0xfe00) == 0xfc00 {
        return false;
    }
    // Link-local unicast (fe80::/10)
    if (seg[0] & 0xffc0) == 0xfe80 {
        return false;
    }
    // Deprecated site-local (fec0::/10)
    if (seg[0] & 0xffc0) == 0xfec0 {
        return false;
    }
    // Discard-only prefix (100::/64)
    if seg[0] == 0x0100 && seg[1] == 0 && seg[2] == 0 && seg[3] == 0 {
        return false;
    }
    // NAT64 local-use prefix (64:ff9b:1::/48)
    if seg[0] == 0x0064 && seg[1] == 0xff9b && seg[2] == 0x0001 {
        return false;
    }
    // Benchmarking prefix (2001:2::/48)
    if seg[0] == 0x2001 && seg[1] == 0x0002 && seg[2] == 0 {
        return false;
    }
    // Documentation prefix (2001:db8::/32)
    if seg[0] == 0x2001 && seg[1] == 0x0db8 {
        return false;
    }

    true
}

fn classify_normalize_error(raw: &str, msg: &str) -> SsrfError {
    if let Ok(parsed) = Url::parse(raw) {
        let scheme = parsed.scheme();
        if scheme != "http" && scheme != "https" {
            return SsrfError::UnsupportedScheme(scheme.to_string());
        }
        if !parsed.username().is_empty() || parsed.password().is_some() {
            return SsrfError::CredentialsNotAllowed;
        }
    }
    let lowered = msg.to_ascii_lowercase();
    if lowered.contains("credential") {
        SsrfError::CredentialsNotAllowed
    } else if lowered.contains("scheme") || lowered.contains("http and https") {
        SsrfError::UnsupportedScheme(msg.to_string())
    } else {
        SsrfError::InvalidUrl(msg.to_string())
    }
}

fn is_blocked_hostname(host_lower: &str) -> bool {
    host_lower == "localhost"
        || host_lower == "localhost.localdomain"
        || host_lower.ends_with(".localhost")
        || host_lower.ends_with(".local")
        || host_lower.ends_with(".internal")
}

/// Normalizes `raw` and verifies it is safe to fetch according to SSRF policy.
///
/// When `allow_private` is `false`:
/// - Rejects non-HTTP(S) schemes and URLs containing credentials.
/// - Rejects `localhost`, `localhost.localdomain`, `*.localhost`, `*.local`, `*.internal`.
/// - Rejects literal non-public IPv4 and IPv6 addresses.
/// - When `resolve` is `true`, resolves the hostname via DNS and verifies every
///   returned IP satisfies [`is_public_ip`].
pub async fn assert_safe_url(
    raw: &str,
    allow_private: bool,
    resolve: bool,
) -> Result<String, SsrfError> {
    assert_safe_url_with_options(raw, allow_private, resolve, false).await
}

/// Variant of [`assert_safe_url`] that lets callers preserve a trailing slash
/// (used when following HTTP redirects).
pub async fn assert_safe_url_with_options(
    raw: &str,
    allow_private: bool,
    resolve: bool,
    keep_trailing_slash: bool,
) -> Result<String, SsrfError> {
    let trimmed = raw.trim();
    let normalized = ranksim_core::html::normalize_url(trimmed, keep_trailing_slash)
        .map_err(|msg| classify_normalize_error(trimmed, &msg))?;

    let parsed = Url::parse(&normalized).map_err(|err| SsrfError::InvalidUrl(err.to_string()))?;

    let scheme = parsed.scheme();
    if scheme != "http" && scheme != "https" {
        return Err(SsrfError::UnsupportedScheme(scheme.to_string()));
    }
    if !parsed.username().is_empty() || parsed.password().is_some() {
        return Err(SsrfError::CredentialsNotAllowed);
    }

    if allow_private {
        return Ok(normalized);
    }

    let Some(host) = parsed.host() else {
        return Err(SsrfError::InvalidUrl("URL is missing a host".to_string()));
    };

    match host {
        Host::Ipv4(v4) => {
            let ip = IpAddr::V4(v4);
            if !is_public_ip(ip) {
                return Err(SsrfError::NonPublicAddress(ip.to_string()));
            }
            Ok(normalized)
        }
        Host::Ipv6(v6) => {
            let ip = IpAddr::V6(v6);
            if !is_public_ip(ip) {
                return Err(SsrfError::NonPublicAddress(ip.to_string()));
            }
            Ok(normalized)
        }
        Host::Domain(domain) => {
            let host_lower = domain.trim_end_matches('.').to_ascii_lowercase();
            if host_lower.is_empty() {
                return Err(SsrfError::InvalidUrl("URL is missing a host".to_string()));
            }
            if is_blocked_hostname(&host_lower) {
                return Err(SsrfError::NonPublicHost(host_lower));
            }
            let unbracketed = host_lower.trim_start_matches('[').trim_end_matches(']');
            if let Ok(ip) = unbracketed.parse::<IpAddr>() {
                if !is_public_ip(ip) {
                    return Err(SsrfError::NonPublicAddress(ip.to_string()));
                }
                return Ok(normalized);
            }
            if !resolve {
                return Ok(normalized);
            }
            let port = parsed.port_or_known_default().unwrap_or(80);
            let addrs = tokio::net::lookup_host((domain, port))
                .await
                .map_err(|err| SsrfError::ResolutionFailed {
                    host: host_lower.clone(),
                    reason: err.to_string(),
                })?;

            let mut saw_any = false;
            for addr in addrs {
                saw_any = true;
                if !is_public_ip(addr.ip()) {
                    return Err(SsrfError::NonPublicAddress(format!(
                        "{host_lower} resolved to {}",
                        addr.ip()
                    )));
                }
            }
            if !saw_any {
                return Err(SsrfError::ResolutionFailed {
                    host: host_lower,
                    reason: "DNS returned no addresses".to_string(),
                });
            }
            Ok(normalized)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn public_and_private_ips() {
        assert!(!is_public_ip("127.0.0.1".parse().unwrap()));
        assert!(!is_public_ip("169.254.169.254".parse().unwrap()));
        assert!(!is_public_ip("10.0.0.1".parse().unwrap()));
        assert!(!is_public_ip("172.16.0.1".parse().unwrap()));
        assert!(!is_public_ip("172.31.255.254".parse().unwrap()));
        assert!(!is_public_ip("192.168.1.1".parse().unwrap()));
        assert!(!is_public_ip("100.64.0.1".parse().unwrap()));
        assert!(!is_public_ip("100.127.255.254".parse().unwrap()));
        assert!(!is_public_ip("0.0.0.0".parse().unwrap()));
        assert!(!is_public_ip("224.0.0.1".parse().unwrap()));
        assert!(!is_public_ip("240.0.0.1".parse().unwrap()));
        assert!(!is_public_ip("255.255.255.255".parse().unwrap()));
        assert!(!is_public_ip("192.0.2.1".parse().unwrap()));
        assert!(!is_public_ip("198.18.0.1".parse().unwrap()));
        assert!(!is_public_ip("198.51.100.1".parse().unwrap()));
        assert!(!is_public_ip("203.0.113.1".parse().unwrap()));

        assert!(!is_public_ip("::1".parse().unwrap()));
        assert!(!is_public_ip("::".parse().unwrap()));
        assert!(!is_public_ip("fc00::1".parse().unwrap()));
        assert!(!is_public_ip("fd12:3456:789a::1".parse().unwrap()));
        assert!(!is_public_ip("fe80::1".parse().unwrap()));
        assert!(!is_public_ip("ff02::1".parse().unwrap()));
        assert!(!is_public_ip("::ffff:127.0.0.1".parse().unwrap()));
        assert!(!is_public_ip("::ffff:10.0.0.1".parse().unwrap()));
        assert!(!is_public_ip("::ffff:169.254.169.254".parse().unwrap()));
        assert!(!is_public_ip("2001:db8::1".parse().unwrap()));

        assert!(is_public_ip("93.184.216.34".parse().unwrap()));
        assert!(is_public_ip("::ffff:93.184.216.34".parse().unwrap()));
        assert!(is_public_ip("172.32.0.1".parse().unwrap()));
        assert!(is_public_ip("100.63.255.255".parse().unwrap()));
        assert!(is_public_ip("2606:2800:220:1:248:1893:25c8:1946".parse().unwrap()));
    }

    #[tokio::test]
    async fn blocks_ssrf_targets_and_allows_public_ip() {
        let blocked = [
            "http://127.0.0.1/latest",
            "http://169.254.169.254/latest/meta-data",
            "http://10.0.0.1/internal",
            "http://[::1]/admin",
            "http://[::ffff:127.0.0.1]/admin",
            "http://localhost/admin",
            "http://localhost.localdomain/admin",
            "http://printer.local/status",
            "http://metadata.google.internal/computeMetadata/v1/",
            "file:///etc/passwd",
            "http://user:pass@93.184.216.34/secret",
        ];

        for target in blocked {
            let res = assert_safe_url(target, false, false).await;
            assert!(res.is_err(), "expected {target} to be rejected, got {res:?}");
        }

        assert!(matches!(
            assert_safe_url("file:///etc/passwd", false, false).await,
            Err(SsrfError::UnsupportedScheme(_))
        ));
        assert!(matches!(
            assert_safe_url("http://user:pass@93.184.216.34/", false, false).await,
            Err(SsrfError::CredentialsNotAllowed)
        ));
        assert!(matches!(
            assert_safe_url("http://[::ffff:127.0.0.1]/", false, false).await,
            Err(SsrfError::NonPublicAddress(_))
        ));

        let ok = assert_safe_url("http://93.184.216.34/trail-mix/", false, true)
            .await
            .expect("public IP literal should pass even with resolve=true");
        assert_eq!(ok, "http://93.184.216.34/trail-mix");

        let allowed_private = assert_safe_url("http://127.0.0.1/health", true, false)
            .await
            .expect("allow_private=true should permit loopback");
        assert_eq!(allowed_private, "http://127.0.0.1/health");
    }
}
