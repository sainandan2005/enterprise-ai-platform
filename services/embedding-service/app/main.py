"""Embedding service: isolated BGE embedding inference behind a small HTTP API."""
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

model = None
model_dimension = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global model, model_dimension
    from sentence_transformers import SentenceTransformer

    model_name = os.getenv("EMBEDDING_MODEL_NAME", "BAAI/bge-small-en-v1.5")
    device = os.getenv("EMBEDDING_DEVICE", "cpu")
    model = SentenceTransformer(model_name, device=device)
    # Cache the true dimension once at startup instead of probing per request.
    model_dimension = int(model.get_sentence_embedding_dimension())
    yield


app = FastAPI(title="Embedding Service", lifespan=lifespan)


class EmbedRequest(BaseModel):
    texts: list[str]


class EmbedResponse(BaseModel):
    embeddings: list[list[float]]
    model: str
    dimension: int


@app.get("/health")
def health():
    return {
        "status": "ok",
        "model_loaded": model is not None,
        "service": "embedding-service",
        "dimension": model_dimension,
    }


@app.post("/embed", response_model=EmbedResponse)
def embed(req: EmbedRequest):
    if model is None:
        raise HTTPException(status_code=503, detail="Model not loaded")
    if not req.texts:
        raise HTTPException(status_code=422, detail="texts must be a non-empty list")
    vectors = model.encode(req.texts, normalize_embeddings=True)
    return EmbedResponse(
        embeddings=[v.tolist() for v in vectors],
        model=os.getenv("EMBEDDING_MODEL_NAME", "BAAI/bge-small-en-v1.5"),
        dimension=len(vectors[0]),
    )
