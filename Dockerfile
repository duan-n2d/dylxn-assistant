# Hugging Face Space (Docker SDK, CPU basic: 2 vCPU / 16 GB, free).
# The index is built at image build time from knowledge/, so the container starts ready.
FROM python:3.12-slim

RUN useradd -m -u 1000 user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    HF_HOME=/home/user/.cache/huggingface \
    PYTHONUNBUFFERED=1 \
    LLM_PROVIDER=openai
WORKDIR /home/user/app

# CPU-only torch keeps the image ~1 GB smaller than the default CUDA wheel.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu

COPY --chown=user pyproject.toml README.md ./
COPY --chown=user src ./src
RUN pip install --no-cache-dir .

COPY --chown=user knowledge ./knowledge
COPY --chown=user scripts/build_index.py ./scripts/build_index.py
RUN mkdir -p data && chown user data
USER user
RUN python scripts/build_index.py

EXPOSE 7860
CMD ["uvicorn", "de_assistant.api.main:app", "--host", "0.0.0.0", "--port", "7860"]
