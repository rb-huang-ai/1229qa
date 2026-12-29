# AI 線上客服系統

用自然語言查詢 Espresso 咖啡機的操作、清潔和故障排除。Streamlit 將問題轉為 512 維向量，在 Supabase 的 `public.qa_512` 中比對，並在聊天視窗顯示最相關的現有答案。

## 1. 準備 Supabase

1. 如果專案已有 `public.qa_512` 且資料已匯入，可直接進行下一步。首次匯入時，請在 Supabase **SQL Editor** 依序執行 `qa_512_parts/01_qa_512.sql` 到 `09_qa_512.sql`。
2. 在同一個 **SQL Editor** 執行 [match_qa_512.sql](match_qa_512.sql)，建立向量搜尋函式。SQL 將函式的執行權限授予 `service_role`，並保留資料表的 RLS。
3. 從 Supabase 專案取得 **Project URL** 和 **Secret key**（`sb_secret_…`）。在專案根目錄的 `.env` 加入下列設定，並換成你的實際值。已有 `SUPABASE_URL` 時，補上 `SUPABASE_SERVER_KEY` 即可。

```dotenv
SUPABASE_URL=https://YOUR_PROJECT_REF.supabase.co
SUPABASE_SERVER_KEY=sb_secret_YOUR_KEY
```

For Streamlit Community Cloud, add `SUPABASE_URL` and `SUPABASE_SERVER_KEY` (or `SUPABASE_SECRET_KEY`) under the app's **Settings → Secrets**. The app reads those keys from `st.secrets` as well as from server environment variables and `.env`.

`SUPABASE_KEY` 是現有測試頁面和 CLI 的設定。Streamlit 使用獨立的 `SUPABASE_SERVER_KEY`，只在伺服器端讀取。請將 Secret key 存放在本機 `.env` 或部署環境的機密設定，避免提交到版本控制。此展示 app 可向每位能開啟頁面的訪客回傳匹配的客服問答。若內容僅供內部使用，請將頁面置於有存取控制的環境。[Supabase API 金鑰說明](https://supabase.com/docs/guides/getting-started/api-keys)

## 2. 安裝並啟動

使用 Python 3.11。若專案已有 `.venv`，從第二行開始執行。在 Windows PowerShell 進入專案目錄後執行：

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run main.py --server.address 127.0.0.1
```

開啟 [本機客服頁面](http://127.0.0.1:8501/)，輸入問題並點選 **送出查詢**。保持啟動指令所在的終端機開啟。第一次查詢時，伺服器會從 Hugging Face 下載模型，因此需要網路連線，後續會使用快取。

## 3. 查詢流程

1. `main.py` 去除問題前後空白並轉成小寫，以 [BAAI/bge-small-zh-v1.5](https://huggingface.co/BAAI/bge-small-zh-v1.5) 產生 512 維向量，並做 L2 正規化，與 `qa_512.sql` 記錄的前處理一致。
2. Streamlit 將向量傳給 Supabase 的 `match_qa_512` 函式。函式以 pgvector 餘弦距離排序，取最接近的一筆。
3. 相似度達到 `main.py` 的 `MIN_SIMILARITY`（初始值 0.65）時，顯示原始答案與對應問題。若沒有匹配，介面會請使用者補充資訊。門檻可用實際客服問題驗證後再調整。

## 排查方式

| 頁面訊息 | 檢查項目 |
| --- | --- |
| 客服尚未完成資料庫設定 | 確認 `.env` 內已設定 `SUPABASE_URL` 和 `SUPABASE_SERVER_KEY`。 |
| 找不到向量查詢函式 | 確認專案已匯入資料表，並執行 `match_qa_512.sql`。 |
| 無法讀取知識庫 | 確認使用同一專案的 Secret key，並確認 SQL 已授予 `service_role` 所需權限。 |
| 無法載入向量模型 | 確認套件已安裝，並檢查伺服器能否連線至 Hugging Face。 |

**使用提醒**　此模型僅供教學展示。實際操作或維修請以產品手冊為準。
