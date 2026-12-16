#!/usr/bin/env python3
"""CI-only scoped default-schema compatibility variant.
A missing handshake schema maps to the single configured schema; explicit
foreign schema, wrong account/password/plugin remain rejected. This is not
transparent no-default-schema semantics and is not a production default.
"""
import pathlib,sys
p=pathlib.Path(sys.argv[1]);s=p.read_text()
old='    if user!=s.user.as_slice()||db!=s.db.as_slice()||plugin!=PLUGIN||!bool::from(proof.ct_eq(&scramble(&s.password,nonce))){return Err(auth_error())}'
assert s.count(old)==1
s=s.replace(old,'''    let schema_ok=db==s.db.as_slice() ||
        (db.is_empty() && std::env::var("PHRUNNER_PROXY_SCOPED_DEFAULT_SCHEMA").as_deref()==Ok("1"));
    if user!=s.user.as_slice()||!schema_ok||plugin!=PLUGIN||!bool::from(proof.ct_eq(&scramble(&s.password,nonce))){return Err(auth_error())}''')
p.write_text(s)
