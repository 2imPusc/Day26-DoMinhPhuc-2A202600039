# Lab 26 — `sqlite-lab` MCP Server

MCP server xây bằng **FastMCP** + **SQLite**, expose một database trường học nhỏ
(`students` / `courses` / `enrollments`) qua **3 tools** và **2 schema resources**.
Bài lab thuộc AICB-P2T3 · Ngày 26 · Chuẩn hóa Tool Integration.

- **Sinh viên:** Đỗ Minh Phúc — 2A202600039
- **Framework:** FastMCP 3.x (`from fastmcp import FastMCP`)
- **Transport:** `stdio` (mặc định) + `HTTP` có bearer-token auth (phần bonus)

---

## 1. Kiến trúc & cấu trúc thư mục

```
Day26-DoMinhPhuc-2A202600039/
├── implementation/
│   ├── db.py            # SQLiteAdapter — lớp truy cập DB, validate, parameterized SQL
│   ├── init_db.py       # SCHEMA_SQL + SEED_SQL + create_database()
│   ├── mcp_server.py    # FastMCP server: 3 tools + 2 resources, stdio + --http
│   ├── verify_server.py # Script verify end-to-end, in PASS/FAIL, exit code
│   └── tests/
│       └── test_server.py   # pytest: adapter + validation + MCP tool path
├── .mcp.json            # Cấu hình client (Claude Code / format chuẩn template)
├── requirements.txt
├── pytest.ini
├── README.md
└── screenshots/         # Ảnh chụp test MCP Inspector
```

Tách bạch 2 lớp: **`db.py`** lo database + an toàn SQL; **`mcp_server.py`** lo protocol
MCP và chuyển lỗi thành payload `{error, code}` có cấu trúc.

---

## 2. Data model

| Bảng | Cột |
|------|-----|
| `students` | `id`, `name`, `cohort`, `score` |
| `courses` | `id`, `title`, `credits` |
| `enrollments` | `id`, `student_id` → students, `course_id` → courses, `grade` |

Seed sẵn 6 students, 4 courses, 12 enrollments — đủ để demo search / insert / aggregate.

---

## 3. Tools & Resources

### Tools

| Tool | Tham số | Mô tả |
|------|---------|-------|
| `search` | `table`, `filters?`, `columns?`, `limit=20`, `offset=0`, `order_by?`, `descending=false` | SELECT an toàn: lọc, chọn cột, sắp xếp, phân trang. `filters` = list `{column, op, value}`, op ∈ `= != < <= > >= like`. |
| `insert` | `table`, `values` (dict) | INSERT parameterized, trả về **toàn bộ dòng vừa thêm** (gồm `id`). Reject `values` rỗng. |
| `aggregate` | `table`, `metric`, `column?`, `filters?`, `group_by?` | `metric` ∈ `count / avg / sum / min / max`. Mọi metric trừ `count` cần `column`. Hỗ trợ `group_by`. |

### Resources

| URI | Loại | Mô tả |
|-----|------|-------|
| `schema://database` | Resource | Snapshot toàn bộ schema — mọi bảng và cột |
| `schema://table/{table_name}` | Resource template | Schema một bảng cụ thể (tham số `{table_name}` động) |

**Xử lý lỗi:** tools **không bao giờ `raise`**. Input sai → trả dict
`{"error": "...", "code": "..."}`. Các code: `unknown_table`, `unknown_column`,
`unsupported_operator`, `unsupported_metric`, `missing_column`, `empty_insert`,
`bad_limit`, `bad_offset`, `bad_filter`, `internal_error`.

**An toàn SQL:** tên bảng/cột được validate với schema thật trước khi ghép vào SQL;
mọi giá trị người dùng đều bind dạng parameter, không nối chuỗi.

---

## 4. Cài đặt & chạy

Yêu cầu: **Python 3.10+**, **Node.js** (cho MCP Inspector).

```bash
# 1. Tạo virtual environment
python -m venv .venv
.venv\Scripts\activate            # Windows
# source .venv/bin/activate       # macOS / Linux

# 2. Cài dependencies
pip install -r requirements.txt

# 3. Tạo database + seed dữ liệu
python implementation/init_db.py
# -> Created database ... Row counts: {'students': 6, 'courses': 4, 'enrollments': 12}

# 4. Chạy MCP server (stdio)
python implementation/mcp_server.py
```

---

## 5. Verify & test

```bash
# Verification end-to-end (tự rebuild DB, in PASS/FAIL, exit 0 nếu pass hết)
python implementation/verify_server.py
# -> RESULT: 19 passed, 0 failed

# Unit + integration tests
python -m pytest -q
# -> 20 passed
```

`verify_server.py` kiểm tra: tool discovery, resource discovery, valid calls
(search/insert/aggregate đủ 5 metric + group_by), invalid calls trả structured error,
và đọc được cả 2 resources.

---

## 6. Test với MCP Inspector

MCP Inspector test tool **không cần LLM** — verify schema, output, error trước khi
gắn vào client thật.

```bash
npx -y @modelcontextprotocol/inspector .venv/Scripts/python.exe implementation/mcp_server.py
```

Các bước test và ảnh lưu trong `screenshots/`:

| Ảnh | Nội dung |
|-----|----------|
| `01-tools-list.png` | 3 tools + resource + resource template hiển thị, schema đúng |
| `02-search-call.png` | `search` table=students, filter cohort=A1 |
| `03-insert-call.png` | `insert` table=courses, values hợp lệ → trả inserted payload |
| `04-aggregate-call.png` | `aggregate` table=students, metric=avg, column=score, group_by=cohort |
| `05-error-case.png` | `search` table=ghost → structured error `unknown_table` |
| `06-resource-schema.png` | Đọc `schema://database` và `schema://table/students` |

---

## 7. Tích hợp MCP Client

### Claude Code

File `.mcp.json` trong repo đã cấu hình sẵn server `sqlite-lab`. Sửa lại đường dẫn tuyệt đối
cho khớp máy, rồi Claude Code tự nạp khi mở thư mục này. Tham chiếu resource bằng
`@sqlite-lab:schema://database`.

```json
{
  "mcpServers": {
    "sqlite-lab": {
      "type": "stdio",
      "command": "<đường dẫn tuyệt đối .venv/Scripts/python.exe>",
      "args": ["<đường dẫn tuyệt đối implementation/mcp_server.py>"],
      "env": {}
    }
  }
}
```

### Codex (`~/.codex/config.toml`)

```toml
[mcp_servers.sqlite_lab]
command = "<abs path python>"
args = ["<abs path implementation/mcp_server.py>"]
```

### Gemini CLI

```bash
gemini mcp add sqlite-lab <abs path python> <abs path implementation/mcp_server.py> --description "SQLite lab FastMCP server" --timeout 10000
gemini mcp list   # -> sqlite-lab : Connected
```

**Demo:** prompt thử multi-tool — *"Dùng server sqlite-lab: tìm các sinh viên cohort A1,
thêm một course tên 'Compilers' 4 tín chỉ, rồi tính điểm trung bình theo cohort."*

**Demo video (~2 phút):** [cập nhật link sau khi quay]

---

## 8. Bonus — HTTP transport + bearer-token auth

`stdio` (local) không cần auth. Khi chạy HTTP remote, server yêu cầu header
`Authorization: Bearer <token>`.

```bash
set SQLITE_LAB_TOKEN=secret123        # Windows
python implementation/mcp_server.py --http
# -> HTTP server on http://127.0.0.1:8000 (bearer-token auth ON)
```

Kiểm tra:

```bash
curl -i http://127.0.0.1:8000/mcp/                                   # 401 Unauthorized
curl -i -H "Authorization: Bearer secret123" http://127.0.0.1:8000/mcp/   # qua được auth
```

Auth cài bằng **pure-ASGI middleware** (`BearerAuthMiddleware` trong `mcp_server.py`) —
không dùng `BaseHTTPMiddleware` của Starlette vì nó buffer response body, làm hỏng luồng
event stream của MCP. Nếu `SQLITE_LAB_TOKEN` không set, endpoint chạy không auth (chỉ dev).

---

## 9. Đối chiếu Rubric

| Hạng mục | Điểm | Đáp ứng |
|----------|------|---------|
| Server Foundation | 20 | `implementation/` sạch, tách `db.py`/`mcp_server.py`, `init_db.py` reproducible |
| Required Tools | 30 | `search` (filter+order+paging), `insert` (trả payload), `aggregate` (5 metric) |
| MCP Resources | 15 | `schema://database` + `schema://table/{table_name}` template |
| Safety & Error Handling | 15 | Validate table/column/operator/metric, parameterized SQL |
| Verification | 10 | `verify_server.py` + `pytest` (20 tests) |
| Client Integration & Demo | 10 | `.mcp.json` + hướng dẫn 3 client + screenshots + video |
| Bonus | +10 | HTTP transport + bearer-token auth |
