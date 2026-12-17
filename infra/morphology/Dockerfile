# Linux amd64, upstream Dify API 1.9.2
FROM langgenius/dify-api:1.9.2@sha256:08b7c098ea86cea9a0da84487c628500cd81ec61155b50fbd2e38a533bdc71e6
COPY requirements.txt /tmp/rag006-requirements.txt
RUN uv pip install --python /app/api/.venv/bin/python -r /tmp/rag006-requirements.txt && uv pip check --python /app/api/.venv/bin/python
COPY handler.py /app/api/core/rag/datasource/keyword/jieba/jieba_keyword_table_handler.py
COPY NOTICE.md /app/api/rag006-NOTICE.md
RUN python -c "from core.rag.datasource.keyword.jieba.jieba_keyword_table_handler import JiebaKeywordTableHandler as H; assert H().extract_keywords('ошибок TEST-101') == {'ошибка','ошибок','test-101'}"
