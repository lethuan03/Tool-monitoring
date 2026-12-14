# Bản đồ hệ thống Fresh Mart (cho AI)

Web bán rau quả: Node.js 22 + Express 5 + EJS + PostgreSQL (thư viện `pg`). Repo `lethuan03/freshmart`.

## Mã nguồn
- `src/server.js` điểm khởi động (khởi tạo DB rồi mở cổng 3000). `src/app.js` thứ tự middleware, gắn route, trang lỗi 404/500.
- `src/config.js` biến môi trường. `src/db/pool.js` kết nối PostgreSQL (mật khẩu RDS lấy từ AWS Secrets Manager). `src/db/schema.js` + `schema.sql` cấu trúc bảng.
- Route (trong `src/routes/`):
  - `shop.js`: `/`, `/products`, `/products/:slug`, `/category/:slug`, `/search/suggest`, `/about`
  - `content.js`: `/blog`, `/mon-ngon` · `auth.js`: đăng nhập, đăng ký · `cart.js`: giỏ hàng, thanh toán
  - `account.js`: `/account/*` · `seo.js`: `/robots.txt`, `/sitemap.xml` · `admin/*.js`: `/admin/*`
- View EJS trong `views/` (vd `res.render('shop/products')` = `views/shop/products.ejs`).
- `src/services/` nghiệp vụ (checkout, vip, storage, home-picks). `src/utils/helpers.js` định dạng giá, ngày, ảnh.
- `src/scripts/seed.js` nạp dữ liệu mẫu. `src/scripts/smoke-test.js` gọi thử các trang, mục nào hỏng in "LỖI".

## CI — `.github/workflows/ci.yml` (chạy ở mọi nhánh trừ main, và được CD gọi lại)
1. Job "Kiem tra ma nguon": `npm ci`, `node --check` mọi file JS, biên dịch mọi view EJS, kiểm `taskdef.json` là JSON.
2. Job "Build image va chay thu": build Docker, chạy PostgreSQL tạm, seed, chạy web, chạy smoke test. Hỏng thì step "Xem log khi loi" in log của web và DB (nguyên nhân gốc thường nằm ở đó).
CI KHÔNG kiểm được: tham số/bí mật AWS có tồn tại không, quyền IAM, kết nối RDS thật.

## CD — `.github/workflows/cd.yml` (push lên main = deploy thật)
CI -> build image -> đẩy ECR -> đăng ký task definition từ `taskdef.json` -> CodeDeploy blue/green (theo `appspec.yaml`).
Bản mới không khoẻ sau 300 giây thì workflow dừng deployment và rollback; bản cũ vẫn phục vụ khách.
Khi lỗi, `deploy/ecs/collect-deploy-logs.sh` in lý do từ AWS (các mục bắt đầu bằng `===== AWS:`).

## AWS (vùng ap-southeast-1)
- ECS chạy trên EC2: cluster `ECS_AWS_lab`, service `freshmart-bg-service`, task family `freshmart-bg`, container `app` cổng 3000.
- ALB `ALB-AWS-lab` -> target group blue/green. RDS PostgreSQL ở subnet riêng.
- Bí mật: SSM Parameter Store `/freshmart/session-secret`, `/freshmart/admin-password`; mật khẩu DB ở Secrets Manager.
- Health check container và ALB gọi `/robots.txt`. Log container KHÔNG gửi lên CloudWatch: muốn xem phải vào máy EC2 chạy `docker logs`.
- Quyền của CD: `deploy/ecs/github-deploy-policy.json` (role đăng nhập bằng OIDC, chỉ từ nhánh main).

## Lỗi hay gặp và hướng xử lý
- `invalid parameters: /freshmart/...` hay `unable to pull secrets`: `taskdef.json` trỏ sai tên tham số, hoặc tham số chưa tạo, hoặc `ecsTaskExecutionRole` thiếu quyền đọc.
- `was unable to place a task` + thiếu memory/port: máy EC2 hết chỗ cho bản thứ hai của blue/green.
- `AccessDenied` trong CD: role GitHub thiếu quyền trong policy.
- `Failed to lookup view "x"`: route gọi `res.render` sai tên view.
- Smoke test báo "trả về 500": đọc dòng `[error]` trong step "Xem log khi loi".
- Sửa xong lỗi CD thì push lại lên main; không push cùng bản đó lên CodeCommit.

## Đường deploy thứ hai: AWS CodePipeline
`git push codecommit main` -> CodePipeline `freshmart-pipeline` -> CodeBuild (`buildspec.yml` chạy `deploy/aws/build.sh`:
1 kiểm tra mã, 2 build image, 3 chạy thử với PostgreSQL tạm + smoke test, 4 đẩy ECR, 5 tạo file cho stage Deploy)
-> Deploy blue/green bằng CodeDeploy. Job tên "CodePipeline ..." là lỗi của đường này: sửa xong push lên `codecommit`,
quyền nằm ở role của CodeBuild/CodePipeline (`deploy/aws/*policy.json`), không phải role GitHub.
