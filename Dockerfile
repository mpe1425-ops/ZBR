FROM python:3.12-slim
WORKDIR /app
RUN pip install openpyxl lxml defusedxml Pillow --no-cache-dir 'cryptography>=44' 'fastapi>=0.115,<1' 'uvicorn>=0.34,<1' 'psycopg[binary]>=3.2,<4'
COPY web/ ./web/
COPY server.py seed.json azs_migrate.py azs_bank_check.py azs_attempts.py azs_rewards.py azs_achievements.py azs_levels.py azs_bank_admin.py azs_edit.py azs_learning.py ./
COPY migrations/ ./migrations/
COPY azs_preview/ ./azs_preview/
USER 10001:10001
CMD ["python","-B","-m","uvicorn","server:app","--host","0.0.0.0","--port","8000"]
