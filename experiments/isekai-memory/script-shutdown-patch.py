#!/usr/bin/env python3
"""Opt-in generic script shutdown gate. Apply after global-script-patch.py."""
import pathlib,sys
p=pathlib.Path(sys.argv[1]);s=p.read_text()
old='#undef main'
assert s.count(old)==1
s=s.replace(old,old+'\n#include "ext/standard/basic_functions.h"')
old='''            if(ok){
                script_response(&retval,out);'''
assert s.count(old)==1
s=s.replace(old,'''            if(ok){
                if(getenv("TENSEI_SCRIPT_SHUTDOWN")){
                    // Normal PHP shutdown callbacks, while request resources
                    // remain alive. A trusted application finalizer verifies
                    // completion and closes its own resources. This does NOT
                    // yet implement full RSHUTDOWN or object destruction.
                    php_call_shutdown_functions();
                    CHECK(!EG(exception),"script shutdown exception");
                    php_free_shutdown_functions();
                    eval_ok("tensei_script_finalize();","script finalizer");
                }
                script_response(&retval,out);''')
p.write_text(s)
