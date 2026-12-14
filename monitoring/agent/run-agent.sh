#!/usr/bin/env bash
# Chạy agent giám sát trên MÁY ECS của Fresh Mart (chạy lại được nhiều lần).
#   sudo MONITORING_HOST=10.0.x.x bash run-agent.sh
# Biến:
#   MONITORING_HOST  bắt buộc: IP nội bộ (hoặc tên Tailscale) của máy chạy monitoring
#   POSTGRES_DSN     tuỳ chọn: postgresql://giam_sat:<mật khẩu>@<rds>:5432/freshmart?sslmode=require
#   APP_NETWORK      mạng Docker của container web (ECS bridge mode = "bridge")
# Gỡ: sudo docker rm -f fm-alloy fm-docker-proxy && sudo docker network rm fm-agent
set -euo pipefail

: "${MONITORING_HOST:?Đặt MONITORING_HOST = địa chỉ máy chạy monitoring}"
APP_NETWORK="${APP_NETWORK:-bridge}"
HERE="$(cd "$(dirname "$0")" && pwd)"
CONF=/etc/freshmart-agent

mkdir -p "$CONF"
rm -f "$CONF"/*.alloy
cp "$HERE/config.alloy" "$CONF/"
[ -n "${POSTGRES_DSN:-}" ] && cp "$HERE/postgres.alloy" "$CONF/"

docker rm -f fm-alloy fm-docker-proxy >/dev/null 2>&1 || true
docker network inspect fm-agent >/dev/null 2>&1 || docker network create fm-agent >/dev/null

# Proxy chỉ đọc: Alloy không được cầm docker.sock (= quyền root trên máy)
docker run -d --name fm-docker-proxy --network fm-agent --restart unless-stopped \
  --security-opt no-new-privileges:true --log-opt max-size=10m --log-opt max-file=3 \
  -e CONTAINERS=1 -e NETWORKS=1 -e POST=0 \
  -v /var/run/docker.sock:/var/run/docker.sock:ro \
  tecnativa/docker-socket-proxy:0.3.0 >/dev/null

# POSTGRES_DSN truyền bằng tên biến để mật khẩu không hiện trong danh sách tiến trình
docker create --name fm-alloy --hostname fm-ecs-host --network fm-agent --restart unless-stopped \
  --memory 256m --log-opt max-size=10m --log-opt max-file=3 \
  -e LOKI_PUSH_URL="http://$MONITORING_HOST:3100/loki/api/v1/push" \
  -e PROMETHEUS_PUSH_URL="http://$MONITORING_HOST:9090/api/v1/write" \
  -e DOCKER_PROXY_URL=tcp://fm-docker-proxy:2375 \
  -e POSTGRES_DSN \
  -v "$CONF":/etc/alloy/conf.d:ro -v /:/host/root:ro,rslave \
  grafana/alloy:v1.20.1 run --storage.path=/var/lib/alloy/data /etc/alloy/conf.d >/dev/null
# Vào cùng mạng với container web để gọi được cổng /metrics
docker network connect "$APP_NETWORK" fm-alloy
docker start fm-alloy >/dev/null

echo "Đã chạy fm-alloy. Xem log: docker logs -f fm-alloy"
