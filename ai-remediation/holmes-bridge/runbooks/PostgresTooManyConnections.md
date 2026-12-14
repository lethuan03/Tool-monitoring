# PostgresTooManyConnections — sắp hết kết nối PostgreSQL

## Điều tra trước (chỉ đọc)
1. PromQL: `sum by (datname) (pg_stat_database_numbackends)`.
2. PromQL: số container web đang chạy `count(up{job="freshmart"})`.

## Nguyên nhân thường gặp
- Pool kết nối của web quá lớn khi chạy hai bản lúc deploy. Công cụ khác đang giữ kết nối.

## Hướng xử lý (người vận hành làm tay)
- Xem `pg_stat_activity` để biết ai giữ kết nối.
