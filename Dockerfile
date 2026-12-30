FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    GEMINI_MODEL=gemini-3.5-flash-lite \
    YOLO_MODEL_PATH=/opt/models/yolov8n.onnx

WORKDIR /app

COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt

RUN mkdir -p /opt/models && printf '%s\n' \
    'import pathlib, httpx' \
    'urls = ["https://huggingface.co/Kalray/yolov8/resolve/main/yolov8n.onnx", "https://huggingface.co/SpotLab/YOLOv8Detection/resolve/main/yolov8n.onnx"]' \
    'for u in urls:' \
    '    try:' \
    '        r = httpx.get(u, follow_redirects=True, timeout=120.0)' \
    '        if r.status_code == 200 and len(r.content) > 1_000_000:' \
    '            pathlib.Path("/opt/models/yolov8n.onnx").write_bytes(r.content)' \
    '            break' \
    '    except Exception:' \
    '        continue' \
    'else:' \
    '    raise RuntimeError("Failed to download yolov8n.onnx")' \
    | python -

COPY . /app/
RUN SECRET_KEY=build-only-not-a-secret python manage.py collectstatic --noinput

EXPOSE 8000

CMD ["sh", "-c", "python manage.py migrate --noinput && exec gunicorn smartclass.wsgi:application --bind 0.0.0.0:${PORT:-8000} --worker-class gthread --workers 3 --threads 16 --timeout 120"]
