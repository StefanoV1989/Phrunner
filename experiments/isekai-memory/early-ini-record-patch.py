#!/usr/bin/env python3
"""Generic early seal INI record diagnostic. Explicit allowlist; no extension
callbacks are replayed and arbitrary external effects remain unqualified."""
import pathlib,sys
p=pathlib.Path(sys.argv[1]);s=p.read_text()
old='typedef struct {\n    unsigned char *base,*track_base;'
assert s.count(old)==1
s=s.replace(old,'''typedef struct {zend_ini_entry *address;zend_ini_entry image;} ini_record;
typedef struct {
    unsigned char *base,*track_base;
    ini_record *ini_records;
    size_t ini_count;''')
old='    a->precision_image=*a->precision_entry;'
assert s.count(old)==1
s=s.replace(old,old+'''
    a->ini_count=zend_hash_num_elements(EG(ini_directives));
    CHECK(a->ini_count>0&&a->ini_count<=4096,"bounded INI inventory");
    a->ini_records=calloc(a->ini_count,sizeof(ini_record));
    CHECK(a->ini_records,"INI inventory allocation");
    size_t index=0;zend_ini_entry *entry;
    ZEND_HASH_FOREACH_PTR(EG(ini_directives),entry){
        CHECK(index<a->ini_count&&entry&&entry->name,"INI capture entry");
        if(entry->modified&&entry->value&&entry->value!=entry->orig_value){
            zend_string *v=entry->value;
            CHECK(ZSTR_IS_INTERNED(v)||((uintptr_t)v>=(uintptr_t)a->base&&(uintptr_t)v<(uintptr_t)a->base+a->baseline),"modified INI baseline ownership");
        }
        a->ini_records[index++]=(ini_record){entry,*entry};
    }ZEND_HASH_FOREACH_END();
    CHECK(index==a->ini_count,"INI capture count");
''')
old='    *a->precision_entry=a->precision_image;'
assert s.count(old)==1
s=s.replace(old,'''    CHECK(zend_hash_num_elements(EG(ini_directives))==a->ini_count,"INI registry count changed");
    for(size_t i=0;i<a->ini_count;i++){
        ini_record *r=&a->ini_records[i];
        zend_ini_entry *e=zend_hash_find_ptr(EG(ini_directives),r->image.name);
        CHECK(e==r->address,"INI registry identity changed");
        if(e->value==r->image.value&&e->orig_value==r->image.orig_value&&
           e->modified==r->image.modified&&e->modifiable==r->image.modifiable&&e->orig_modifiable==r->image.orig_modifiable)continue;
        const char *name=ZSTR_VAL(r->image.name);
        bool supported=!strcmp(name,"precision")||!strcmp(name,"error_reporting")||!strcmp(name,"display_errors")||!strcmp(name,"log_errors");
        if(!supported)fprintf(stderr,"TENSEI_INI_UNSUPPORTED name=%s\\n",name);
        CHECK(supported,"unsupported external INI mutation");
        CHECK(e->name==r->image.name&&e->def==r->image.def&&e->on_modify==r->image.on_modify&&
              e->mh_arg1==r->image.mh_arg1&&e->mh_arg2==r->image.mh_arg2&&e->mh_arg3==r->image.mh_arg3,"INI metadata identity");
        if(a->restore_seq<=8)fprintf(stderr,"TENSEI_INI_RESTORE name=%s\\n",name);
        // These scalar settings store their effect in restored TSRM/arena
        // state. Restore the external record before discarding request pages.
        *e=r->image;
    }
    *a->precision_entry=a->precision_image;''')
old='free(a->mm_sealed);free(a->mm_touched);'
assert s.count(old)==1
s=s.replace(old,'free(a->ini_records);'+old)
p.write_text(s)
