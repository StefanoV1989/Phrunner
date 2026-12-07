# SakerPHP — approved future brand (2026-12-06)

Owner approved the original geometric falcon mark and colors exactly as shown in the conversation. Preserve [saker-mark.svg](saker-mark.svg) as the canonical vector source; do not redraw, recolor, rotate, simplify or replace it. Transparent background. The original presentation used the mark next to the word SakerPHP, with subtitle "The Rust-powered PHP web server." and the separate tagline "Native PHP. Rust performance. No recompilation." No particular wordmark font was fixed by the original UI; keep the approved symbol unchanged.

| Color | Hex |
|---|---|
| Main blue | #3389AA |
| Gold | #E3A14C |
| Light blue | #77B9D0 |
| Eye / dark blue | #182B37 |

Public name: **SakerPHP**. Short name: Saker. Mascot: saker falcon. Proposed command: saker. Application-private config filename: **SakerFile** (capital S and F; no extension). The project remains PHrunner during development. The mark and brand documents are preparation only, not a launch or runtime rename. Do not replace PHrunnerFile or existing PHP API names yet.

Before the official release, perform an explicit rebranding migration: rename repository only after owner approval and collision/trademark/package checks; preserve Git history and release references; migrate executable/package/service/config paths, PHP API names and environment variables with documented compatibility where practical; update CI, install guides, URLs, tests, licensing and release checksums. Retain historical benchmark attribution to their original commits and binaries. Avoid implying PHP endorsement or an unverified performance/zero-downtime guarantee. PHP-only application source changes do not require rebuilding the server; runtime version upgrades do.

## Meaning and pronunciation

English saker /ˈseɪkə(r)/ (first syllable like "say") refers to the saker falcon, Falco cherrug (Italian falco sacro). English via Old French sacre from Arabic ṣaqr, falcon. Source: https://www.collinsdictionary.com/dictionary/english/saker. Symbolizes speed, agility, precision and power; not a literal acronym or assertion of benchmark supremacy. Original mark geometry/colors unchanged.


## 2026-12-07 naming reconsideration (latest owner decision)

The product is general-purpose HTTP/static/reverse proxy with optional native PHP. SakerPHP remains the temporary name; the owner does not approve plain Saker or Saker Server as the final name and is considering a more distinctive neutral name associated with flight, speed, agility or direct execution. Preserve the approved falcon vector and palette; no replacement or rename is authorized. Any candidate requires software/project/package/domain and relevant trademark clearance before adoption. The previous naming/CLI proposals are provisional.


## 2026-12-07 command naming confirmation

Owner confirms SakerPHP remains the project name and `saker` is the public server command. Use it in all new user-facing documentation; internal Cargo executable and repository names remain temporarily unchanged for regression compatibility. Package adds relative symlink `saker -> phrunner` (no wrapper or request overhead) and `saker-master -> phrunner-master` for the separate PHP-free administrative process. The future unified CLI must route management subcommands appropriately; do not imply the satellite currently handles master-only commands. Existing packaging archive names remain transitional. Owner suggests a thin stylized gold halo as a possible visual pun on Italian *falco sacro*; this is not a literal English translation of Saker. Preserve canonical original mark until the halo variant is approved. Spell Saker, pronounced /ˈseɪkər/, not Seeker (/ˈsiːkər/).


## Command collision research checkpoint

Saker is used by unrelated software (including saker.build, Python Saker and a Rust crate), so global command uniqueness cannot be presumed. Their documented Java/Python invocation does not itself prove a bare CLI collision. Keep SakerPHP / saker provisional, perform local preflight and never overwrite another tool. Trademark clearance is separate: US registration 5985574 is a relevant software-services lead, not a completed validity or jurisdiction review. Adding PHP does not automatically resolve confusion. PHP's current license guidance and earlier-version license option must be reviewed alongside bundled PHP/Zend and logo terms before distribution: https://www.php.net/license/ . No legal clearance or rebrand declared.


## 2026-12-07 final CLI namespace (owner decision)

Only one public executable: `saker`. All PHP-related operations use `saker php ...`. The combined package contains both private implementation executables; the master-only archive offers the same launcher for management commands. No public `saker-master` alias in new packages. The launcher uses exec and exits into the actual native process at startup; no request-time wrapper. Keep underlying executable names and internal invocation protocols for compatibility and CI. Product/repository final naming and install ownership handling remain separate.


## 2026-12-07 corrected owner CLI decision (supersedes all earlier CLI proposals)

Project name: **SakerPHP**. Single public executable: **`sakerphp`**, all lowercase, no space. Commands are `sakerphp install`, `sakerphp versions`, `sakerphp config stage`, `sakerphp extension install`, `sakerphp run`, and `sakerphp --help`. Do not publish `saker`, `saker php` or `saker-master` as public commands. Historical naming entries above are retained only for provenance. Internal executable, repository and archive names remain unchanged for now. The launcher execs the selected implementation once, with no request-time wrapper. Collision preflight checks only the actual new public command. No change to the approved brand mark or benchmark reference.
