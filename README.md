# Lab 26 — `sales-db` MCP Server

MCP server tùy chỉnh xây bằng **FastMCP** (Python SDK), expose một database bán hàng (SQLite)
qua **3 tools** và **1 resource**. Bài lab thuộc AICB-P2T3 · Ngày 26 · Chuẩn hóa Tool Integration.

- **Sinh viên:** Đỗ Minh Phúc — 2A202600039
- **Transport:** `stdio` (mặc định) + `SSE/HTTP` có bearer-token auth (phần bonus)
- **Database:** SQLite (`sales.db`), domain dữ liệu bán hàng

---

## 1. Kiến trúc

```
Claude Desktop / MCP Inspector  (Host + Client)
            │  JSON-RPC qua stdio
            ▼
       server.py  (FastMCP "sales-db")
            │
            ▼
        db.py  ──►  sales.db (SQLite)
```

| File | Vai trò |
|------|---------|
| `server.py` | MCP server — đăng ký 3 tools + 1 resource, validate input, trả structured error |
| `db.py` | Lớp truy cập SQLite — `search_sales`, `insert_sale`, `aggregate_sales`, `get_schema_ddl` |
| `seed_data.py` | Tạo `sales.db` và nạp 18 dòng dữ liệu mẫu |
| `requirements.txt` | Dependencies: `mcp`, `uvicorn` |
| `claude_desktop_config.json` | Config mẫu để gắn server vào Claude Desktop |

---

## 2. Bảng Tools & Resource

### Tools

| Tool | Tham số | Mô tả | Trả về |
|------|---------|-------|--------|
| `search_sales` | `region?`, `quarter?`, `product?` (đều optional, không phân biệt hoa thường) | Tra cứu / lọc các bản ghi bán hàng. Bỏ trống hết → trả tối đa 50 dòng. | `{count, rows[]}` hoặc `{error, code}` |
| `insert_sale` | `region`, `quarter`, `product`, `revenue` (≥0), `units_sold` (≥0) | Thêm một bản ghi bán hàng mới. | `{status, id}` hoặc `{error, code}` |
| `aggregate_sales` | `group_by` ∈ {region, quarter, product}, `metric` ∈ {sum, avg, count} | Tổng hợp doanh thu/số lượng theo cột. | `{group_by, metric, results[]}` hoặc `{error, code}` |

### Resource

| URI | Mô tả |
|-----|-------|
| `sales://schema` | Trả về DDL của bảng `sales` để client/LLM nắm cấu trúc dữ liệu (dynamic context). |

### Schema bảng `sales`

```sql
CREATE TABLE IF NOT EXISTS sales (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    region      TEXT    NOT NULL,   -- North, South, East, West
    quarter     TEXT    NOT NULL,   -- Q1, Q2, Q3, Q4
    product     TEXT    NOT NULL,   -- tên sản phẩm
    revenue     REAL    NOT NULL,   -- doanh thu USD, >= 0
    units_sold  INTEGER NOT NULL    -- số lượng bán, >= 0
);
```

**Xử lý lỗi:** Tools không bao giờ `raise` exception. Khi input sai, tool trả về dict
`{"error": "...", "code": "..."}` để client có thông báo rõ ràng và tự retry/fallback.

---

## 3. Cài đặt & chạy

Yêu cầu: **Python 3.10+**, **Node.js** (cho MCP Inspector).

```bash
# 1. Tạo virtual environment
python -m venv .venv
.venv\Scripts\activate            # Windows
# source .venv/bin/activate       # macOS / Linux

# 2. Cài dependencies
pip install -r requirements.txt

# 3. Tạo database + nạp dữ liệu mẫu
python seed_data.py
# -> Seeded 18 rows into .../sales.db

# 4. Chạy MCP server (stdio)
python server.py
```

---

## 4. Test với MCP Inspector

MCP Inspector cho phép test tool **không cần LLM** — verify schema, output, error handling
trước khi tích hợp Claude Desktop.

```bash
npx @modelcontextprotocol/inspector python server.py
```

Inspector mở giao diện web. Các bước test và ảnh chụp lưu trong `screenshots/`:

| Ảnh | Nội dung test |
|-----|---------------|
| `01-tools-list.png` | Danh sách 3 tools + 1 resource, schema hiển thị đúng |
| `02-search-call.png` | `search_sales` với filter `region=North, quarter=Q3` |
| `03-insert-call.png` | `insert_sale` với input hợp lệ → trả `id` mới |
| `04-aggregate-call.png` | `aggregate_sales` với `group_by=region, metric=sum` |
| `05-error-case.png` | `aggregate_sales` với `group_by=bad_col` → structured error |
| `06-resource-schema.png` | Đọc resource `sales://schema` |

---

## 5. Tích hợp Claude Desktop

1. Copy nội dung `claude_desktop_config.json` (trong repo) vào file config thật của Claude Desktop:
   - **Windows:** `%APPDATA%\Claude\claude_desktop_config.json`
   - **macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`
2. Sửa lại đường dẫn tuyệt đối tới `python.exe` của venv và `server.py` cho khớp máy.
3. Restart Claude Desktop. Kiểm tra icon MCP xuất hiện và 3 tools được nạp.
4. Test E2E multi-tool routing, ví dụ prompt:

   > "Tìm doanh số region North quý Q3, sau đó thêm một bản ghi bán hàng mới cho
   > West Q4 sản phẩm Widget C doanh thu 5000 100 units, rồi tính tổng doanh thu theo region."

   Claude sẽ tự route: `search_sales` → `insert_sale` → `aggregate_sales`.

**Demo video:** [link video ~2 phút — cập nhật sau khi quay]

---

## 6. Bonus — SSE/HTTP transport + bearer-token auth

`stdio` (local) không cần auth. Khi chạy remote qua HTTP, server yêu cầu header
`Authorization: Bearer <token>`.

```bash
# Đặt token rồi chạy ở chế độ SSE
set SALES_DB_TOKEN=secret123        # Windows
python server.py --sse
# -> SSE server on http://127.0.0.1:8000 (bearer-token auth ON)
```

Kiểm tra:

```bash
curl -i http://127.0.0.1:8000/sse                                  # 401 Unauthorized
curl -i -H "Authorization: Bearer secret123" http://127.0.0.1:8000/sse   # 200 OK
```

Auth được cài bằng **pure-ASGI middleware** (`BearerAuthMiddleware` trong `server.py`) —
không dùng `BaseHTTPMiddleware` của Starlette vì nó buffer response body và sẽ làm hỏng
luồng SSE stream. Nếu `SALES_DB_TOKEN` không được set, endpoint chạy không auth (chỉ dùng cho dev).

---

## 7. Cấu trúc thư mục

```
Day26-DoMinhPhuc-2A202600039/
├── server.py                  # MCP server (FastMCP)
├── db.py                      # SQLite data layer
├── seed_data.py               # Tạo + seed sales.db
├── requirements.txt
├── claude_desktop_config.json # Config mẫu
├── .gitignore
├── README.md
├── screenshots/               # Ảnh test Inspector
└── Day26-Track3-MCP-tool-integration.pdf
```
