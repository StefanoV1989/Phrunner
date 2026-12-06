-- Same load generator in both arms. Response validation and observed hits.
local threads={}
local case=os.getenv("SAKER_BENCH_CASE")
local nonce=os.getenv("SAKER_BENCH_NONCE") or ""
local id=0
function setup(thread)
  id=id+1
  thread:set("worker_id",id)
  threads[#threads+1]=thread
end
function init(args)
  total=0; hits=0; bad=0; sequence=0
end
function request()
  sequence=sequence+1
  local path="/bench/search"
  local headers={}
  if case=="cheap" then path="/bench/cheap"
  elseif case=="auth" then headers["Authorization"]="Bearer benchmark-fixture"
  elseif case=="mixed" and sequence%10==0 then headers["Authorization"]="Bearer benchmark-fixture"
  elseif case=="unique" then path=path.."?key="..nonce.."-"..worker_id.."-"..sequence
  elseif case=="nocache" then path="/bench/excluded?key="..nonce.."-"..worker_id.."-"..sequence
  end
  return wrk.format("GET",path,headers)
end
function response(status,headers,body)
  total=total+1
  if headers["Age"] or headers["age"] then hits=hits+1 end
  if status~=200 or not string.find(body,'"ok":true',1,true) then bad=bad+1 end
end
function done(summary,latency,requests)
  local n,h,b=0,0,0
  for _,thread in ipairs(threads) do
    n=n+thread:get("total");h=h+thread:get("hits");b=b+thread:get("bad")
  end
  io.write(string.format("CACHE_METRIC requests=%d observed=%d hits=%d bad=%d p50_us=%.3f p95_us=%.3f p99_us=%.3f\n",summary.requests,n,h,b,latency:percentile(50),latency:percentile(95),latency:percentile(99)))
end
