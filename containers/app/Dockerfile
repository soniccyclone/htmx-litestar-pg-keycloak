FROM docker.io/library/python:3.14-slim-trixie
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY pyproject.toml README.md alembic.ini ./
COPY src ./src
COPY migrations ./migrations
COPY containers/app/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN pip install --no-cache-dir -e . && chmod +x /usr/local/bin/entrypoint.sh
EXPOSE 8000
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["litestar", "--app", "app.main:app_factory", "run", "--host", "0.0.0.0", "--port", "8000", "--reload"]
