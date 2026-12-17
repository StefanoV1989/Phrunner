#!/usr/bin/env python3
"""Matched stock-theme CI-only Isekai realpath test, preserving all snapshot gates."""
from pathlib import Path
import json,os,re,statistics,hashlib,http.client
from contextlib import closing
from wordpress_classic_hosting import comparable_html
from run_wordpress_comparison import Driver, Workload, budget, checked, prove, HOST, MEM, DB
from wordpress_metrics import run_http_sample

def main():
    assert os.environ.get("GITHUB_ACTIONS")=="true" and os.getuid()!=0
    base=Path(os.environ["TENSEKAI_CI_OWNER_TEST_OUTPUT"]).resolve(strict=True)
    app=Path(os.environ["TENSEKAI_CI_MANAGED_WORDPRESS"]).resolve(strict=True)
    php=Path(os.environ["TENSEKAI_WP_BENCH_PHP"]).resolve(strict=True)
    binary=Path(os.environ["TENSEKAI_WP_BENCH_TEST_BINARY"]).resolve(strict=True)
    allowed=sorted(os.sched_getaffinity(0))
    assert len(allowed)>=4
    cpus=allowed[:4];clients=allowed[4:] or cpus
    checked("docker","update","--cpuset-cpus",",".join(map(str,cpus)),"--memory",str(MEM),"--memory-swap",str(MEM),DB)
    driver=Driver(base,app,php,binary,cpus,clients)
    cases=[Workload("home","/","TensekaiFixture"),Workload("search","/?s=TensekaiFixture","TensekaiFixture")]
    dest=base/"isekai-hosting-next";dest.mkdir()
    labels=("classic-4M","isekai-0","isekai-4M")
    data={"scope":"Stock WordPress default theme; private independently attested K128 owners; full tracked verification; realpath cache never survives a request","samples":[],"evidence":{}}
    def save():(dest/"comparison.json").write_text(json.dumps(data,indent=2))
    expected={}
    for repeat,order in enumerate((labels,labels[::-1])):
        for label in order:
            mode="classic" if label=="classic-4M" else "isekai"
            out=dest/f"{repeat}-{label}";out.mkdir()
            with driver.native(mode,out,hosting_next=True,realpath=label=="isekai-4M") as (group,manifest):
                data["evidence"][out.name]=manifest|{"budget":budget(group,cpus)}
                for case in cases:
                    def qualify():
                        with closing(http.client.HTTPConnection("127.0.0.1",18080,timeout=30)) as conn:
                            conn.request("GET",case.path,headers={"Connection":"close"})
                            r=conn.getresponse();body=r.read(262145)
                            route="isekai" if r.getheader("X-Tensekai-Boot") is not None else "classic"
                            assert r.status==200 and route==mode and len(body)<=262144 and b"TensekaiFixture" in body,(label,case.name,r.status,route,len(body))
                            assert r.getheader("Content-Type","").lower().startswith("text/html")
                            assert r.getheader("X-Tensekai-Bench-Accel")=="1:1:5",r.getheaders()
                            digest=hashlib.sha256(comparable_html(body)).hexdigest()
                            (out/f"{case.name}.html").write_bytes(body)
                            assert expected.setdefault(case.name,digest)==digest,(label,case.name,"stock theme response parity")
                    qualify()
                    for c in (1,64):
                        params=dict(url="http://"+HOST+case.path,host=HOST,marker=case.marker,status=case.status,
                                    clients=c,load_cpus=",".join(map(str,clients)),runtime_groups=(group,),db_group=driver.db_group,expected_route=mode)
                        run_http_sample(**dict(params,clients=1),seconds=3,raw_log=out/f"{case.name}-c{c}-warm.txt")
                        row=run_http_sample(**params,seconds=6,raw_log=out/f"{case.name}-c{c}.txt")
                        qualify()
                        data["samples"].append(dict(repeat=repeat,mode=label,load=case.name,concurrency=c,**row))
                        save()
            if mode=="isekai":
                log=(out/"wordpress-bench-owner.log").read_text()
                drained=re.findall(r"TENSEI_HTTP_OWNER_DRAINED requests=(\d+) dispatch_mean_us=([\d.]+) reset_mean_us=([\d.]+)",log)
                scan=re.findall(r"TENSEI_TRACKED_PROFILE mode=tracked-verified scans=(\d+) checks=(\d+)",log)
                assert len(drained)==len(scan)==4 and all(int(a)==int(b)>0 for a,b in scan),(drained,scan)
                cache=re.findall(r"TENSEI_WP_REALPATH_CLEANED owner=(\d+) requests=(\d+) nonempty=(\d+) peak=(\d+)",log)
                if label=="isekai-4M":
                    assert len(cache)==4 and {int(x[0]) for x in cache}==set(range(4)),cache
                    assert all(int(n)>0 and 0<int(active)<=int(n) and int(peak)>0 for _,n,active,peak in cache),cache
                    assert sorted(int(x[1]) for x in cache)==sorted(int(x[0]) for x in drained)
                else:assert not cache,cache
                data["evidence"][out.name].update(drained=drained,scan=scan,cache=cache)
                print("HOSTING_ISEKAI_OWNER",label,json.dumps(dict(drained=drained,scan=scan,cache=cache)),flush=True)
                save()
    assert len(data["samples"])==len(labels)*2*len(cases)*2
    for label in labels:
        for case in cases:
            for c in (1,64):
                rows=[r for r in data["samples"] if (r["mode"],r["load"],r["concurrency"])==(label,case.name,c)]
                assert len(rows)==2
                print(f"HOSTING_ISEKAI {label} {case.name} C{c} rps={statistics.median(r['rps'] for r in rows):.2f}",flush=True)
    print("TENSEKAI_WP_ISEKAI_HOSTING_NEXT_QUALIFIED",flush=True)
if __name__=="__main__":main()
