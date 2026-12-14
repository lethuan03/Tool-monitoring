# HostHighMemory — RAM máy ECS trên 90%

## Điều tra trước (chỉ đọc)
1. PromQL: `process_resident_memory_bytes{job="freshmart"}` có tăng mãi (rò rỉ)?

## Nguyên nhân thường gặp
- Web rò RAM. Đang deploy blue/green. Máy quá nhỏ.

## Hướng xử lý (người vận hành làm tay)
- Rò RAM rõ ràng: dừng task để ECS tạo task mới, rồi sửa code.
