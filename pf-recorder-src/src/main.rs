//! PredictFun BTC/ETH 5m order-book recorder — Rust port of pf_recorder.py.
//!
//! Behavior parity with the Python recorder:
//! - polls PF API (key via Muse vault surrogate over the authd unix socket)
//!   for current + next 5m windows, BTC and ETH
//! - cat row once per window (+ refresh after open to capture startPrice),
//!   book row ~1/s/window (top-15 levels/side), Binance spot rows ~1/s
//! - output: pfbook-YYYY-MM-DD.jsonl (UTC days) in the data dir,
//!   row types cat|book|spot|hb, yesterday's file gzipped daily
//! - PF GET retries 3x with 0.5/1/2s backoff on transport errors / HTTP 5xx
//! - loop catch-all: one bad iteration never kills the process
//! - SIGTERM/SIGINT leave an hb "signal" row before exit
//!
//! Egress on this VM goes through the HTTP proxy in HTTPS_PROXY; reqwest
//! honors it by default (ureq does not, and direct egress is blocked).
//!
//! Data dir: $PF_RECORDER_DATA or ~/workspace/pf-recorder/data.

use std::collections::{HashMap, HashSet};
use std::fs::OpenOptions;
use std::io::{Read, Write};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use serde_json::{json, Map, Value};

const LEVELS: usize = 15;
const PF_BASE: &str = "https://api.predict.fun";
const CREDENTIAL_NAME: &str = "custom.predictfun";
const UA: &str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 \
                  (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
const SERIES: [(&str, &str); 2] = [("btc", "BTCUSDT"), ("eth", "ETHUSDT")];

fn now_f64() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

/// UTC (year, month, day) from unix seconds — civil-from-days algorithm.
fn utc_ymd(ts: i64) -> (i64, u32, u32) {
    let days = ts.div_euclid(86_400);
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let m = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    (if m <= 2 { y + 1 } else { y }, m, d)
}

fn day_string(ts: f64) -> String {
    let (y, m, d) = utc_ymd(ts as i64);
    format!("{y:04}-{m:02}-{d:02}")
}

fn append_row(data_dir: &Path, row: &Value) {
    use std::io::Write as _;
    use std::sync::Mutex;
    static WRITE_LOCK: Mutex<()> = Mutex::new(());
    let ts = row.get("_recv").and_then(Value::as_f64).unwrap_or_else(now_f64);
    let path = data_dir.join(format!("pfbook-{}.jsonl", day_string(ts)));
    let line = format!("{row}\n");
    let _guard = WRITE_LOCK.lock().unwrap_or_else(|e| e.into_inner());
    if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(path) {
        let _ = f.write_all(line.as_bytes());
    }
}

fn hb_row(data_dir: &Path, t0: f64, event: &str, extra: Map<String, Value>) {
    let mut row = Map::new();
    row.insert("type".into(), json!("hb"));
    row.insert("_recv".into(), json!(t0));
    row.insert("event".into(), json!(event));
    row.extend(extra);
    append_row(data_dir, &Value::Object(row));
}

struct Recorder {
    data_dir: PathBuf,
    client: reqwest::blocking::Client,
    /// Direct API key read once at startup from $PF_API_KEY_FILE (e.g. the
    /// key file lizi placed on the Tokyo server). When set, requests carry
    /// it as x-api-key and the vault surrogate is not used. The value is
    /// never logged or written to the data files.
    api_key: Option<String>,
    /// API base override via $PF_API_BASE (testing); default PF_BASE.
    api_base: String,
}

impl Recorder {
    fn from_env(data_dir: PathBuf, client: reqwest::blocking::Client) -> Self {
        let api_key = std::env::var("PF_API_KEY_FILE").ok().and_then(|p| {
            std::fs::read_to_string(p)
                .ok()
                .map(|s| s.trim().to_string())
                .filter(|s| !s.is_empty())
        });
        let api_base = std::env::var("PF_API_BASE").unwrap_or_else(|_| PF_BASE.to_string());
        Recorder {
            data_dir,
            client,
            api_key,
            api_base,
        }
    }

    fn clone_for_thread(&self) -> Self {
        Recorder {
            data_dir: self.data_dir.clone(),
            client: self.client.clone(),
            api_key: self.api_key.clone(),
            api_base: self.api_base.clone(),
        }
    }
}

impl Recorder {
    fn append(&self, row: &Value) {
        append_row(&self.data_dir, row);
    }

    fn hb(&self, t0: f64, event: &str, extra: Map<String, Value>) {
        hb_row(&self.data_dir, t0, event, extra);
    }

    /// Fetch a credential surrogate from authd (mirrors dynamic_credentials.py).
    /// Returns (header_name, header_value).
    fn surrogate_header(&self) -> Result<(String, String), String> {
        let sock_path = std::env::var("JARVIS_AUTHD_SOCK")
            .unwrap_or_else(|_| "/run/hatch/auth/authd.sock".to_string());
        let body = json!({"name": CREDENTIAL_NAME}).to_string();
        let req = format!(
            "POST /v1/credentials/surrogate HTTP/1.1\r\n\
             Host: authd.local\r\n\
             Content-Type: application/json\r\n\
             Content-Length: {}\r\n\
             Connection: close\r\n\r\n{}",
            body.len(),
            body
        );
        let mut conn =
            UnixStream::connect(&sock_path).map_err(|e| format!("authd connect: {e}"))?;
        conn.set_read_timeout(Some(Duration::from_secs(5))).ok();
        conn.set_write_timeout(Some(Duration::from_secs(5))).ok();
        conn.write_all(req.as_bytes())
            .map_err(|e| format!("authd write: {e}"))?;
        let mut raw = Vec::new();
        conn.read_to_end(&mut raw)
            .map_err(|e| format!("authd read: {e}"))?;
        let text = String::from_utf8_lossy(&raw);
        let (head, resp_body) = text
            .split_once("\r\n\r\n")
            .ok_or_else(|| "authd returned a malformed HTTP response".to_string())?;
        let status: u32 = head
            .lines()
            .next()
            .and_then(|l| l.split_whitespace().nth(1))
            .and_then(|s| s.parse().ok())
            .ok_or_else(|| "authd returned malformed status".to_string())?;
        if status != 200 {
            return Err(format!(
                "authd surrogate returned HTTP {status}: {}",
                resp_body.trim()
            ));
        }
        let payload: Value = serde_json::from_str(resp_body)
            .map_err(|e| format!("authd surrogate response was not JSON: {e}"))?;
        let entries = payload
            .get("credentials")
            .and_then(Value::as_array)
            .cloned()
            .unwrap_or_default();
        for entry in &entries {
            if entry.get("name").and_then(Value::as_str) != Some("access_token") {
                continue;
            }
            let surrogate = entry
                .get("surrogate")
                .and_then(Value::as_str)
                .unwrap_or("")
                .trim()
                .to_string();
            if !surrogate.starts_with("hsurr:") {
                return Err("authd returned a non-surrogate value".to_string());
            }
            match entry.get("placement") {
                Some(Value::String(p)) if p == "bearer_header" => {
                    return Ok(("Authorization".to_string(), format!("Bearer {surrogate}")));
                }
                Some(Value::Object(p)) => {
                    if let Some(h) = p.get("custom_header").and_then(Value::as_str) {
                        return Ok((h.to_string(), surrogate));
                    }
                    return Err(format!("unsupported credential placement: {p:?}"));
                }
                other => {
                    return Err(format!("unsupported credential placement: {other:?}"));
                }
            }
        }
        Err(format!(
            "missing access_token surrogate for credential {CREDENTIAL_NAME}"
        ))
    }

    /// PF API GET with retries (mirrors pf_client.get).
    /// Returns (status, parsed_json_or_null). Transport failures after all
    /// retries, and surrogate-fetch failures, are Err.
    fn pf_get(&self, path: &str) -> Result<(u16, Value), String> {
        let mut last_err = String::new();
        for attempt in 0..3 {
            // direct key file if configured; otherwise surrogate fetch,
            // whose failure propagates immediately, like the Python client
            let (hname, hval) = match &self.api_key {
                Some(k) => ("x-api-key".to_string(), k.clone()),
                None => self.surrogate_header()?,
            };
            let resp = self
                .client
                .get(format!("{}{path}", self.api_base))
                .header("User-Agent", UA)
                .header("Accept", "application/json, text/plain, */*")
                .header("Accept-Language", "en-US,en;q=0.9")
                .header(&hname, &hval)
                .timeout(Duration::from_secs(30))
                .send();
            match resp {
                Ok(r) => {
                    let status = r.status().as_u16();
                    if status >= 500 && attempt < 2 {
                        std::thread::sleep(Duration::from_millis(500 << attempt));
                        continue;
                    }
                    let body = r.text().unwrap_or_default();
                    let parsed = serde_json::from_str(&body).unwrap_or(Value::Null);
                    return Ok((status, parsed));
                }
                Err(e) => {
                    last_err = e.to_string();
                    if attempt < 2 {
                        std::thread::sleep(Duration::from_millis(500 << attempt));
                    }
                }
            }
        }
        Err(last_err)
    }

    fn spot_price(&self, symbol: &str) -> Result<f64, String> {
        let url = format!("https://data-api.binance.vision/api/v3/ticker/price?symbol={symbol}");
        let mut last_err = String::new();
        for attempt in 0..2 {
            let resp = self
                .client
                .get(&url)
                .timeout(Duration::from_secs(10))
                .send();
            match resp {
                Ok(r) => {
                    let status = r.status().as_u16();
                    let text = r.text().map_err(|e| format!("spot read: {e}"))?;
                    if status != 200 {
                        // e.g. Binance 429/418 rate-limit body has no price field;
                        // do not retry into a limit window — next tick tries again
                        return Err(format!(
                            "spot HTTP {status}: {}",
                            trunc(&text, 80)
                        ));
                    }
                    let body: Value =
                        serde_json::from_str(&text).map_err(|e| format!("spot json: {e}"))?;
                    return body
                        .get("price")
                        .and_then(|p| {
                            p.as_f64()
                                .or_else(|| p.as_str().and_then(|s| s.parse().ok()))
                        })
                        .ok_or_else(|| "spot price missing".to_string());
                }
                Err(e) => {
                    last_err = e.to_string();
                    if attempt == 0 {
                        std::thread::sleep(Duration::from_secs(1));
                    }
                }
            }
        }
        Err(last_err)
    }

    fn gzip_old(&self, today: &str) {
        let entries = match std::fs::read_dir(&self.data_dir) {
            Ok(e) => e,
            Err(_) => return,
        };
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().to_string();
            if name.starts_with("pfbook-") && name.ends_with(".jsonl") {
                let d = &name[7..name.len() - 6];
                if d < today {
                    let src = entry.path();
                    let dst = self.data_dir.join(format!("{name}.gz"));
                    let ok = (|| -> std::io::Result<()> {
                        let mut fi = std::fs::File::open(&src)?;
                        let fo = std::fs::File::create(&dst)?;
                        let mut gz =
                            flate2::write::GzEncoder::new(fo, flate2::Compression::default());
                        std::io::copy(&mut fi, &mut gz)?;
                        gz.finish()?;
                        Ok(())
                    })();
                    if ok.is_ok() {
                        let _ = std::fs::remove_file(&src);
                    }
                }
            }
        }
    }

    fn append_cat(&self, data: &Value, t0: f64, slug: &str) {
        if let Value::Object(obj) = data {
            let mut row = obj.clone();
            row.insert("type".into(), json!("cat"));
            row.insert("_recv".into(), json!(t0));
            row.insert("slug".into(), json!(slug));
            self.append(&Value::Object(row));
        }
    }
}

fn trunc(s: &str, n: usize) -> String {
    s.chars().take(n).collect()
}

fn id_string(id: &Value) -> String {
    match id {
        Value::String(s) => s.clone(),
        other => other.to_string(),
    }
}

fn main() {
    let data_dir = std::env::var("PF_RECORDER_DATA")
        .map(PathBuf::from)
        .unwrap_or_else(|_| {
            let home = std::env::var("HOME").unwrap_or_else(|_| "/home/hatch".to_string());
            PathBuf::from(home).join("workspace/pf-recorder/data")
        });
    let _ = std::fs::create_dir_all(&data_dir);

    let client = reqwest::blocking::Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .connect_timeout(Duration::from_secs(10))
        .build()
        .expect("build http client");
    let rec = Recorder::from_env(data_dir.clone(), client);

    // signal thread: leave an hb "signal" row, then exit
    {
        let dir = data_dir.clone();
        std::thread::spawn(move || {
            use signal_hook::iterator::Signals;
            if let Ok(mut signals) =
                Signals::new([signal_hook::consts::SIGTERM, signal_hook::consts::SIGINT])
            {
                for sig in signals.forever() {
                    let mut extra = Map::new();
                    extra.insert("sig".into(), json!(sig));
                    hb_row(&dir, now_f64(), "signal", extra);
                    std::process::exit(0);
                }
            }
        });
    }

    let mut markets: HashMap<String, Value> = HashMap::new(); // slug -> market_id
    let mut cat_started: HashSet<String> = HashSet::new();
    let mut last_spot: f64 = 0.0;
    let mut last_hb: f64 = 0.0;
    let mut last_gz_day = String::new();

    let mut extra = Map::new();
    extra.insert("pid".into(), json!(std::process::id()));
    rec.hb(now_f64(), "start", extra);

    // Extension thread (2026-12-19): BNB 5m + BTC/ETH 15m windows and BNB
    // spot, on its own 1s loop so the original BTC/ETH 5m tick cadence
    // (and the running T+180 forward test sample) is untouched.
    {
        let rec2 = rec.clone_for_thread();
        std::thread::spawn(move || new_series_loop(&rec2));
    }

    loop {
        let t0 = now_f64();
        let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            tick(
                &rec,
                t0,
                &mut markets,
                &mut cat_started,
                &mut last_spot,
                &mut last_hb,
                &mut last_gz_day,
            )
        }));
        if let Err(payload) = result {
            let msg = payload
                .downcast_ref::<&str>()
                .map(|s| s.to_string())
                .or_else(|| payload.downcast_ref::<String>().cloned())
                .unwrap_or_else(|| "panic".to_string());
            let mut extra = Map::new();
            extra.insert("error".into(), json!(trunc(&msg, 200)));
            rec.hb(now_f64(), "loop_error", extra);
            std::thread::sleep(Duration::from_secs(2));
        }
        let dt = now_f64() - t0;
        if dt < 1.0 {
            std::thread::sleep(Duration::from_secs_f64(1.0 - dt));
        }
    }
}

#[allow(clippy::too_many_arguments)]
fn tick(
    rec: &Recorder,
    t0: f64,
    markets: &mut HashMap<String, Value>,
    cat_started: &mut HashSet<String>,
    last_spot: &mut f64,
    last_hb: &mut f64,
    last_gz_day: &mut String,
) {
    let now = t0 as i64;
    let cur = now - now.rem_euclid(300);

    match rec.spot_price("BTCUSDT") {
        Ok(sp) if sp != 0.0 => {
            *last_spot = sp;
            rec.append(&json!({"type": "spot", "_recv": t0, "p": sp}));
        }
        Ok(_) => {}
        Err(e) => {
            let mut extra = Map::new();
            extra.insert("error".into(), json!(trunc(&e, 120)));
            rec.hb(t0, "spot_error", extra);
        }
    }
    match rec.spot_price("ETHUSDT") {
        Ok(sp) if sp != 0.0 => {
            rec.append(&json!({"type": "spot", "_recv": t0, "p": sp, "sym": "ETHUSDT"}));
        }
        Ok(_) => {}
        Err(e) => {
            let mut extra = Map::new();
            extra.insert("error".into(), json!(trunc(&e, 120)));
            rec.hb(t0, "spot_error", extra);
        }
    }

    for (pfx, _sym) in SERIES {
        for w in [cur, cur + 300] {
            let slug = format!("{pfx}-updown-5m-{w}");
            if let Err(e) = poll_slug(rec, t0, now, w, &slug, markets, cat_started) {
                let mut extra = Map::new();
                extra.insert("slug".into(), json!(slug));
                extra.insert("error".into(), json!(trunc(&e, 120)));
                rec.hb(t0, "pf_error", extra);
            }
        }
    }

    markets.retain(|s, _| {
        s.rsplit('-')
            .next()
            .and_then(|x| x.parse::<i64>().ok())
            .map(|w| w >= cur - 300)
            .unwrap_or(false)
    });
    cat_started.retain(|s| {
        s.rsplit('-')
            .next()
            .and_then(|x| x.parse::<i64>().ok())
            .map(|w| w >= cur - 300)
            .unwrap_or(false)
    });

    if t0 - *last_hb >= 60.0 {
        *last_hb = t0;
        let mut extra = Map::new();
        extra.insert("spot".into(), json!(*last_spot));
        rec.hb(t0, "heartbeat", extra);
    }

    let today = day_string(t0);
    if today != *last_gz_day {
        *last_gz_day = today.clone();
        rec.gzip_old(&today);
    }
}

/// Extension markets: (slug prefix, window seconds, slug duration label).
const NEW_SERIES: [(&str, i64, &str); 3] = [
    ("bnb", 300, "5m"),
    ("btc", 900, "15m"),
    ("eth", 900, "15m"),
];

fn new_series_loop(rec: &Recorder) {
    let mut markets: HashMap<String, Value> = HashMap::new();
    let mut cat_started: HashSet<String> = HashSet::new();
    loop {
        let t0 = now_f64();
        let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            new_series_tick(rec, t0, &mut markets, &mut cat_started)
        }));
        if let Err(payload) = result {
            let msg = payload
                .downcast_ref::<&str>()
                .map(|s| s.to_string())
                .or_else(|| payload.downcast_ref::<String>().cloned())
                .unwrap_or_else(|| "panic".to_string());
            let mut extra = Map::new();
            extra.insert("error".into(), json!(trunc(&msg, 200)));
            rec.hb(now_f64(), "loop_error", extra);
            std::thread::sleep(Duration::from_secs(2));
        }
        let dt = now_f64() - t0;
        if dt < 1.0 {
            std::thread::sleep(Duration::from_secs_f64(1.0 - dt));
        }
    }
}

fn new_series_tick(
    rec: &Recorder,
    t0: f64,
    markets: &mut HashMap<String, Value>,
    cat_started: &mut HashSet<String>,
) {
    let now = t0 as i64;
    match rec.spot_price("BNBUSDT") {
        Ok(sp) if sp != 0.0 => {
            rec.append(&json!({"type": "spot", "_recv": t0, "p": sp, "sym": "BNBUSDT"}));
        }
        Ok(_) => {}
        Err(e) => {
            let mut extra = Map::new();
            extra.insert("error".into(), json!(trunc(&e, 120)));
            rec.hb(t0, "spot_error", extra);
        }
    }
    for (pfx, dur, label) in NEW_SERIES {
        let cur = now - now.rem_euclid(dur);
        for w in [cur, cur + dur] {
            let slug = format!("{pfx}-updown-{label}-{w}");
            if let Err(e) = poll_slug(rec, t0, now, w, &slug, markets, cat_started) {
                let mut extra = Map::new();
                extra.insert("slug".into(), json!(slug));
                extra.insert("error".into(), json!(trunc(&e, 120)));
                rec.hb(t0, "pf_error", extra);
            }
        }
    }
    let keep_from = now - 1800;
    markets.retain(|s, _| {
        s.rsplit('-')
            .next()
            .and_then(|x| x.parse::<i64>().ok())
            .map(|w| w >= keep_from)
            .unwrap_or(false)
    });
    cat_started.retain(|s| {
        s.rsplit('-')
            .next()
            .and_then(|x| x.parse::<i64>().ok())
            .map(|w| w >= keep_from)
            .unwrap_or(false)
    });
}

fn poll_slug(
    rec: &Recorder,
    t0: f64,
    now: i64,
    w: i64,
    slug: &str,
    markets: &mut HashMap<String, Value>,
    cat_started: &mut HashSet<String>,
) -> Result<(), String> {
    if !markets.contains_key(slug) {
        let (status, body) = rec.pf_get(&format!("/v1/categories/{slug}"))?;
        let mkts = body
            .get("data")
            .and_then(|d| d.get("markets"))
            .and_then(Value::as_array)
            .cloned()
            .unwrap_or_default();
        if status == 200 && !mkts.is_empty() {
            let id = mkts[0].get("id").cloned().unwrap_or(Value::Null);
            markets.insert(slug.to_string(), id);
            if let Some(data) = body.get("data") {
                rec.append_cat(data, t0, slug);
            }
        } else {
            return Ok(()); // continue, like the Python recorder
        }
    }

    if !cat_started.contains(slug) && now >= w {
        // first fetch happened pre-start, when startPrice was null;
        // refresh once after the window opens to capture it
        let (status, body) = rec.pf_get(&format!("/v1/categories/{slug}"))?;
        let mkts = body
            .get("data")
            .and_then(|d| d.get("markets"))
            .and_then(Value::as_array)
            .cloned()
            .unwrap_or_default();
        if status == 200 && !mkts.is_empty() {
            let vd = mkts[0].get("variantData").cloned().unwrap_or(Value::Null);
            let has_start = vd
                .get("startPrice")
                .map(|v| !v.is_null() && v.as_f64().map(|f| f != 0.0).unwrap_or(true))
                .unwrap_or(false);
            if has_start {
                if let Some(data) = body.get("data") {
                    rec.append_cat(data, t0, slug);
                }
                cat_started.insert(slug.to_string());
            }
        }
    }

    let market_id = markets.get(slug).cloned().unwrap_or(Value::Null);
    let (status, body) =
        rec.pf_get(&format!("/v1/markets/{}/orderbook", id_string(&market_id)))?;
    if status == 200 {
        if let Some(d) = body.get("data") {
            let trim = |key: &str| -> Value {
                let arr = d
                    .get(key)
                    .and_then(Value::as_array)
                    .cloned()
                    .unwrap_or_default();
                Value::Array(arr.into_iter().take(LEVELS).collect())
            };
            rec.append(&json!({
                "type": "book",
                "_recv": now_f64(),
                "slug": slug,
                "market": market_id,
                "asks": trim("asks"),
                "bids": trim("bids"),
            }));
        }
    }
    Ok(())
}
