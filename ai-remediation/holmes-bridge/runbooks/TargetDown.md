# TargetDown — một thành phần của monitoring không trả lời

## Điều tra trước (chỉ đọc)
1. PromQL: `up == 0` — job nào?

## Nguyên nhân thường gặp
- Container monitoring (prometheus, alertmanager) dừng hoặc đang khởi động lại. Web của khách không bị ảnh hưởng.

## Hướng xử lý (người vận hành làm tay)
- Trên máy monitoring: `docker compose ps` và xem log service đó.
