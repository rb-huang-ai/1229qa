BEGIN;

-- 比較資料表中已存在的向量，回傳餘弦相似度最高的一筆。
CREATE OR REPLACE FUNCTION public.match_qa_512(query_embedding extensions.vector(512))
RETURNS TABLE (id bigint, question text, answer text, similarity double precision)
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = pg_catalog, extensions
AS $$
    SELECT qa.id, qa.question, qa.answer,
           1 - (qa.embedding <=> query_embedding) AS similarity
    FROM public.qa_512 AS qa
    ORDER BY qa.embedding <=> query_embedding, qa.id
    LIMIT 1;
$$;

-- Streamlit 由伺服器端呼叫 RPC。保留資料表原有的 RLS。
REVOKE EXECUTE ON FUNCTION public.match_qa_512(extensions.vector) FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.qa_512 TO service_role;
GRANT EXECUTE ON FUNCTION public.match_qa_512(extensions.vector) TO service_role;

NOTIFY pgrst, 'reload schema';
COMMIT;
