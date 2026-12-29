import json
import os
import re
from html import escape
from http.client import HTTPSConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent
SCHEMA_FILE = ROOT / "qa_512_parts" / "01_qa_512.sql"


def read_local_schema():
    sql = SCHEMA_FILE.read_text(encoding="utf-8-sig")
    table = re.search(
        r"CREATE TABLE IF NOT EXISTS public\.qa_512\s*\((.*?)\n\);",
        sql,
        re.DOTALL,
    )
    if table is None:
        raise ValueError("SQL 中找不到 public.qa_512 的建表語句")

    columns = []
    for line in table[1].strip().splitlines():
        name, data_type, *constraints = line.strip().rstrip(",").split()
        constraint = " ".join(constraints)
        required = "NOT NULL" in constraint or "PRIMARY KEY" in constraint
        primary_key = "PRIMARY KEY" in constraint
        columns.append((name, data_type, "否" if required else "是", "是" if primary_key else "—"))
    return columns, "ENABLE ROW LEVEL SECURITY" in sql


def read_settings():
    settings = {}
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            name, separator, value = line.partition("=")
            if separator and name.strip() in {"SUPABASE_URL", "SUPABASE_KEY"}:
                settings[name.strip()] = value.strip().strip("\"'")
    return tuple(
        os.environ.get(name, settings.get(name, "")).strip()
        for name in ("SUPABASE_URL", "SUPABASE_KEY")
    )


def supabase_status():
    url, key = read_settings()
    if not url or not key:
        return "待設定", "請在 .env 填入 SUPABASE_URL 和 SUPABASE_KEY，再重新整理。", []

    try:
        project = urlsplit(url)
        if (
            project.scheme != "https"
            or not project.hostname
            or project.username
            or project.path not in ("", "/")
            or project.query
            or project.fragment
        ):
            return "設定無效", "SUPABASE_URL 應為 HTTPS 專案網址。", []

        headers = {"apikey": key, "Accept-Profile": "public"}
        if key.startswith("eyJ"):
            headers["Authorization"] = f"Bearer {key}"

        connection = HTTPSConnection(project.hostname, project.port, timeout=6)
        try:
            connection.request(
                "GET", "/rest/v1/qa_512?select=id,question,answer,embedding&limit=0", headers=headers
            )
            response = connection.getresponse()
            status = response.status
            if status != 200:
                return "查詢失敗", f"Supabase 回傳 HTTP {status}。請檢查專案設定、資料表及讀取權限。", []
            response.read()

            connection.request(
                "GET",
                "/rest/v1/",
                headers={**headers, "Accept": "application/openapi+json"},
            )
            response = connection.getresponse()
            if response.status == 200:
                try:
                    api_schema = json.loads(response.read())
                    table = api_schema.get("definitions", {}).get("qa_512", {})
                    columns = [
                        (name, field.get("format") or field.get("type") or "—")
                        for name, field in table.get("properties", {}).items()
                    ]
                except (ValueError, AttributeError):
                    columns = []
                if columns:
                    return "查詢成功", "Data API 接受四個欄位的查詢。下方列出 API 公開的欄位資訊。", columns
            return "查詢成功", "Data API 接受四個欄位的查詢，目前無法取得 OpenAPI 欄位資訊。", []
        finally:
            connection.close()
    except (OSError, HTTPException, ValueError):
        return "連線失敗", "請確認專案網址、API 金鑰與網路連線。", []


def render_rows(rows):
    return "".join(
        "<tr>" + "".join(f"<td>{escape(value)}</td>" for value in row) + "</tr>"
        for row in rows
    )


class SchemaPage(BaseHTTPRequestHandler):
    def do_GET(self):
        if urlsplit(self.path).path != "/":
            self.send_error(404)
            return

        columns, rls_enabled = read_local_schema()
        status, message, remote_columns = supabase_status()
        template = (ROOT / "test_qa_512.html").read_text(encoding="utf-8")
        remote_table = ""
        if remote_columns:
            remote_table = (
                "<h3>Data API 欄位</h3><table>"
                "<thead><tr><th scope=\"col\">欄位</th><th scope=\"col\">API 型別</th></tr></thead>"
                f"<tbody>{render_rows(remote_columns)}</tbody></table>"
            )
        page = (
            template.replace("{{ columns }}", render_rows(columns))
            .replace("{{ rls }}", "已啟用" if rls_enabled else "未啟用")
            .replace("{{ status }}", escape(status))
            .replace("{{ message }}", escape(message))
            .replace("{{ remote_table }}", remote_table)
            .encode("utf-8")
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(page)


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 8765), SchemaPage) as server:
        print("QA schema test: http://127.0.0.1:8765/", flush=True)
        server.serve_forever()
