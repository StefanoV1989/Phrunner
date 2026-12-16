-- Validate every timed response; wrk callbacks execute inside each load thread.
local workers = {}
local expected
local method
local seq,normal,heavy
function setup(thread)
  table.insert(workers, thread)
end
function init(args)
  method = args[1]
  expected = args[2]
  bad = 0
  checked = 0
  wrk.method = method
  seq = 0
  normal = wrk.format('GET','/probe?bench=1')
  local h = {}
  for k,v in pairs(wrk.headers) do h[k]=v end
  h['Content-Type']='application/x-www-form-urlencoded'
  h['Cookie']='holdout=neutral%20value; extra=second'
  h['X-Holdout']='mixed-form'
  local form = {}
  for i=1,128 do form[i]='nested%5B'..i..'%5D='..string.rep('x',96) end
  heavy=wrk.format('POST','/probe?bench=1&holdout=%E6%9D%B1%E4%BA%AC&x=1&x=2',h,table.concat(form,'&'))
end
function request()
  seq=seq+1
  if seq%32==0 then return heavy end
  return normal
end
function response(status, headers, body)
  checked = checked + 1
  if status ~= 200 or body ~= expected then bad = bad + 1 end
end
function done(summary, latency, requests)
  local errors, validated = 0, 0
  for _, t in ipairs(workers) do
    errors = errors + (t:get("bad") or 0)
    validated = validated + (t:get("checked") or 0)
  end
  io.write(string.format("BENCH_METRIC requests=%d checked=%d bad=%d duration_us=%d p50_us=%.0f p95_us=%.0f p99_us=%.0f\n",summary.requests,validated,errors,summary.duration,latency:percentile(50),latency:percentile(95),latency:percentile(99)))
end
