# Deployment Information

## Public URL
https://agent-production-562b83a1.up.railway.app

## Platform
Railway (`06-lab-complete/railway.toml`, multi-stage `Dockerfile` + managed Railway Redis add-on)

## Test Commands

### Health Check
```bash
curl https://agent-production-562b83a1.up.railway.app/health
# {"status":"ok","environment":"production"}
```

### Readiness Check
```bash
curl https://agent-production-562b83a1.up.railway.app/ready
# {"status":"ready"}
```

### API Test (no key -> 401)
```bash
curl -sS -o /dev/null -w '%{http_code}\n' -X POST https://agent-production-562b83a1.up.railway.app/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "Hello"}'
# 401
```

### API Test (with authentication)
```bash
curl -X POST https://agent-production-562b83a1.up.railway.app/ask \
  -H "X-API-Key: YOUR_KEY" \
  -H "Content-Type: application/json" \
  -d '{"user_id": "k5-test", "question": "Hello"}'
# 200: {"question":"Hello","answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé.","usage":{"input_tokens":1,"output_tokens":16,"cost_usd":9.75e-06}}
```

## Environment Variables Set
- `PORT=8000`
- `ENVIRONMENT=production`
- `LOG_LEVEL=INFO`
- `AGENT_API_KEY` (đã cấu hình bí mật trên Railway, không lưu vào repo)
- `REDIS_URL=${{Redis.REDIS_URL}}` (nối tới service Redis trên Railway)
- `RATE_LIMIT_PER_MINUTE=10`
- `DAILY_BUDGET_USD=10.0`
- `MONTHLY_BUDGET_USD=10.0`

## Screenshots
- [Deployment dashboard](screenshots/dashboard.png)
- [Service running](screenshots/running.png)
- [Test results](screenshots/test.png)
