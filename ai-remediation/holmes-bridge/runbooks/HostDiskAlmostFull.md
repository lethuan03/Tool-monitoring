# HostDiskAlmostFull — ổ đĩa máy ECS sắp đầy

## Điều tra trước (chỉ đọc)
1. PromQL: `node_filesystem_avail_bytes{mountpoint="/"}` giảm nhanh hay chậm?

## Nguyên nhân thường gặp
- Image cũ tích lại sau nhiều lần deploy. Ảnh upload nhiều.

## Hướng xử lý (người vận hành làm tay)
- Trên máy ECS: `docker image prune`. KHÔNG xoá volume `freshmart-uploads`.
