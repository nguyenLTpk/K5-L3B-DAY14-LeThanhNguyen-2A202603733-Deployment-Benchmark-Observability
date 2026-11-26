# Benchmark & Observability Report — Day 14

> Toàn bộ các phần **1, 2, 3, 4, 5** đã được chạy đo đạc thực tế trên máy và khớp với các file trong `reports/`, `benchmark-results/` và `screenshots/`.

**Họ tên:** Lê Thành Nguyên (MSSV: 2A202603733)  
**Ngày chạy:** 2026-11-26  
**Môi trường:** Windows, Python 3.11.9 (`.venv` local) + Docker Desktop (`nginx`, `prometheus`, `grafana`, `jaeger`, `locust`)

---

## 1. SLO của agent

| SLI | SLO | Lý do chọn ngưỡng này |
|---|---|---|
| p95 latency `/ask` | `< 500 ms` | Request bình thường của mock LLM + retrieval mất ~160–240 ms; ngưỡng 500 ms đảm bảo 95% người dùng nhận phản hồi mượt (< 0.5s) và khắt khe hơn ngưỡng alert cảnh báo (`1000 ms`) để phát hiện sớm suy giảm hiệu năng trước khi vi phạm cảnh báo kéo dài. |
| Error rate `/ask` | `< 2 %` | Mock LLM có tỷ lệ lỗi upstream ngẫu nhiên mặc định `MOCK_ERROR_RATE=0.01` (1%); đặt SLO < 2% tạo error budget 2% để chịu được dao động nhỏ mà vẫn chặt hơn ngưỡng alert `AgentHighErrorRate` (`> 5%`). |
| Accuracy trên golden dataset | `≥ 85 %` | Đảm bảo chất lượng trả lời của agent v2 (RAG) trên 23 câu hỏi cốt lõi trước khi merge/deploy (sau khi bổ sung Knowledge Base đạt 100%). |

---

## 2. Benchmark hiệu năng (develop, `load_test.py`)

### 2.1 Concurrency vs latency (agent v2)

| Concurrency | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error rate | SLO |
|---|---|---|---|---|---|---|
| 1 | 3.98 | 203.6 | 246.3 | 1730.3 | 1.33% | PASS |
| 10 | 40.46 | 202.7 | 242.5 | 1704.1 | 1.00% | PASS |
| 50 | 29.92 | 843.8 | 4905.1 | 6358.3 | 1.67% | FAIL (p95 > 500ms) |
| 100 | 29.22 | 1836.2 | 6563.4 | 8038.3 | 0.33% | FAIL (p95 > 500ms) |

**Nhận xét:** RPS **không** tăng tuyến tính theo concurrency. Từ `concurrency=1` (3.98 req/s) lên `concurrency=10` (40.46 req/s) RPS tăng ~10 lần và p95 giữ nguyên (~242–246 ms) vì event loop còn đủ capacity. Tuy nhiên từ `concurrency=50` đến `100` trên 1 process uvicorn chạy local, RPS bão hòa và giảm nhẹ về ~29–30 req/s trong khi p50, p95, p99 tăng vọt lên hàng giây (`p95=4905.1 ms` ở c=50, `6563.4 ms` ở c=100) do tranh chấp event loop / socket / ghi log đồng bộ và request phải xếp hàng chờ xử lý.

### 2.2 Tail latency (`--requests 300 --concurrency 20`)

| `MOCK_SLOW_RATE` | avg (ms) | p95 (ms) | p99 (ms) |
|---|---|---|---|
| 0 | 218.0 | 290.0 | 328.8 |
| 0.03 (mặc định) | 250.1 | 298.8 | 1695.5 |
| 0.1 | 355.2 | 1703.0 | 1742.3 |

**Nhận xét:** **`p99` và `p95`** nhạy nhất với request chậm: ở `MOCK_SLOW_RATE=0.03` (chỉ 3% request chậm), `avg` chỉ tăng từ `218.0 ms` lên `250.1 ms` (+14.7%) và vẫn trông rất ổn dưới ngưỡng 500 ms, nhưng **`p99` nhảy vọt gấp hơn 5 lần** từ `328.8 ms` lên `1695.5 ms` (~1.7 giây). Đến `MOCK_SLOW_RATE=0.1` (10% request chậm), `avg` mới là `355.2 ms` (vẫn < 500 ms) nhưng **`p95` vọt lên `1703.0 ms`** (vi phạm SLO). Vì vậy **không bao giờ nên đặt SLO theo `average`**, vì giá trị trung bình che giấu trải nghiệm tệ của nhóm người dùng gặp tail latency; SLO phải đặt theo `p95` hoặc `p99`.

---

## 3. Benchmark chất lượng (develop, `eval/run_eval.py`)

| Chỉ số | Agent v1 | Agent v2 | Agent v2 (sau khi sửa KB) |
|---|---|---|---|
| Accuracy | 4.3% (1/23) | 91.3% (21/23) | 100.0% (23/23) |
| Avg tokens / câu | 56.7 | 109.1 | 113.7 |
| Tổng cost (USD) | $0.000399 | $0.000762 | $0.000790 |
| Cost / câu đúng (USD) | $0.00039855 | $0.00003627 | $0.00003436 |
| Quality gate | FAIL | PASS (min 80%) | PASS (min 100%, 0 regression) |

**Những câu v2 trả lời sai ban đầu và cách bạn sửa:**

| ID | Keyword bị thiếu | Bạn đã sửa gì |
|---|---|---|
| `scaling-03` | `cpu`, `memory`, `custom metrics` | Thêm entry `(["hpa", "kubernetes", "autoscal"], ...)` vào `KNOWLEDGE_BASE` trong `develop/utils/mock_llm.py` (và đồng bộ sang `production/utils/mock_llm.py`). |
| `security-02` | `token`, `hết hạn`, `chữ ký` | Thêm entry `(["jwt"], ...)` vào `KNOWLEDGE_BASE` trong `develop/utils/mock_llm.py` (và đồng bộ sang `production/utils/mock_llm.py`). |

**Nhận xét về trade-off chất lượng / chi phí / latency giữa v1 và v2:**
- **Chất lượng:** v2 bổ sung bước retrieval (RAG) đưa tài liệu vào prompt nên accuracy tăng từ **4.3% (1/23)** lên **91.3% (21/23)** và đạt **100% (23/23)** sau khi vá Knowledge Base.
- **Chi phí & Token:** Do prompt kèm context dài hơn, `avg tokens/câu` của v2 tăng gần gấp đôi (`56.7 → 109.1–113.7`) và tổng chi phí cho 23 câu tăng từ `$0.000399` lên `$0.000790`. Tuy nhiên xét **`cost / câu đúng`**, v2 rẻ hơn **hơn 11 lần** so với v1 (`$0.00003436` so với `$0.00039855`) vì v1 tốn tiền gọi LLM cho 22 câu trả lời sai.
- **Latency:** v2 chậm hơn một chút (`p95` từ `188.5 ms` lên `229.1–245.0 ms`) do thêm độ trễ bước retrieval (~20 ms) và prompt dài hơn, nhưng vẫn nằm xa dưới SLO 500 ms — sự đánh đổi hoàn toàn xứng đáng.
- **Quality gate trong CI:** Chạy kiểm tra ngược v1 so với baseline v2 (`python eval/run_eval.py --url http://127.0.0.1:8001 --min-accuracy 0.85 --baseline reports/eval_v2.json`) trả **exit code `1`** (accuracy `4.3% < 85%` và 20 câu bị regression). Đã cấu hình GitHub Actions tại [`.github/workflows/eval.yml`](.github/workflows/eval.yml) chạy `run_eval.py` trên mỗi Pull Request; khi script trả exit code 1, CI step fail và chặn merge code làm tụt chất lượng.

---

## 4. Observability stack (production)

> `promtool test rules /p/alert_rules_test.yml` đạt **`SUCCESS`**.  
> Kiểm tra Nginx: `GET http://127.0.0.1:8080/metrics` trả **`HTTP 404`** (đã ẩn `/metrics` khỏi internet; chỉ Prometheus scrape nội bộ).  
> Test scale=3 qua header `X-Served-By`: `['172.18.0.5:8000', '172.18.0.8:8000', '172.18.0.9:8000, 172.18.0.5:8000']`.

### 4.1 Screenshot

- Dashboard Grafana khi đang có tải: [`screenshots/grafana-dashboard.png`](screenshots/grafana-dashboard.png)
- Một trace chậm trong Jaeger: [`screenshots/jaeger-slow-trace.png`](screenshots/jaeger-slow-trace.png)
- Một trace lỗi trong Jaeger: [`screenshots/jaeger-error-trace.png`](screenshots/jaeger-error-trace.png)
- Trang Alerts của Prometheus với ≥ 2 alert đang **firing** (cả 4 alert cùng firing): [`screenshots/prometheus-alert-firing.png`](screenshots/prometheus-alert-firing.png)

### 4.2 Thí nghiệm "phá hệ thống"

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | `AgentHighErrorRate` (`severity: critical`) | `80.3s` (`for: 1m`) | `Error rate`, `Requests/s theo status code`, `LLM calls theo kết quả` |
| B | `MOCK_SLOW_RATE=0.3` | `AgentHighLatencyP95` (`severity: warning`) | `145.4s` (`for: 2m`) | `Latency p95`, `Latency /ask — p50 / p95 / p99`, `LLM latency p95 theo model` |
| C | `LLM_MODEL=mock-llm-large` | `LLMCostBurnRateHigh` (`severity: warning`) | `135.5s` (`for: 2m`) | `Cost burn rate (USD/giờ)`, `LLM cost (1h)`, `LLM latency p95 theo model` |
| D | `docker pause` 1 instance | `AgentInstanceDown` (`severity: critical`) | `45.1s` (`for: 30s`) | `Instances up`, `Requests/s theo instance` |
| E | `AGENT_VERSION=v1` | Không có alert firing | — | `Retrieval hit ratio (agent v2)`, `Phiên bản đang chạy` |

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**
Chạy **eval tự động (quality gate)** trên golden dataset trong pipeline CI/CD trước khi deploy (như `run_eval.py` với `--baseline` và `--min-accuracy`), kết hợp theo dõi metric nghiệp vụ/chất lượng như `retrieval_hit_ratio` (tỷ lệ hit của RAG giảm về 0 khi chạy v1), feedback người dùng (thumbs up/down), hoặc **online eval / LLM-as-a-judge** lấy mẫu trên traffic production thật.

### 4.3 Debug bằng trace

- `trace_id`: `dc2d4fa4357e78af659952e39c3b3ceb` (và trace lỗi mẫu: `c4b91c6b4c5a09b7afa5b468891b4e5f` với `LLMError: Upstream LLM error: 503 Service Unavailable (mock)`)
- Tổng thời gian: `1721.44 ms` (`POST /ask`; span `agent.run` mất `1718.49 ms`, `agent.retrieve_context` mất `23.37 ms`)
- Span chiếm nhiều thời gian nhất: `chat mock-llm-small` (`1694.82 ms`, chiếm **98.5%** tổng thời gian request)
- Dòng log tương ứng (grep theo `trace_id` trong `docker compose logs agent`):

```json
{"ts": "2026-11-26T15:22:20.368171+00:00", "level": "INFO", "service": "observable-agent", "instance": "42b655f46c24", "event": "llm_call", "trace_id": "dc2d4fa4357e78af659952e39c3b3ceb", "span_id": "84bfa55a1de2bfd0", "request_id": "1c0ddb4ca37a", "model": "mock-llm-small", "agent_version": "v2", "input_tokens": 83, "output_tokens": 44, "cost_usd": 3.9e-05, "llm_ms": 1693.7}
{"ts": "2026-11-26T15:22:20.368935+00:00", "level": "INFO", "service": "observable-agent", "instance": "42b655f46c24", "event": "http_request", "trace_id": "dc2d4fa4357e78af659952e39c3b3ceb", "span_id": "84bfa55a1de2bfd0", "request_id": "1c0ddb4ca37a", "method": "POST", "route": "/ask", "status": 200, "ms": 1720.3}
```

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

> Chạy với `--no-deps` (`docker compose run --rm --no-deps locust ...`) sau mỗi bước `--scale` (đợi Nginx `resolver valid=10s` cập nhật đủ instance trước khi chạy) để Docker Compose không tự reset `deploy.replicas: 2`. Dữ liệu chi tiết lưu trong [`benchmark-results/scale_1_stats.csv`](benchmark-results/scale_1_stats.csv) và [`benchmark-results/scale_3_stats.csv`](benchmark-results/scale_3_stats.csv).

| Số instance | RPS (Aggregated / `/ask`) | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | `45.24` (`41.07`) | `360` (`390`) | `2700` (`2700`) | `6900` (`6800`) | `48 / 4987` (`0.96%` — toàn bộ là mock `503`) |
| 3 | `63.33` (`57.36`) | `200` (`200`) | `730` (`820`) | `1700` (`1700`) | `68 / 7521` (`0.90%` — toàn bộ là mock `503`) |

*(Số trong ngoặc là số liệu riêng endpoint `POST /ask`; cột chính là `Aggregated` gồm `POST /ask` + `GET /health`.)*

**Giải thích kết quả:**
- **Hiệu năng tăng rõ rệt khi scale 1 → 3 instance (`0.5` CPU/container):** Độ trễ **`p95` giảm 73%** (`2700 ms → 730 ms`, đưa hệ thống về dưới ngưỡng alert 1000 ms), **`p99` giảm 75%** (`6900 ms → 1700 ms`), `p50` giảm từ `360 ms → 200 ms`, và số request xử lý được trong 2 phút tăng **51%** (`4987 → 7521`, RPS từ `45.24 → 63.33 req/s`).
- **Vì sao RPS không nhân đúng 3 lần?** Mỗi virtual user trong Locust nghỉ `between(0.5, 2)` giây (~1.25s) giữa các request. Với 100 user cố định, trần thông lượng từ phía client quanh mức ~65–70 req/s khi độ trễ hết nghẽn (~200 ms). Ở `1` instance, request phải xếp hàng (latency đội lên `p95=2.7s`, `p99=6.9s`); khi scale lên `3` instance, hàng đợi được giải tỏa gần như hoàn toàn nên latency giảm sâu thay vì RPS tăng 3x tuyến tính. Toàn bộ `48` và `68` lỗi đều là `503 Service Unavailable` từ `MOCK_ERROR_RATE=0.01` (~1%), không còn lỗi quá tải `502`/`504`.

---

## 6. Kết luận

- 3 điều học được về benchmark & observability:
  1. **Latency trung bình che giấu tail latency:** Với chỉ 3–10% request chậm, `avg` hầu như không biến động nhiều trong khi `p95`/`p99` tăng vọt hàng nghìn ms; SLO và alert bắt buộc phải đặt theo `p95`/`p99`.
  2. **Đo song song hiệu năng (load test) và chất lượng (eval):** Một bản cập nhật có thể có mọi metric hạ tầng màu xanh (nhanh, ít lỗi 5xx) nhưng tụt mạnh chất lượng trả lời (như v1 hoặc lỗi retrieval); cần quality gate trong CI và metric `cost / câu đúng` để đánh giá đúng trade-off.
  3. **Liên kết 3 trụ cột (Metrics + Traces + Logs):** Metrics/Alert cho biết hệ thống có vấn đề ở mức tổng thể, Trace (`Jaeger`) chỉ ra đúng span nào gây chậm/lỗi, và `trace_id` nối thẳng sang structured JSON log để debug chi tiết.
- Nếu đưa agent này lên production thật, bạn sẽ thêm metric / alert nào nữa?
  - Theo dõi tỷ lệ `429` (rate limited) và `402` (budget exceeded) theo tenant/API key để phát hiện sớm hành vi lạm dụng hoặc khách hàng chạm hạn mức.
  - Thêm Alertmanager định tuyến cảnh báo tới Slack/PagerDuty và synthetic probe kiểm tra end-to-end từ bên ngoài load balancer (bắt được lỗi `504` ở tầng Nginx mà metric nội bộ agent không ghi nhận).
  - Thêm online quality evaluation (LLM-as-a-judge sampling) và alert khi `retrieval_hit_ratio` giảm bất thường.
