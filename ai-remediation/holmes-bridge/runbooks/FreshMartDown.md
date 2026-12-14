# FreshMartDown — không còn container web nào

## Điều tra trước (chỉ đọc)
1. PromQL: `up{job="freshmart"}` theo `revision`, và `pg_up`.
2. LogQL: `{service="app"}` — dòng cuối trước khi mất (lỗi khởi động, hết RAM).
3. PromQL: RAM máy ECS ngay trước đó.

## Nguyên nhân thường gặp
- Bản mới sập lúc khởi động (sai biến môi trường, lỗi code, seed.js lỗi). Không kết nối được RDS. Máy ECS hết RAM.

## Hướng xử lý (người vận hành làm tay)
- Xem ECS service Events và Stopped reason của task; nếu vừa deploy, xem log job CD trên GitHub Actions.
- Lỗi do bản mới: deploy lại task definition trước đó.
