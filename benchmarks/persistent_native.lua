-- Validate every response, not merely HTTP throughput.
local workers = {}
local expected = assert(os.getenv("SAKER_EXPECTED_BODY"))
bad = 0
function setup(thread)
  workers[#workers+1] = thread
end
function response(status, headers, body)
  if status ~= 200 or body ~= expected then bad = bad + 1 end
end
function done(summary, latency, requests)
  local errors = 0
  for _, thread in ipairs(workers) do errors = errors + thread:get("bad") end
  io.write(string.format("SAKER_METRIC requests=%d bad=%d p50_us=%.0f p95_us=%.0f p99_us=%.0f duration_us=%.0f\n",
    summary.requests, errors, latency:percentile(50), latency:percentile(95), latency:percentile(99), summary.duration))
end
