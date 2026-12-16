#!/usr/bin/env python3
"""Generic CI-only global-scope PHP script dispatch variant.
No framework identifiers or routes. Existing callback path remains unchanged.
Apply after shared PGO build in a disposable source worktree.
"""
import pathlib,sys
p=pathlib.Path(sys.argv[1])
s=p.read_text()
old='static _Thread_local bool warm_diagnostic,disposable;'
assert s.count(old)==1
s=s.replace(old,old+'\nstatic _Thread_local const char *dispatch_script;')
old='    owner_rank=owner;'
assert s.count(old)==1
s=s.replace(old,old+'''
    dispatch_script=getenv("TENSEI_DISPATCH_SCRIPT");
    if(dispatch_script)CHECK(dispatch_script[0]=='/',"absolute trusted script path");
''')
old='''    zend_first_try{
        ok=call_user_function(EG(function_table),NULL,callable,&retval,4,params)==SUCCESS&&!EG(exception)&&Z_TYPE(retval)==IS_ARRAY;
    }zend_catch{ok=0;}zend_end_try();'''
assert s.count(old)==1
s=s.replace(old,'''    zend_first_try{
        if(dispatch_script){
            CHECK(!EG(current_execute_data)&&!EG(exception),"global script boundary");
            CHECK(!zend_hash_str_exists(&EG(symbol_table),"tensei_script_input",sizeof("tensei_script_input")-1),"script input collision");
            zval input;
            array_init_size(&input,4);
            for(int i=0;i<4;i++){Z_TRY_ADDREF(params[i]);add_next_index_zval(&input,&params[i]);}
            zend_hash_str_update(&EG(symbol_table),"tensei_script_input",sizeof("tensei_script_input")-1,&input);
            // Header list is owned by this logical request. Buffer body in
            // the trusted script; never send raw embed output to clients.
            SG(headers_sent)=0;SG(request_info).no_headers=0;
            CHECK(sapi_header_op(SAPI_HEADER_DELETE_ALL,NULL)==SUCCESS,"clear logical headers");
            CHECK(sapi_header_op(SAPI_HEADER_SET_STATUS,(void*)(intptr_t)200)==SUCCESS,"initial status");
            SG(sapi_headers).send_default_content_type=1;
            ok=zend_eval_string("require getenv('TENSEI_DISPATCH_SCRIPT')",&retval,"global script dispatch")==SUCCESS&&!EG(exception)&&Z_TYPE(retval)==IS_ARRAY;
            CHECK(!SG(headers_sent),"unexpected script output or flush");
            CHECK(zend_hash_str_del(&EG(symbol_table),"tensei_script_input",sizeof("tensei_script_input")-1)==SUCCESS,"remove script input");
            SG(headers_sent)=1;SG(request_info).no_headers=1;
        }else{
            ok=call_user_function(EG(function_table),NULL,callable,&retval,4,params)==SUCCESS&&!EG(exception)&&Z_TYPE(retval)==IS_ARRAY;
        }
    }zend_catch{ok=0;}zend_end_try();''')
p.write_text(s)
