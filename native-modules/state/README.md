# Native state prototype

Independent, standard-library-only Rust crate; not linked into Saker. First development checkpoint for the explicit module-name build lifecycle. A validated caller persists last approved source/artifact digests and generation, separate from source observation. Restart plan never considers new source and refuses missing/wrong artifact verification. Default disabled. Dirty and missing source statuses are independent of active execution; disabled state persists. Unit tests cover metadata round-trip, dirty restart, failed candidate, disable, corruption and module name validation.

No compiler or execution is invoked. No actual hashing of artifacts or trees, no sandbox, no tenant-accessible API, no build, no runtime integration, no Panel, no CLI. Private directory creation/ownership, safe dirfd operations, site identity, authorization, locking/generation fencing, artifact durability, immutable source snapshots, crash consistency reconciliation and executable verification are mandatory before integration. The verified digest is supplied by the future trusted artifact verifier, not user input. A post-rename fsync failure has uncertain durability; reconcile, do not promise the old state. Do not merge or expose to tenants until reviewed and validated. See docs/SAKER-NATIVE-ROADMAP.md.

Test: cargo test --manifest-path native-modules/state/Cargo.toml
