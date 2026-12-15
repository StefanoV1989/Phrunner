#!/usr/bin/env python3
"""Fixed32 negative boundary gate: unsafe mutations must recycle only their owner."""
import http.client,json,os,pathlib,signal,socket,subprocess,sys,tempfile,time
binary=str(pathlib.Path(sys.argv[1]).resolve())
fixture=pathlib.Path(__file__).with_name("boundary-fixture.php").read_text()
with tempfile.TemporaryDirectory(prefix="isekai-boundary-") as td:
    root=pathlib.Path(td)
    app=root/"app";(app/"public").mkdir(parents=True)
    (app/"public/index.php").write_text(fixture)
    (app/".phrunner-generation").write_text("one")
    (root/"php.ini").write_text("max_execution_time=0\nmax_input_time=-1\nopcache.enable=0\nopcache.enable_cli=0\nvariables_order=GPCS\nsession.use_only_cookies=1\nsession.use_trans_sid=0\nsession.auto_start=0\ndisplay_errors=0\nlog_errors=1\n")
    with socket.socket() as s:
        s.bind(("127.0.0.1",0));port=s.getsockname()[1]
    cfg=root/"server.toml"
    cfg.write_text(f'[server]\nlisten="127.0.0.1:{port}"\nphp_threads=1\nmax_inflight=32\n[application]\nroot={json.dumps(str(app))}\n[php]\nini={json.dumps(str(root/"php.ini"))}\npersistent=true\n')
    env=dict(os.environ,SAKER_EXPERIMENTAL_FIXED32="1",USE_ZEND_ALLOC="1",PHP_INI_SCAN_DIR="")
    subprocess.run([binary,"--check-config",str(cfg)],env=env,check=True,timeout=15)
    log=root/"server.log"
    with log.open("w+") as out:
        p=subprocess.Popen([binary,"--config",str(cfg)],env=env,stdout=out,stderr=subprocess.STDOUT)
        def call(mode="none"):
            c=http.client.HTTPConnection("127.0.0.1",port,timeout=10)
            try:
                c.request("GET","/probe?mutate="+mode)
                r=c.getresponse();body=r.read()
                assert r.status==200,(mode,r.status,body,log.read_text())
                v=json.loads(body);assert v["mode"]==mode,v
                return v["boot"]
            finally:c.close()
        def wave():return [call() for _ in range(32)]
        try:
            deadline=time.monotonic()+30
            while "PHrunner listening on" not in log.read_text():
                assert p.poll() is None and time.monotonic()<deadline,log.read_text()
                time.sleep(.02)
            first=wave()
            assert len(set(first))==32,first
            assert wave()==first,"unchanged metadata/WeakMap must remain reusable"
            modes=["reflection","weakmap-value","weakmap-insert","handler"]
            for i,mode in enumerate(modes):
                assert call(mode)==first[i],(i,mode,log.read_text())
            assert [call() for _ in range(28)]==first[4:],"unexpected sibling rotation"
            after=wave()
            assert after[4:]==first[4:] and not set(after[:4])&set(first),after
            assert len(set(after))==32 and wave()==after,"recovered world must remain reusable"
            p.send_signal(signal.SIGTERM)
            assert p.wait(timeout=20)==0,log.read_text()
            data=log.read_text()
            assert data.count("ISEKAI_WARM_SLOT_BOOT slot=")==36,data
            assert data.count("SAKER_NATIVE_RECYCLE stage=")==4,data
            assert "SAKER_NATIVE_REFLECTION_METADATA_CHANGED" in data,data
            assert data.count("SAKER_NATIVE_WEAKMAP_CHANGED")>=2,data
            assert "SAKER_NATIVE_RUNTIME_UNRESTORABLE reason=error-handler" in data,data
            print(data,end="")
            print("ISEKAI_BOUNDARY_GATE_OK worlds=32 isolated_recycles=4 untouched_siblings=28")
        finally:
            if p.poll() is None:p.kill();p.wait()
            if p.returncode!=0:print(log.read_text())
