# Giám sát Fresh Mart

```
Máy ECS (Fresh Mart)                         Máy monitoring
  container app ──log, :9464/metrics──┐
  CPU / RAM / ổ đĩa ──────────────────┼─ fm-alloy ──> Loki :3100, Prometheus :9090 ──> Grafana, Alertmanager ──> AI ──> Telegram
  RDS PostgreSQL ─────────────────────┘
```

Tài liệu cũ (`README.md`, `TRA-CUU-NHANH.md`, `ai-remediation/README2.md`) còn mô tả app tạm đã gỡ; phần nào khác thì theo file này.

## 1. Deploy Fresh Mart bản có số liệu
Push repo `freshmart` lên `main`. Cổng 9464 không cần khai báo trong `taskdef.json` hay ALB.

## 2. Máy monitoring
EC2 riêng trong VPC `AWS_lab`: Ubuntu 24.04 x86, `t3.medium` (4 GB RAM), ổ 30 GB, có đường ra internet
(tải image, Telegram, Bedrock).
- Security group: inbound **9090 và 3100 chỉ từ `SG_AWS_lab_EC2`**. Hai cổng này không có mật khẩu, không mở ra internet.
  Không mở 3000/3001/9093 ra internet: xem Grafana qua tunnel SSM/SSH.

```bash
curl -fsSL https://get.docker.com | sudo sh && sudo usermod -aG docker $USER   # đăng nhập lại sau lệnh này
git clone --branch Ai_reponse https://github.com/lethuan03/Tool-monitoring.git && cd Tool-monitoring
cp monitoring/.env.monitoring.example monitoring/.env.monitoring && chmod 600 monitoring/.env.monitoring
nano monitoring/.env.monitoring
```

Điền: `MONITORING_BIND_IP` (IP nội bộ máy này), `GRAFANA_ADMIN_PASSWORD`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`.
Muốn có AI (mục 5) điền thêm khoá Bedrock trước khi chạy.

```bash
MON="docker compose -f monitoring/docker-compose.monitoring.yml --env-file monitoring/.env.monitoring"
$MON --profile ai build holmes                          # build trước: holmes-bridge dựng trên image này
$MON --profile ai up -d --build                         # không dùng AI thì bỏ --profile ai và dòng trên
```

Mở Grafana: tunnel tới cổng 3001 của máy này rồi vào http://localhost:3001.
Chạy trên cloud rồi thì **tắt stack test ở máy cá nhân**: hai nơi cùng một bot sẽ giành tin nhắn của nhau.

## 3. User database chỉ để giám sát
Chạy một lần trên RDS bằng tài khoản quản trị. RDS ở subnet riêng, vào từ máy ECS:
`docker run -it --rm postgres:17-alpine psql "host=<địa chỉ RDS> dbname=freshmart user=<quản trị> sslmode=require"`

```sql
CREATE USER giam_sat WITH PASSWORD '<mật khẩu chữ và số>';
GRANT pg_monitor TO giam_sat;
```

## 4. Agent trên máy ECS
Chép thư mục `monitoring/agent/` lên máy EC2 của cluster `ECS_AWS_lab`, rồi:

```bash
read -rs POSTGRES_DSN   # postgresql://giam_sat:<mật khẩu>@<địa chỉ RDS>:5432/freshmart?sslmode=require
export POSTGRES_DSN
sudo --preserve-env=POSTGRES_DSN MONITORING_HOST=<IP nội bộ máy monitoring> bash run-agent.sh
```

Máy ECS bị thay (Auto Scaling) thì phải chạy lại; khi đó cảnh báo `AgentDown` sẽ bật.

## 5. AI phân tích cảnh báo (tính phí Bedrock)
Điền `BEDROCK_REGION`, `BEDROCK_MODEL_ID`, `AWS_BEARER_TOKEN_BEDROCK` (chưa dùng được IAM role của EC2),
`AI_WEBHOOK_URL=http://holmes-bridge:8080/alert`, **để trống `REMEDIATOR_URL`**, rồi chạy với `--profile ai` như mục 2.
AI chỉ chạy khi gõ `/ai` trong nhóm (`ai-remediation/README2.md`).

## Chưa chuyển sang Fresh Mart
- **Tự sửa lỗi (remediator):** vẫn chỉ biết `docker restart` trên máy monitoring. Chưa có lệnh cho ECS.
- **Merge-gate (bot CI/CD):** chạy riêng bằng `ai-remediation/merge-gate/docker-compose.merge-gate.yml`.

## Chia cảnh báo theo chủ đề Telegram

| Chủ đề | Label `nhom` | Cảnh báo |
|---|---|---|
| 🌐 Web Fresh Mart | `web` | FreshMartDown, High5xxRate, HighLatencyP95 |
| 🗄 Database | `database` | PostgresDown, PostgresTooManyConnections |
| 🖥 Máy chủ | `maychu` | HostHighCpu, HostHighMemory, HostDiskAlmostFull, HostDiskFull |
| 📡 Giám sát | `giamsat` | TargetDown, AgentDown |

Cần: nhóm Telegram đã bật **Topics**, bot là quản trị viên có quyền **Manage Topics**,
`TELEGRAM_CHAT_ID` là mã của nhóm đó. Service `telegram-topics` tạo chủ đề rồi thoát;
thiếu điều kiện nào thì cảnh báo vào General. Xem kết quả: `docker logs ecommerce-telegram-topics`.
Lỡ xoá một chủ đề: `docker compose -f monitoring/docker-compose.monitoring.yml up -d --force-recreate telegram-topics alertmanager`.
Thêm luật mới thì nhớ đặt label `nhom`, không đặt thì vào General.
