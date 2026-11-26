# Day 14 Lab — Mission Answers

> **Trạng thái hiện tại:** Đã hoàn tất 100% và kiểm chứng thực tế toàn bộ **Part 1, Part 2 (Docker), Part 3 (Deploy `06-lab-complete/` lên Railway tại `https://agent-production-562b83a1.up.railway.app`), Part 4, Part 5 (`--scale agent=3` + Redis), Part 6 (`PASS 12/12`)** và **Part 7** (`reports/`, `benchmark-results/`, `screenshots/`, [DEPLOYMENT.md](DEPLOYMENT.md), [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md)).

---

## Part 1: Localhost vs Production

### Exercise 1.1: Anti-patterns tìm được trong `01-localhost-vs-production/develop/app.py`

1. **Hardcode secrets trong mã nguồn (dòng 17–18):** Khai báo trực tiếp `OPENAI_API_KEY = "sk-hardcoded-fake-key-never-do-this"` và `DATABASE_URL = "postgresql://admin:password123@localhost:5432/mydb"`. Nếu push lên GitHub public, secret bị lộ ngay lập tức.
2. **Không quản lý cấu hình qua biến môi trường (dòng 21–22, 52):** Các cấu hình `DEBUG = True`, `MAX_TOKENS = 500`, `port=8000` bị gán cứng trong code; không thể đổi giữa dev/staging/production mà không sửa code.
3. **Dùng `print()` thay cho structured logging và làm lộ secret ra log (dòng 33–38):** Đặc biệt dòng 34 (`print(f"[DEBUG] Using key: {OPENAI_API_KEY}")`) in thẳng API key ra stdout; log text thuần cũng khó lọc/parse bằng hệ thống tập trung.
4. **Thiếu health check endpoints (dòng 42–43):** Không có `GET /health` hay `GET /ready`, nên cloud platform hoặc load balancer không biết container còn sống hay sẵn sàng nhận traffic để tự restart/ngừng route.
5. **Chạy chế độ dev trong production & binding `localhost` (dòng 51–53):** `host="localhost"` chỉ lắng nghe loopback bên trong container (từ ngoài container không gọi vào được), `reload=True` gây tốn tài nguyên/không an toàn ở production, và không xử lý graceful shutdown (`SIGTERM` / `lifespan`).

**Đối chiếu với `01-localhost-vs-production/production/app.py` & `config.py`:**
- Secret và cấu hình đã chuyển sang `os.getenv(...)` trong `config.py` (kèm `validate()` fail-fast khi thiếu `AGENT_API_KEY` ở `production`).
- Đã có `GET /health` (dòng 135), `GET /ready` (dòng 152), `lifespan` quản lý startup/shutdown (dòng 39), `signal.signal(signal.SIGTERM, handle_sigterm)` (dòng 189), log JSON (dòng 28–31, 111–122) và bind `host=settings.host` (`0.0.0.0`).

### Exercise 1.2: Kết quả chạy thử thực tế

- **Bản `develop` (`01-localhost-vs-production/develop/`):**
```text
POST /ask?question=Hello -> HTTP 200
{"answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}
```

- **Bản `production` (`01-localhost-vs-production/production/`):**
```text
GET /health -> HTTP 200
{"status":"ok","uptime_seconds":0.6,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T12:58:48.507976+00:00"}

GET /ready -> HTTP 200
{"ready":true}

POST /ask -> HTTP 200
{"question":"Hello","answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận.","model":"gpt-4o-mini"}
```

### Exercise 1.3: Bảng so sánh `develop` vs `production`

| Feature | Develop (`01-localhost-vs-production/develop`) | Production (`01-localhost-vs-production/production`) | Tại sao quan trọng? |
| --- | --- | --- | --- |
| **Config & Secrets** | Hardcode `OPENAI_API_KEY`, `DATABASE_URL`, `port=8000` trong code | Đọc từ biến môi trường (`os.getenv` trong `config.py`), có `validate()` | Thay đổi cấu hình giữa dev/staging/prod không cần sửa code; tránh lộ secret lên Git. |
| **Health & Readiness** | Không có `/health`, `/ready` | Có `GET /health` (liveness) và `GET /ready` (readiness, trả 503 khi chưa sẵn sàng) | Platform biết khi nào cần restart container (`/health`) và load balancer biết khi nào ngừng/bật route traffic (`/ready`). |
| **Logging** | `print("[DEBUG] ...")`, in cả `OPENAI_API_KEY` | Structured JSON logging qua `logging`, không log secret | Dễ parse, tìm kiếm, tạo alert trên log aggregator (Loki/Datadog) và không lộ thông tin nhạy cảm. |
| **Network Binding & Mode** | `host="localhost"`, `port=8000`, `reload=True` | `host="0.0.0.0"`, `port=os.getenv("PORT")`, `reload=settings.debug` | `0.0.0.0` mới nhận được kết nối từ bên ngoài container; `PORT` động theo nền tảng cloud; tắt auto-reload ở prod. |
| **Shutdown** | Tắt đột ngột | Có `lifespan` và `signal.SIGTERM` handler | Hoàn thành các request đang xử lý (in-flight) và đóng connection trước khi thoát, tránh lỗi giữa chừng cho user. |

---

## Part 2: Docker

### Exercise 2.1: Phân tích `02-docker/develop/Dockerfile`

1. **Base image:** `python:3.11` (bản đầy đủ gồm Debian + toàn bộ build tools, dung lượng lớn ~1 GB).
2. **Working directory:** `/app` (`WORKDIR /app`).
3. **Tại sao `COPY 02-docker/develop/requirements.txt .` và `RUN pip install` đứng trước `COPY 02-docker/develop/app.py .`?**  
   Để tận dụng **Docker layer cache**. `requirements.txt` ít thay đổi hơn code ứng dụng; khi bạn chỉ sửa `app.py`, Docker tái sử dụng lại layer `pip install` đã cache thay vì tải và cài lại toàn bộ dependencies từ đầu.
4. **Khác nhau giữa `CMD` và `ENTRYPOINT`:**  
   - `CMD` cung cấp lệnh/tham số mặc định khi chạy container và dễ dàng bị ghi đè khi truyền lệnh mới lúc `docker run <image> <command>`.  
   - `ENTRYPOINT` cố định chương trình thực thi chính của container; các tham số truyền thêm ở `docker run` sẽ được nối vào sau `ENTRYPOINT` (thường kết hợp `ENTRYPOINT` cho binary chính và `CMD` cho cờ mặc định).

### Exercise 2.2 & 2.3: Build, chạy và so sánh Multi-stage (`02-docker/production/Dockerfile`)

- **Cơ chế Multi-stage trong `02-docker/production/Dockerfile`:**
  - **Stage 1 (`builder`):** Dùng `python:3.11-slim`, cài `gcc` và `libpq-dev` để compile các thư viện cần build native rồi `pip install --no-cache-dir --user -r requirements.txt` vào `/root/.local`.
  - **Stage 2 (`runtime`):** Bắt đầu từ image sạch `python:3.11-slim`, tạo non-root user `appuser`, chỉ `COPY --from=builder /root/.local /home/appuser/.local` và copy source code (`main.py`, `utils/mock_llm.py`), không mang theo `gcc`, `libpq-dev` hay cache của `apt`/`pip`. Bổ sung `HEALTHCHECK` và `USER appuser`.
- **Số đo thực tế (`docker images`):**
  - Develop (`my-agent:develop`): **1.67 GB** (`1670 MB`) — dùng base `python:3.11` full.
  - Production (`my-agent:advanced`): **240 MB** — dùng `python:3.11-slim` + multi-stage build.
  - Chênh lệch: **giảm ~85.6%** (`1670 MB → 240 MB`).
  - Kết quả test container `my-agent:develop`:
```text
GET /health -> HTTP 200: {"status":"ok","uptime_seconds":0.3,"container":true}
POST /ask?question=What%20is%20Docker%3F -> HTTP 200: {"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}
```

### Exercise 2.4: Docker Compose stack (`02-docker/production/docker-compose.yml`)

- **Kiến trúc hệ thống (4 services trên bridge network `internal`):**
```text
Client ──▶ Nginx (:80, :443) ──▶ Agent (:8000, internal, depends_on: redis & qdrant healthy)
                                      ├──▶ Redis (:6379, redis:7-alpine, volume redis_data)
                                      └──▶ Qdrant (:6333, qdrant/qdrant:v1.9.0, volume qdrant_data)
```
- **Giao tiếp:** Chỉ `nginx` mở port `80`/`443` ra host; `agent`, `redis`, `qdrant` chỉ giao tiếp qua mạng nội bộ `internal` theo tên service (`REDIS_URL=redis://redis:6379/0`, `QDRANT_URL=http://qdrant:6333`).
- **Kết quả test qua Nginx (`docker compose up -d --build`):**
```text
GET http://127.0.0.1/health -> HTTP 200: {"status":"ok","uptime_seconds":0.8,"version":"2.0.0","timestamp":"2026-11-26T13:20:29.807760"}
POST http://127.0.0.1/ask -> HTTP 200: {"answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic."}
```

---

## Part 3: Cloud Deployment

### Exercise 3.1 / 3.2: Deploy Agent Part 6 (`06-lab-complete/`) lên Cloud

- **Nền tảng chính đã chọn:** **Railway** (deploy thư mục `06-lab-complete/` dùng `railway.toml` + `Dockerfile` + managed service `Redis`, `REDIS_URL=${{Redis.REDIS_URL}}`, `AGENT_API_KEY` đặt qua biến môi trường trên Railway, không ghi key thật vào code/repo).
- **Public URL:** https://agent-production-562b83a1.up.railway.app (chi tiết trong [DEPLOYMENT.md](DEPLOYMENT.md)).
- **Kết quả 4 lệnh tự kiểm CP6 (chạy thật trên Railway):**
```text
GET  /health                     -> HTTP 200: {"status":"ok","environment":"production"}
GET  /ready                      -> HTTP 200: {"status":"ready"}
POST /ask (không X-API-Key)      -> HTTP 401: {"detail":"Invalid or missing API key. Provide header: X-API-Key"}
POST /ask (có X-API-Key hợp lệ)  -> HTTP 200: {"question":"Hello","answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé.","usage":{"input_tokens":1,"output_tokens":16,"cost_usd":9.75e-06}}
```
- **Ảnh chụp (`screenshots/`):** `dashboard.png`, `running.png`, `test.png`.

### So sánh `railway.toml` vs `render.yaml` (của `06-lab-complete/`)

| Tiêu chí | `railway.toml` | `render.yaml` |
| --- | --- | --- |
| **Định dạng & phạm vi** | TOML ngắn gọn, chủ yếu cấu hình build & deploy cho **1 service** (`[build]`, `[deploy]`). | YAML dạng Infrastructure as Code (Blueprint), khai báo được **cả stack nhiều service** (`web` + `keyvalue`/Redis) trong một file. |
| **Build & Runtime** | `builder = "DOCKERFILE"`, `dockerfilePath = "Dockerfile"`. | `type: web`, `runtime: docker`, `dockerfilePath: ./Dockerfile`, `dockerContext: .`, kèm `region`, `plan: free`. |
| **Health check & Restart** | `healthcheckPath = "/health"`, `healthcheckTimeout = 30`, `restartPolicyType = "ON_FAILURE"`. | `healthCheckPath: /health`, `autoDeploy: true`. |
| **Quản lý Secret & Redis** | Đặt biến môi trường và nối `REDIS_URL` qua Railway Dashboard hoặc `railway variables set` (không khai báo Redis add-on trong `railway.toml`). | Khai báo trực tiếp `envVars` ngay trong YAML: `AGENT_API_KEY` dùng `generateValue: true` (hoặc `sync: false`) và `REDIS_URL` liên kết qua `fromService` tới service `agent-redis`. |

### Exercise 3.3: Phân tích CI/CD Pipeline Cloud Run (`03-cloud-deployment/production-cloud-run/`)

Đọc [cloudbuild.yaml](03-cloud-deployment/production-cloud-run/cloudbuild.yaml) và [service.yaml](03-cloud-deployment/production-cloud-run/service.yaml), pipeline CI/CD tự động chạy khi push lên nhánh `main` gồm 4 bước tuần tự:
1. **`test`:** Dùng image `python:3.11-slim` cài `requirements.txt`, `pytest` và chạy `pytest tests/` để chặn build nếu test fail.
2. **`build`:** Dùng `gcr.io/cloud-builders/docker` build image gắn 2 tag (`$COMMIT_SHA` và `latest`), tận dụng `--cache-from` từ image `latest`.
3. **`push`:** Đẩy image với tất cả tag lên Google Container Registry (`gcr.io/$PROJECT_ID/ai-agent`).
4. **`deploy`:** Gọi `gcloud run deploy` triển khai image `$COMMIT_SHA` lên Cloud Run region `asia-southeast1` (`--min-instances=1`, `--max-instances=10`, `--memory=512Mi`, inject secret từ Secret Manager). File `service.yaml` mô tả chuẩn Knative Service (concurrency `80` req/instance, `livenessProbe` ở `/health`, `startupProbe` ở `/ready`).

---

## Part 4: API Security

### Exercise 4.1: API Key Authentication (`04-api-gateway/develop/app.py`)

- **Nơi kiểm tra key:** Hàm `verify_api_key` dùng `APIKeyHeader(name="X-API-Key", auto_error=False)` và inject qua `Depends(verify_api_key)` ở `POST /ask`.
- **Nếu thiếu hoặc sai key:** Trong bản `04-api-gateway/develop/app.py`, thiếu key trả `401 Unauthorized`, sai key trả `403 Forbidden`. (Ở bản Part 6 `06-lab-complete/`, cả thiếu và sai key đều trả `401`).
- **Cách rotate key:** Không hardcode key; lưu trong biến môi trường (`AGENT_API_KEY`). Khi rotate, hỗ trợ tạm thời danh sách key hợp lệ (key cũ + key mới) hoặc cấp key mới cho client trước rồi gỡ key cũ và restart/reload cấu hình.
- **Kết quả chạy thử thực tế (`AGENT_API_KEY=secret-key-123`):**
```text
# Không có key:
POST /ask -> HTTP 401
{"detail":"Missing API key. Include header: X-API-Key: <your-key>"}

# Có key hợp lệ:
POST /ask (Header X-API-Key: secret-key-123) -> HTTP 200
{"question":"Hello","answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé."}
```

### Exercise 4.2 & 4.3: JWT Authentication & Rate Limiting (`04-api-gateway/production/`)

- **Phân tích `rate_limiter.py`:**
  - **Thuật toán:** **Sliding Window Counter** (dùng `collections.deque` lưu timestamp của từng request theo `user_id` và xóa các timestamp cũ hơn `now - window_seconds`).
  - **Giới hạn:** `rate_limiter_user` = `10` requests / `60` giây (tài khoản `student` / role `user`); `rate_limiter_admin` = `100` requests / `60` giây (tài khoản `teacher` / role `admin`).
  - **Bypass / nới limit cho admin:** Trong `app.py` (dòng 141), server kiểm tra `role = user["role"]` giải mã từ JWT; nếu `role == "admin"` thì chọn `rate_limiter_admin` (hoặc có thể bỏ qua bước gọi `limiter.check()` nếu muốn bypass hoàn toàn).
- **Kết quả chạy thử thực tế (`POST /auth/token` với `student/demo123`, sau đó gọi lặp `/ask`):**
```text
POST /auth/token -> HTTP 200 (đã lấy Bearer token, che token khi nộp bài: Authorization: Bearer <REDACTED>)

# Gọi /ask không có token:
POST /ask -> HTTP 401
{"detail":"Authentication required. Include: Authorization: Bearer <token>"}

# Vòng lặp 13 request liên tiếp với JWT của student (limit 10 req/phút):
Request  1 -> HTTP 200: {"question":"Test 1","answer":"...","usage":{"requests_remaining":9,...}}
Request  2 -> HTTP 200
...
Request 10 -> HTTP 200
Request 11 -> HTTP 429: {"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":59}}
Request 12 -> HTTP 429: {"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":59}}
Request 13 -> HTTP 429: {"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":59}}
```

### Exercise 4.4: Cách làm Cost Guard

- **Tại sao cần cả Rate Limit và Cost Guard:** Rate limit kiểm soát **tốc độ** (request/phút) để chống spam/DDoS, nhưng một vài request hợp lệ có prompt/output rất dài vẫn có thể làm đội chi phí LLM. Cost guard kiểm soát **tổng tiền chi tiêu** (theo ngày/tháng).
- **Cách triển khai:**
  1. Định nghĩa đơn giá `PRICE_INPUT_PER_1K` và `PRICE_OUTPUT_PER_1K`.
  2. **Trước khi gọi LLM (`check_budget`):** Đọc tổng chi phí ngày/tháng hiện tại từ Redis (key theo ngày `YYYY-MM-DD` / tháng `YYYY-MM`). Nếu `spent >= DAILY_BUDGET_USD` (hoặc `MONTHLY_BUDGET_USD`), chặn ngay và trả **HTTP 402 Payment Required**.
  3. **Sau khi gọi LLM (`record_cost`):** Tính `cost = (input_tokens/1000)*price_in + (output_tokens/1000)*price_out`, dùng `INCRBYFLOAT` cộng dồn vào Redis và đặt `EXPIRE` (TTL 2 ngày cho daily key, 32 ngày cho monthly key) để tự reset sang chu kỳ mới và đồng bộ giữa nhiều worker/instance.

---

## Part 5: Scaling & Reliability

### Exercise 5.1 & 5.2: Health Check, Readiness & Graceful Shutdown (`05-scaling-reliability/develop/app.py`)

- **Liveness (`/health`) vs Readiness (`/ready`):**
  - `GET /health`: Trả lời câu hỏi *"process còn sống không?"*. Luôn trả `200` khi ứng dụng còn hoạt động (kể cả khi dependency như Redis bị gián đoạn), giúp tránh restart vòng lặp không cần thiết.
  - `GET /ready`: Trả lời câu hỏi *"instance đã sẵn sàng nhận traffic chưa?"*. Kiểm tra điều kiện khởi động xong và kết nối dependencies (Redis). Nếu lỗi hoặc đang shutdown (`_is_ready = False`), trả `503` để load balancer ngừng đẩy traffic mới tới instance này.
- **Graceful Shutdown:** Khi nhận `SIGTERM`, handler log sự kiện và chuyển về `uvicorn` chạy `lifespan` shutdown: đặt `_is_ready = False`, đợi `_in_flight_requests` về `0` (tối đa timeout cấu hình) rồi mới đóng connection và thoát với exit code `0`.
- **Kết quả chạy thử `05-scaling-reliability/develop/app.py`:**
```text
GET /health -> HTTP 200
{"status":"ok","uptime_seconds":0.5,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T13:00:01.007087+00:00","checks":{"memory":{"status":"ok","used_percent":89.9}}}

GET /ready -> HTTP 200
{"ready":true,"in_flight_requests":1}
```

### Exercise 5.3, 5.4 & 5.5: Stateless Design & Load Balancing (`05-scaling-reliability/production/`)

- **Vì sao state trong RAM bị hỏng khi scale nhiều instance:** Mỗi container có bộ nhớ RAM riêng. Nếu lưu `conversation_history` trong dict Python ở RAM, request 1 của user vào `agent-1` lưu ở RAM `agent-1`, request 2 được Nginx round-robin sang `agent-2` sẽ không thấy lịch sử hội thoại.
- **Giải pháp Stateless:** Toàn bộ session/history lưu tập trung trên **Redis** (`session:{session_id}` với TTL). Mọi instance đọc/ghi chung một Redis nên bất kỳ instance nào cũng phục vụ tiếp được cuộc hội thoại, kể cả khi một instance bị tắt giữa chừng.
- **Kết quả chạy `docker compose -p k5-day14-scaling up -d --build --scale agent=3` và `python test_stateless.py`:**
```text
============================================================
Stateless Scaling Demo
============================================================

Session ID: 8d61140a-8b68-458e-87d1-b98d4ea5ea3a

Request 1: [instance-d8cc23]
  Q: What is Docker?
  A: Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!...

Request 2: [instance-544374]
  Q: Why do we need containers?
  A: Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ O...

Request 3: [instance-a87ebc]
  Q: What is Kubernetes?
  A: Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé....

Request 4: [instance-d8cc23]
  Q: How does load balancing work?
  A: Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận....

Request 5: [instance-544374]
  Q: What is Redis used for?
  A: Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận....

------------------------------------------------------------
Total requests: 5
Instances used: {'instance-544374', 'instance-a87ebc', 'instance-d8cc23'}
✅ All requests served despite different instances!

--- Conversation History ---
Total messages: 10
  [user]: What is Docker?...
  [assistant]: Container là cách đóng gói app để chạy ở mọi nơi. Build once...
  [user]: Why do we need containers?...
  [assistant]: Đây là câu trả lời từ AI agent (mock). Trong production, đây...
  [user]: What is Kubernetes?...
  [assistant]: Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đ...
  [user]: How does load balancing work?...
  [assistant]: Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã đư...
  [user]: What is Redis used for?...
  [assistant]: Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã đư...

✅ Session history preserved across all instances via Redis!
```
**Giải thích kết quả:** Nginx phân phối tuần tự (round-robin) 5 request thuộc cùng `session_id` sang 3 instance khác nhau (`instance-d8cc23`, `instance-544374`, `instance-a87ebc`), nhưng cả 10 message (`5 user + 5 assistant`) vẫn được đọc/ghi nguyên vẹn vì session được lưu tập trung trong Redis thay vì RAM riêng của từng container.

---

## Part 6: Final Project — Kết quả `check_production_ready.py`

### Đã hoàn thiện toàn bộ mã nguồn trong `06-lab-complete/`
- `app/config.py`: Đọc cấu hình từ env (`PORT`, `ENVIRONMENT`, `LOG_LEVEL`, `AGENT_API_KEY`, `REDIS_URL`, `RATE_LIMIT_PER_MINUTE`, `DAILY_BUDGET_USD`, `MONTHLY_BUDGET_USD`).
- `app/redis_client.py`: Lazy Redis client + `redis_healthy()` (không ping lúc import để container vẫn khởi động được khi thiếu Redis) + `close_redis()`.
- `app/auth.py`: Kiểm tra `X-API-Key` bằng `secrets.compare_digest`, thiếu/sai trả `401`.
- `app/rate_limiter.py`: Sliding window 60s bằng Redis sorted set qua Lua script (`ZREMRANGEBYSCORE`, `ZCARD`, `ZADD`, `EXPIRE`), vượt ngưỡng trả `429` kèm `Retry-After`.
- `app/cost_guard.py`: Kiểm tra ngân sách ngày/tháng trước khi gọi LLM (`402`), cộng dồn chi phí vào Redis bằng `INCRBYFLOAT` + `EXPIRE`.
- `app/main.py`: `GET /health` (luôn 200), `GET /ready` (200 khi có Redis, 503 khi mất Redis), `POST /ask` (Auth → Rate limit → Cost guard → LLM → Record cost), `JsonFormatter` log JSON 1 dòng, exception handler không lộ stack trace, `lifespan` + `SIGTERM` handler nối chuỗi handler của uvicorn.
- `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `.env.example`, `railway.toml`, `render.yaml`: Multi-stage `python:3.11-slim`, user non-root `appuser`, `HEALTHCHECK`, kích thước image thực tế **63 MB** (`< 500 MB`), `docker stop` thoát êm với exit code `0` trong **1.1s**.

### Output `📋 Checklist Deliverable` (chạy đầy đủ với Docker, POSIX Linux & `--public-url https://agent-production-562b83a1.up.railway.app`)

```text
================================================================
  📋 Checklist Deliverable
     ✅ Dockerfile (multi-stage, < 500 MB)
     ✅ docker-compose.yml (agent + redis)
     ✅ .dockerignore
     ✅ Health check endpoint (GET /health)
     ✅ Readiness endpoint (GET /ready)
     ✅ API Key authentication
     ✅ Rate limiting
     ✅ Cost guard
     ✅ Config từ environment variables
     ✅ Structured logging
     ✅ Graceful shutdown
     ✅ Public URL ready (Railway / Render config)
----------------------------------------------------------------
  Result: 12/12 tiêu chí đạt · 44/44 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
================================================================
```

---

## AI Log

1. **Part 6 (`06-lab-complete/`):**
   - **Đã hỏi / nhờ AI:** Thiết kế và hoàn thiện các module TODO (`config.py`, `redis_client.py`, `auth.py`, `rate_limiter.py`, `cost_guard.py`, `main.py`, multi-stage `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `.env.example`, `railway.toml`, `render.yaml`).
   - **Đã nhận:** Mã nguồn Python/FastAPI/Redis (sliding window Lua script, JSON logger, lifespan + SIGTERM chaining) và cấu hình container/deploy.
   - **Tự sửa & tự kiểm tra:** Phát hiện lỗi `ValueError: signal only works in main thread` khi chạy ASGI trong `TestClient` → bổ sung kiểm tra `threading.current_thread() is threading.main_thread()` trước khi gọi `signal.signal`; chạy `check_production_ready.py --static-only` (28/28 pass), `--skip-docker` (36/37 pass, chỉ thiếu Redis) và viết unit test với Mock Redis xác nhận đúng mã 200/401/402/422/429/503 và persistence qua restart.
2. **Part 1, 3, 4, 5, 7:**
   - **Đã hỏi / nhờ AI:** Hỗ trợ chạy kiểm chứng local các server Part 1, Part 4, Part 5 (`develop/` & `production/`), Part 7 (`develop/` & `production/`), bổ sung metric `agent_question_length_chars`, bổ sung 2 entry `KNOWLEDGE_BASE` (`hpa`/`kubernetes` và `jwt`), viết `.github/workflows/eval.yml`, và triển khai `06-lab-complete/` lên Railway.
   - **Đã nhận & tự sửa:** Khi chạy `06-lab-complete/benchmark-observability/production/Dockerfile`, phát hiện thiếu `ENV PYTHONUSERBASE=/home/agent/.local` khiến non-root user `agent` không tìm thấy thư viện cài ở stage `builder`, và khi chạy `docker compose run locust` phát hiện cần cờ `--no-deps` để Compose không reset số replica `--scale`. Đã sửa cả hai vấn đề và kiểm chứng lại.
   - **Tự kiểm tra:** Toàn bộ số liệu Part 1–5, Railway (`200/200/401/200`), Part 6 (`PASS 12/12` trong container POSIX Linux và `public-url` Railway), Part 7 (`reports/*.json`, `benchmark-results/scale_*_stats.csv`, 7 ảnh trong `screenshots/`) đều lấy trực tiếp từ lệnh chạy thật.
