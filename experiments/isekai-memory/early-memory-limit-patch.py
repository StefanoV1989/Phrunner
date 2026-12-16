#!/usr/bin/env python3
"""Early-seal diagnostic: align the custom heap limit with disposable control.
WordPress is not referenced. Reject post-seal mutation of this INI entry;
this experiment does not claim general INI mutation support.
"""
import pathlib,sys
p=pathlib.Path(sys.argv[1]);s=p.read_text()
old='    eval_ok("if(ini_set(\'memory_limit\',\'32M\')===false||ini_get(\'memory_limit\')!==\'32M\')throw new Exception(\'memory limit\');","custom heap memory limit");'
assert s.count(old)==1
s=s.replace(old,'''    eval_ok("if(ini_set('memory_limit','128M')===false||ini_get('memory_limit')!=='128M')throw new Exception('memory limit');","custom heap memory limit");''')
old='    zend_ini_entry *precision_entry;'
assert s.count(old)==1
s=s.replace(old,old+'''
    zend_ini_entry *limit_entry;
    zend_string *limit_value;
    size_t sealed_real_usage;''')
old='    a->precision_image=*a->precision_entry;'
assert s.count(old)==1
s=s.replace(old,old+'''
    a->limit_entry=zend_hash_str_find_ptr(EG(ini_directives),"memory_limit",sizeof("memory_limit")-1);
    CHECK(a->limit_entry&&a->limit_entry->value,"memory limit entry");
    a->limit_value=a->limit_entry->value;
    CHECK(PG(memory_limit)==128*1024*1024,"baseline PHP memory limit");
    a->sealed_real_usage=zend_memory_usage(1);
    fprintf(stderr,"TENSEI_EARLY_HEAP_SEAL real=%zu limit=%lld arena=%zu\\n",a->sealed_real_usage,(long long)PG(memory_limit),a->baseline);''')
old='    CHECK(!EG(current_execute_data)&&!EG(exception),"idle discard");'
assert s.count(old)==1
s=s.replace(old,old+'''
    CHECK(zend_hash_str_find_ptr(EG(ini_directives),"memory_limit",sizeof("memory_limit")-1)==a->limit_entry,"memory limit entry moved");
    CHECK(a->limit_entry->value==a->limit_value&&PG(memory_limit)==128*1024*1024,"unsupported post-seal memory limit mutation");
    if(a->restore_seq<8)fprintf(stderr,"TENSEI_EARLY_HEAP_BEFORE seq=%llu real=%zu arena=%zu limit=%lld\\n",(unsigned long long)a->restore_seq,zend_memory_usage(1),a->used,(long long)PG(memory_limit));''')
old='    CHECK(zend_mm_get_heap()==a->heap&&!strcmp(SG(request_info).request_uri,"/neutral"),"restored heap/SAPI");'
assert s.count(old)==1
s=s.replace(old,old+'''
    CHECK(a->limit_entry->value==a->limit_value&&PG(memory_limit)==128*1024*1024,"restored memory limit");
    CHECK(zend_memory_usage(1)==a->sealed_real_usage,"restored heap real usage");
    if(a->restore_seq<=8)fprintf(stderr,"TENSEI_EARLY_HEAP_AFTER seq=%llu real=%zu arena=%zu limit=%lld\\n",(unsigned long long)a->restore_seq,zend_memory_usage(1),a->used,(long long)PG(memory_limit));''')
p.write_text(s)
