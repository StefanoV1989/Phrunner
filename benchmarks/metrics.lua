wrk.method = os.getenv('PHRUNNER_WRK_METHOD') or 'GET'
done = function(summary, latency, requests)
  io.write(string.format("METRIC requests=%d p50_us=%.0f p95_us=%.0f p99_us=%.0f\n", summary.requests, latency:percentile(50.0), latency:percentile(95.0), latency:percentile(99.0)))
end
