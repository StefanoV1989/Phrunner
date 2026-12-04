//! Per-instance configuration. Paths are relative to the TOML file, not cwd.
//! Experimental safety gate: loopback only, one trusted application/process.
use serde::Deserialize;
use std::{error::Error, net::SocketAddr, path::{Path,PathBuf}};

type Result<T> = std::result::Result<T, Box<dyn Error>>;
fn default_listen()->SocketAddr { "127.0.0.1:8080".parse().unwrap() }
fn default_threads()->usize { std::thread::available_parallelism().map(|v|v.get()).unwrap_or(4).min(128) }
fn default_public()->PathBuf { "public".into() }
fn default_ini()->PathBuf { "php.ini".into() }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Server {
    #[serde(default="default_listen")] listen:SocketAddr,
    #[serde(default="default_threads")] php_threads:usize,
    max_inflight:Option<usize>,
}
impl Default for Server {
    fn default()->Self { Self { listen:default_listen(), php_threads:default_threads(),max_inflight:None } }
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Application { root:PathBuf, #[serde(default="default_public")] public:PathBuf }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Php { #[serde(default="default_ini")] ini:PathBuf }
impl Default for Php { fn default()->Self { Self { ini:default_ini() } } }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct FileConfig {
    #[serde(default)] server:Server,
    application:Application,
    #[serde(default)] php:Php,
}
pub struct Config {
    pub listen:SocketAddr,
    pub threads:usize,
    pub inflight:usize,
    pub root:PathBuf,
    pub public:PathBuf,
    pub script:PathBuf,
    pub ini:PathBuf,
}
fn finish(base:&Path, raw:FileConfig)->Result<Config> {
    let threads=raw.server.php_threads;
    let listen=raw.server.listen;
    if !listen.ip().is_loopback() || listen.port()==0 {
        return Err("experimental PHrunner requires a nonzero loopback listener; public listeners are not supported yet".into());
    }
    if !(1..=128).contains(&threads) {return Err("PHP threads must be 1..128".into());}
    let inflight=raw.server.max_inflight.unwrap_or_else(||128.max(threads*4));
    if inflight<threads || inflight>4096 {return Err("in-flight PHP requests must be >= PHP threads and <=4096".into());}
    let root=std::fs::canonicalize(base.join(raw.application.root))?;
    if !root.is_dir() {return Err("application root must be a directory".into());}
    let public=std::fs::canonicalize(root.join(raw.application.public))?;
    // Separate private application root and public document root.
    if public==root || !public.starts_with(&root) || !public.is_dir() {
        return Err("public must be a strict subdirectory of application root".into());
    }
    let script=std::fs::canonicalize(public.join("index.php"))?;
    if !script.starts_with(&public)||!script.is_file() {return Err("invalid public/index.php".into());}
    let ini=std::fs::canonicalize(base.join(raw.php.ini))?;
    if !ini.is_file() {return Err("PHP ini must be a file".into());}
    // An INI inside a tenant-writable tree allows extension/config injection.
    if ini.starts_with(&root) {return Err("PHP ini must be outside the application root".into());}
    Ok(Config{listen,threads,inflight,root,public,script,ini})
}
pub fn load(args:&[String])->Result<Config> {
    if args.first().map(String::as_str)==Some("--config") {
        if args.len()!=2 {return Err("usage: phrunner --config PATH".into());}
        let path=std::fs::canonicalize(&args[1])?;
        let raw:FileConfig=toml::from_str(&std::fs::read_to_string(&path)?)
            .map_err(|_| "invalid PHrunner TOML (unknown/missing fields or invalid values)")?;
        return finish(path.parent().ok_or("configuration directory missing")?,raw);
    }
    if args.len()>4 || args.iter().any(|x|x.starts_with("--")) {return Err("invalid arguments; use --help".into());}
    let base=std::env::current_dir()?;
    let port:u16=args.get(1).map(|v|v.parse()).transpose()?.unwrap_or(8080);
    finish(&base,FileConfig {
        server:Server {
            listen:SocketAddr::from(([127,0,0,1],port)),
            php_threads:args.get(2).map(|v|v.parse()).transpose()?.unwrap_or_else(default_threads),
            max_inflight:args.get(3).map(|v|v.parse()).transpose()?,
        },
        application:Application {root:args.first().map(PathBuf::from).unwrap_or_else(||"applications/demo".into()),public:default_public()},
        php:Php::default(),
    })
}
