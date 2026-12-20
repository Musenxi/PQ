use std::error::Error as _;
fn main() {
    let client = reqwest::blocking::Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .build()
        .unwrap();
    for url in [
        "https://data-api.binance.vision/api/v3/ticker/price?symbol=BTCUSDT",
        "https://api.predict.fun/",
        "https://api.predict.fun/v1/categories/btc-updown-5m-1796900700",
    ] {
        match client.get(url).header("User-Agent", "Mozilla/5.0").send() {
            Ok(r) => println!("{url} -> HTTP {}", r.status()),
            Err(e) => {
                println!("{url} -> ERR {e}");
                let mut src = e.source();
                while let Some(s) = src {
                    println!("    caused by: {s}");
                    src = s.source();
                }
            }
        }
    }
}
