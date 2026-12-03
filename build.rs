use std::{env, path::PathBuf, process::Command};
fn config(binary: &PathBuf, flag: &str) -> String {
    let out = Command::new(binary).arg(flag).output().expect("run php-config");
    assert!(out.status.success(), "php-config failed: {flag}");
    String::from_utf8(out.stdout).unwrap()
}
fn main() {
    println!("cargo:rerun-if-changed=native/bridge.c");
    println!("cargo:rerun-if-changed=native/bridge.h");
    println!("cargo:rerun-if-env-changed=PHP_CONFIG");
    let cfg = PathBuf::from(env::var("PHP_CONFIG").expect("set PHP_CONFIG to the ZTS embed php-config"));
    let mut builder = cc::Build::new();
    builder.file("native/bridge.c").flag("-std=gnu11");
    for flag in config(&cfg, "--includes").split_whitespace() {
        if let Some(dir) = flag.strip_prefix("-I") { builder.include(dir); }
        else { builder.flag(flag); }
    }
    builder.compile("phrunner_bridge");
    let prefix = PathBuf::from(config(&cfg, "--prefix").trim());
    let lib = [prefix.join("lib/libphp.a"), prefix.join("lib64/libphp.a")].into_iter()
        .find(|p| p.is_file()).expect("static libphp.a missing");
    println!("cargo:rustc-link-arg=-Wl,--export-dynamic");
    println!("cargo:rustc-link-arg=-Wl,--start-group");
    println!("cargo:rustc-link-arg={}", lib.display());
    for flag in config(&cfg, "--ldflags").split_whitespace().chain(config(&cfg, "--libs").split_whitespace()) {
        println!("cargo:rustc-link-arg={flag}");
    }
    println!("cargo:rustc-link-arg=-Wl,--end-group");
}
