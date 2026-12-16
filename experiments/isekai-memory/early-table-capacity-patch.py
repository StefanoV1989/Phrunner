#!/usr/bin/env python3
"""Generic early-seal table capacity experiment; all restore checks remain.
Only applied to a disposable diagnostic worktree."""
import pathlib,sys
p=pathlib.Path(sys.argv[1]);s=p.read_text()
old='    zend_hash_extend(ht,ht->nNumUsed+256,0);'
assert s.count(old)==1
s=s.replace(old,'''    uint32_t reserve=ht->nNumUsed+256;
    if(reserve<16384)reserve=16384;
    zend_hash_extend(ht,reserve,0);
    CHECK(ht->nTableSize>=reserve,"native preallocated capacity");
    fprintf(stderr,"TENSEI_NATIVE_TABLE_RESERVED entries=%u capacity=%u\\n",ht->nNumUsed,ht->nTableSize);''')
p.write_text(s)
