import json
import math
import os
from pathlib import Path

import streamlit as st
from dotenv import dotenv_values
from httpx import HTTPError
from postgrest.exceptions import APIError
from supabase import ClientOptions, SupabaseException, create_client


MODEL_ID = "BAAI/bge-small-zh-v1.5"
VECTOR_DIMENSIONS = 512
# 展示門檻需以實際客服問題調整。相似度不代表回答正確的機率。
MIN_SIMILARITY = 0.65
MAX_QUESTION_LENGTH = 500

PAGE_STYLE = """
<style>
.stApp {
    background: linear-gradient(135deg, #eef5ef 0%, #f7f5ee 52%, #eaf1ed 100%);
    color: #17231d;
    color-scheme: light;
}
[data-testid="stAppViewContainer"] { background: transparent; }
.stApp header[data-testid="stHeader"] { background: rgba(247, 249, 246, .88); }
[data-testid="stAppViewContainer"] .block-container {
    max-width: 56rem; padding-top: clamp(2.6rem, 8vw, 5.2rem); padding-bottom: 2.5rem;
}
.stApp p, .stApp label, [data-testid="stText"] { color: #17231d; }
.qa-hero {
    margin-bottom: 1.45rem; padding: clamp(1.35rem, 4vw, 2.35rem);
    background: linear-gradient(110deg, #153e32 10%, #21664d 100%);
    border: 1px solid #2e7257; border-radius: 1.5rem;
    box-shadow: 0 14px 34px #173b291a; color: #ffffff;
}
.qa-hero h1 { color: inherit; font-size: clamp(1.8rem, 5vw, 3rem); line-height: 1.2; padding: 0; }
.qa-hero p { color: #e7f3eb; font-size: 1rem; line-height: 1.65; margin: .85rem 0 0; }
[data-testid="stChatMessage"] {
    width: fit-content; max-width: 90%; background: #ffffff; color: #17231d;
    border: 1px solid #c8d5cc; border-radius: 1.05rem 1.05rem 1.05rem .35rem;
    box-shadow: 0 5px 16px #193b2a0d;
}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
    align-self: flex-end; margin-left: auto; flex-direction: row-reverse;
    background: #e5f1e8; border-color: #a9c3af; border-radius: 1.05rem 1.05rem .35rem 1.05rem;
}
[data-testid="stChatMessage"] [data-testid="stText"] {
    color: #17231d; line-height: 1.7; overflow-wrap: anywhere; white-space: pre-wrap;
}
[data-testid="stForm"] {
    background: #ffffff; border: 1px solid #c8d5cc; padding: 1.15rem; border-radius: 1rem;
    box-shadow: 0 8px 24px #193b2a0d;
}
[data-testid="stForm"] label p { color: #17231d; font-weight: 650; }
[data-testid="stForm"] textarea {
    background: #ffffff; color: #17231d; border: 1px solid #879b8d; border-radius: .7rem;
}
[data-testid="stForm"] textarea::placeholder { color: #52645a; opacity: 1; }
[data-testid="stForm"] textarea:focus { border-color: #176246; box-shadow: 0 0 0 .16rem #1762462b; }
[data-testid="stFormSubmitButton"] button {
    color: #ffffff; background: #176246; border-color: #176246; font-weight: 700;
    border-radius: .7rem; min-height: 2.8rem;
}
[data-testid="stFormSubmitButton"] button:hover { color: #ffffff; background: #124f39; border-color: #124f39; }
[data-testid="stFormSubmitButton"] button:focus-visible { outline: 3px solid #82b69a; outline-offset: 2px; }
.qa-reminder {
    margin-top: 1rem; padding: .9rem 1.1rem; color: #35483b;
    border-top: 1px solid #b8c9bd; font-size: .95rem; line-height: 1.6;
}
.qa-reminder strong { color: #17231d; }
</style>
"""


def read_settings() -> tuple[str, str]:
    # 每次重新執行時讀取 .env，部署也可直接使用伺服器環境變數。
    settings = dotenv_values(Path(__file__).with_name(".env"), encoding="utf-8-sig")
    try:
        secrets = st.secrets
    except Exception:
        secrets = {}
    return (
        (
            os.getenv("SUPABASE_URL")
            or settings.get("SUPABASE_URL")
            or secrets.get("SUPABASE_URL")
            or ""
        ).strip(),
        (
            os.getenv("SUPABASE_SERVER_KEY")
            or os.getenv("SUPABASE_SECRET_KEY")
            or settings.get("SUPABASE_SERVER_KEY")
            or settings.get("SUPABASE_SECRET_KEY")
            or secrets.get("SUPABASE_SERVER_KEY")
            or secrets.get("SUPABASE_SECRET_KEY")
            or ""
        ).strip(),
    )


@st.cache_resource(show_spinner=False)
def load_model():
    # 等到第一次查詢才載入模型。使用者送出的文字在 Streamlit 伺服器轉成向量。
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(MODEL_ID, device="cpu")


def encode_question(question: str) -> list[float]:
    # 比照 qa_512.sql。問題轉小寫、維持 512 維並進行 L2 正規化。
    embedding = load_model().encode(
        question.strip().lower(), normalize_embeddings=True, show_progress_bar=False
    ).tolist()
    if len(embedding) != VECTOR_DIMENSIONS or any(not math.isfinite(value) for value in embedding):
        raise ValueError("Invalid query embedding")
    return embedding


def search_answer(url: str, key: str, embedding: list[float]) -> dict | None:
    # 使用伺服器端 RPC。Supabase 只收到查詢向量，回傳一筆原始問答。
    options = ClientOptions(postgrest_client_timeout=12, postgrest_client_retry=False)
    client = create_client(url, key, options=options)
    response = client.rpc(
        "match_qa_512",
        {"query_embedding": json.dumps(embedding, separators=(",", ":"))},
    ).execute()
    return response.data[0] if response.data else None


def answer_question(question: str, url: str, key: str) -> str:
    if not url or not key:
        return "客服尚未完成資料庫設定。請在伺服器設定 SUPABASE_URL 和 SUPABASE_SERVER_KEY。"
    try:
        embedding = encode_question(question)
    except Exception:
        # 模型與下載錯誤可能包含系統路徑。對話只顯示可操作的說明。
        return "暫時無法載入向量模型。請確認套件已安裝、伺服器可連線至 Hugging Face，再試一次。"

    try:
        match = search_answer(url, key, embedding)
    except APIError as error:
        if error.code == "PGRST202":
            return "Supabase 找不到向量查詢函式。請確認已在 SQL Editor 執行 match_qa_512.sql。"
        if error.code == "42501":
            return "客服目前無法讀取知識庫。請確認使用伺服器端金鑰，並檢查查詢函式權限。"
        return "知識庫查詢失敗。請確認 Supabase 專案網址、金鑰與函式設定。"
    except (HTTPError, SupabaseException, ValueError):
        return "暫時無法連線到知識庫。請檢查伺服器端 Supabase 設定與網路。"

    if match is None or match["similarity"] is None or match["similarity"] < MIN_SIMILARITY:
        return "目前找不到足夠相關的答案。你可以補充咖啡機型號、操作步驟或遇到的現象。"
    return f'{match["answer"]}\n\n知識庫中的原問題\n{match["question"]}'


def main():
    st.set_page_config(page_title="AI 線上客服系統", page_icon="☕", layout="centered")
    st.html(PAGE_STYLE)
    st.html("""
        <section class="qa-hero">
            <h1>AI 線上客服系統</h1>
            <p>輸入 Espresso 咖啡機操作、清潔或故障排除的問題，系統會從問答知識庫找出相關答案。</p>
        </section>
    """)

    # 對話保存在各自的瀏覽器工作階段，Streamlit 重新執行時不會消失。
    if "messages" not in st.session_state:
        st.session_state.messages = [
            ("assistant", "你好！你可以問我「如何清潔沖煮頭？」或描述操作時遇到的問題。")
        ]
    conversation = st.container()
    with st.form("query_form", clear_on_submit=True):
        question = st.text_area(
            "你的問題",
            placeholder="為什麼萃取時出水很慢？",
            max_chars=MAX_QUESTION_LENGTH,
            height=96,
        )
        submitted = st.form_submit_button("送出查詢", type="primary")

    with conversation:
        for role, message in st.session_state.messages:
            with st.chat_message(role):
                st.text(message)

        if submitted:
            question = question.strip()
            if not question:
                st.warning("請先輸入想查詢的問題。")
            else:
                with st.chat_message("user"):
                    st.text(question)
                with st.chat_message("assistant"):
                    with st.spinner("正在搜尋相關問答…"):
                        reply = answer_question(question, *read_settings())
                    st.text(reply)
                st.session_state.messages.extend([("user", question), ("assistant", reply)])

    st.html("""
        <footer class="qa-reminder">
            <strong>使用提醒</strong>　此模型僅供教學展示。實際操作或維修請以產品手冊為準。
        </footer>
    """)


if __name__ == "__main__":
    main()
