import argparse
import json
import math
import os
from pathlib import Path

from dotenv import load_dotenv
from httpx import HTTPError
from postgrest.exceptions import APIError
from supabase import Client, SupabaseException, create_client


TABLE = "qa_512"
COLUMNS = "id,question,answer"
EMBEDDING_DIMENSIONS = 512


def read_embedding(path: str) -> str:
    try:
        values = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if (
            not isinstance(values, list)
            or len(values) != EMBEDDING_DIMENSIONS
            or any(type(value) not in (int, float) or not math.isfinite(value) for value in values)
        ):
            raise ValueError
    except (OSError, ValueError, OverflowError):
        raise argparse.ArgumentTypeError(
            f"向量文件必須是含有 {EMBEDDING_DIMENSIONS} 個有限數值的 JSON 陣列。"
        ) from None
    return json.dumps(values, separators=(",", ":"))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="讀取、新增或修改 Supabase 的 public.qa_512。")
    commands = parser.add_subparsers(dest="command", required=True)

    read = commands.add_parser("read", help="讀取問答")
    read.add_argument("--id", type=int)
    read.add_argument("--limit", type=int, default=10)

    insert = commands.add_parser("insert", help="新增一筆問答")
    insert.add_argument("--id", type=int, required=True)
    insert.add_argument("--question", required=True)
    insert.add_argument("--answer", required=True)
    insert.add_argument("--embedding-file", dest="embedding", type=read_embedding, required=True)

    update = commands.add_parser("update", help="依 ID 修改一筆問答")
    update.add_argument("--id", type=int, required=True)
    update.add_argument("--question")
    update.add_argument("--answer")
    update.add_argument("--embedding-file", dest="embedding", type=read_embedding)

    args = parser.parse_args()
    if args.command == "read" and not 1 <= args.limit <= 100:
        read.error("--limit 必須介於 1 和 100。")
    if args.command == "update":
        if args.question is None and args.answer is None and args.embedding is None:
            update.error("請提供至少一個要修改的欄位。")
        if args.question is not None and args.embedding is None:
            update.error("修改問題時，請用 --embedding-file 同時更新向量。")
    return args


def execute(client: Client, args: argparse.Namespace) -> list[dict]:
    table = client.table(TABLE)
    if args.command == "read":
        query = table.select(COLUMNS)
        if args.id is not None:
            return query.eq("id", args.id).limit(1).execute().data
        return query.order("id").limit(args.limit).execute().data

    values = {
        field: getattr(args, field)
        for field in ("question", "answer", "embedding")
        if getattr(args, field) is not None
    }
    if args.command == "insert":
        return table.insert({"id": args.id, **values}).select(COLUMNS).execute().data
    return table.update(values).eq("id", args.id).select(COLUMNS).execute().data


def main() -> None:
    args = parse_args()
    load_dotenv(Path(__file__).with_name(".env"), encoding="utf-8-sig")
    url = os.getenv("SUPABASE_URL", "").strip()
    key = os.getenv("SUPABASE_KEY", "").strip()
    if not url or not key:
        raise SystemExit("請在 .env 設定 SUPABASE_URL 和 SUPABASE_KEY。")

    try:
        client = create_client(url, key)
    except (SupabaseException, ValueError, HTTPError):
        raise SystemExit("無法初始化 Supabase，請檢查網址與金鑰設定。") from None

    try:
        rows = execute(client, args)
    except APIError as error:
        hint = {
            "23505": "這個 ID 已存在。",
            "42501": "請檢查資料表權限與 RLS 政策。",
            "PGRST205": "請確認 public.qa_512 已匯入並開放給 Data API。",
        }.get(error.code, "請檢查 Supabase 金鑰與資料表設定。")
        raise SystemExit(f"Supabase 查詢失敗。{hint}") from None
    except HTTPError:
        raise SystemExit("無法連線到 Supabase，請檢查專案網址與網路。") from None

    if args.command == "update" and not rows:
        raise SystemExit("沒有資料被修改。請檢查 ID 是否存在，以及目前角色的讀取與修改權限。")
    print(json.dumps(rows, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
