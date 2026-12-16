#!/usr/bin/env python3
"""Generic CI-only global-scope script transport with bounded SAPI capture.
No framework identifiers or routes. Existing callback path remains unchanged.
"""
import pathlib,sys
p=pathlib.Path(sys.argv[1])
s=p.read_text()
old='static _Thread_local bool warm_diagnostic,disposable;'
assert s.count(old)==1
s=s.replace(old,old+'''
static _Thread_local const char *dispatch_script;
static _Thread_local http_reply *script_capture;
static size_t (*original_write)(const char *,size_t);
static void (*original_flush)(void *);
static size_t script_write(const char *data,size_t len){
    if(!script_capture)return original_write(data,len);
    CHECK(script_capture->body_len<=script_capture->body_cap&&len<=script_capture->body_cap-script_capture->body_len,"script response body bound");
    memcpy(script_capture->body+script_capture->body_len,data,len);
    script_capture->body_len+=len;
    return len;
}
static void script_flush(void *context){
    if(!script_capture)original_flush(context);
}
static int script_send_headers(sapi_headers_struct *headers){
    (void)headers;
    // SAPI still commits its logical header list and default Content-Type;
    // no network writes occur until the request has been restored.
    return SAPI_HEADER_SENT_SUCCESSFULLY;
}
static void script_response(zval *retval,http_reply *out){
    php_output_end_all();
    CHECK(sapi_send_headers()==SUCCESS,"script finalize headers");
    zval_ptr_dtor(retval);
    array_init_size(retval,3);
    add_next_index_long(retval,SG(sapi_headers).http_response_code);
    zval headers;
    array_init(&headers);
    zend_llist_position pos;
    sapi_header_struct *h=zend_llist_get_first_ex(&SG(sapi_headers).headers,&pos);
    while(h){
        const char *colon=memchr(h->header,':',h->header_len);
        CHECK(colon&&colon>h->header,"script header format");
        const char *end=h->header+h->header_len,*value=colon+1;
        while(value<end&&(*value==' '||*value=='\\\\t'))++value;
        zval pair;
        array_init_size(&pair,2);
        add_next_index_stringl(&pair,h->header,colon-h->header);
        add_next_index_stringl(&pair,value,end-value);
        add_next_index_zval(&headers,&pair);
        h=zend_llist_get_next_ex(&SG(sapi_headers).headers,&pos);
    }
    add_next_index_zval(retval,&headers);
    add_next_index_stringl(retval,(char*)out->body,out->body_len);
}
''')
old='    php_embed_module.php_ini_ignore_cwd=1;'
assert s.count(old)==1
s=s.replace(old,'''    if(getenv("TENSEI_DISPATCH_SCRIPT")){
        original_write=php_embed_module.ub_write;
        original_flush=php_embed_module.flush;
        CHECK(original_write&&original_flush,"embed output callbacks");
        php_embed_module.ub_write=script_write;
        php_embed_module.flush=script_flush;
        php_embed_module.send_headers=script_send_headers;
    }
'''+old)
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
            CHECK(!EG(current_execute_data)&&!EG(exception)&&!script_capture,"global script boundary");
            CHECK(!zend_hash_str_exists(&EG(symbol_table),"tensei_script_input",sizeof("tensei_script_input")-1),"script input collision");
            zval input;
            array_init_size(&input,4);
            for(int i=0;i<4;i++){Z_TRY_ADDREF(params[i]);add_next_index_zval(&input,&params[i]);}
            zend_hash_str_update(&EG(symbol_table),"tensei_script_input",sizeof("tensei_script_input")-1,&input);
            CHECK(php_output_get_level()==0,"unexpected baseline output buffer");
            SG(headers_sent)=0;SG(request_info).no_headers=0;
            CHECK(sapi_header_op(SAPI_HEADER_DELETE_ALL,NULL)==SUCCESS,"clear logical headers");
            CHECK(sapi_header_op(SAPI_HEADER_SET_STATUS,(void*)(intptr_t)200)==SUCCESS,"initial status");
            SG(sapi_headers).send_default_content_type=1;
            out->body_len=0;script_capture=out;
            ok=zend_eval_string("require getenv('TENSEI_DISPATCH_SCRIPT')",&retval,"global script dispatch")==SUCCESS&&!EG(exception)&&Z_TYPE(retval)==IS_TRUE;
            if(ok){
                script_response(&retval,out);
                CHECK(php_output_get_level()==0&&!EG(exception),"script output finalized");
            }
            script_capture=NULL;
            CHECK(zend_hash_str_del(&EG(symbol_table),"tensei_script_input",sizeof("tensei_script_input")-1)==SUCCESS,"remove script input");
            SG(headers_sent)=1;SG(request_info).no_headers=1;
        }else{
            ok=call_user_function(EG(function_table),NULL,callable,&retval,4,params)==SUCCESS&&!EG(exception)&&Z_TYPE(retval)==IS_ARRAY;
        }
    }zend_catch{script_capture=NULL;ok=0;}zend_end_try();''')
p.write_text(s)
