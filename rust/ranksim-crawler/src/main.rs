//! `ranksim-crawl` CLI entrypoint reading URLs and emitting JSONL crawl records.

use std::fs::File;
use std::io::{self, BufRead, BufReader, BufWriter, Write};
use std::path::{Path, PathBuf};

use clap::Parser;
use ranksim_crawler::{fetch_batch, CrawlConfig};

#[derive(Parser, Debug)]
#[command(
    name = "ranksim-crawl",
    version,
    about = "High-concurrency async polite web crawler with SSRF guards and robots.txt support"
)]
struct Cli {
    /// Input file containing one URL per line (reads from stdin if omitted or '-')
    #[arg(long, value_name = "FILE")]
    urls: Option<PathBuf>,

    /// Output JSONL file path (writes to stdout if omitted or '-')
    #[arg(long, value_name = "FILE")]
    out: Option<PathBuf>,

    /// Maximum concurrent in-flight HTTP requests
    #[arg(long, default_value_t = 16, value_name = "N")]
    concurrency: usize,

    /// Minimum per-host delay between requests in milliseconds
    #[arg(long, default_value_t = 250, value_name = "MS")]
    delay_ms: u64,

    /// Per-request HTTP timeout in seconds
    #[arg(long, default_value_t = 20, value_name = "S")]
    timeout_secs: u64,

    /// Maximum response body size to read per URL in bytes
    #[arg(long, default_value_t = 2_000_000, value_name = "N")]
    max_bytes: usize,

    /// User-Agent header sent with HTTP and robots.txt requests
    #[arg(long, default_value = "RanksimCrawler/0.1", value_name = "UA")]
    user_agent: String,

    /// Allow fetching localhost and private/non-public IP addresses
    #[arg(long)]
    allow_private: bool,

    /// Ignore robots.txt rules and crawl delays
    #[arg(long)]
    no_robots: bool,

    /// Run ranksim-core HTML extraction on fetched 2xx/3xx pages
    #[arg(long)]
    extract: bool,

    /// Omit raw HTML from JSONL output (useful with --extract to keep output compact)
    #[arg(long)]
    omit_html: bool,
}

fn read_urls(path: Option<&Path>) -> io::Result<Vec<String>> {
    let reader: Box<dyn BufRead> = match path {
        Some(p) if p != Path::new("-") => Box::new(BufReader::new(File::open(p)?)),
        _ => Box::new(BufReader::new(io::stdin().lock())),
    };

    let mut urls = Vec::new();
    for line in reader.lines() {
        let line = line?;
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with('#') {
            continue;
        }
        urls.push(trimmed.to_string());
    }
    Ok(urls)
}

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args = Cli::parse();
    let urls = read_urls(args.urls.as_deref())?;

    let config = CrawlConfig {
        user_agent: args.user_agent,
        concurrency: args.concurrency.max(1),
        delay_ms: args.delay_ms,
        timeout_secs: args.timeout_secs.max(1),
        max_bytes: args.max_bytes.max(1),
        max_redirects: 5,
        allow_private: args.allow_private,
        respect_robots: !args.no_robots,
        extract: args.extract,
    };

    let records = fetch_batch(urls, config).await;

    let mut writer: Box<dyn Write> = match &args.out {
        Some(path) if path != Path::new("-") => {
            if let Some(parent) = path.parent() {
                if !parent.as_os_str().is_empty() {
                    std::fs::create_dir_all(parent)?;
                }
            }
            Box::new(BufWriter::new(File::create(path)?))
        }
        _ => Box::new(BufWriter::new(io::stdout().lock())),
    };

    for mut record in records {
        if args.omit_html {
            record.html.clear();
        }
        serde_json::to_writer(&mut writer, &record)?;
        writer.write_all(b"\n")?;
    }
    writer.flush()?;

    Ok(())
}
