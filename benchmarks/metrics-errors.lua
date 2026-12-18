-- Failure-only diagnostic. Never used for measured RPS.
wrk.method = os.getenv('PHRUNNER_WRK_METHOD') or 'GET'
local threads = {}
local reasons = {
  ["PHP admission limit reached"]="admission",
  ["PHP queue full"]="queue",
  ["PHP worker stopped"]="worker_stopped",
  ["PHP request timed out"]="request_timeout",
  ["PHP code cache refresh unavailable"]="refresh",
  ["Deployment refresh pending"]="deployment",
  ['{"ok":false}']="application"
}
function setup(thread)
  table.insert(threads, thread)
end
function response(status, headers, body)
  local key = "status_" .. status
  _G[key] = (_G[key] or 0) + 1
  if status >= 400 then
    local reason = reasons[(body or ""):gsub("%s+$","")] or "other"
    local name = "reason_" .. reason
    _G[name] = (_G[name] or 0) + 1
  end
end
function done(summary, latency, requests)
  local function total(key)
    local n = 0
    for _, thread in ipairs(threads) do
      n = n + (thread:get(key) or 0)
    end
    return n
  end
  for code=100,599 do
    local n=total("status_"..code)
    if n>0 then io.write(string.format("HTTP_DIAGNOSTIC status=%d count=%d\n",code,n)) end
  end
  for _,name in ipairs({"admission","queue","worker_stopped","request_timeout","refresh","deployment","application","other"}) do
    local n=total("reason_"..name)
    if n>0 then io.write(string.format("HTTP_DIAGNOSTIC reason=%s count=%d\n",name,n)) end
  end
end
