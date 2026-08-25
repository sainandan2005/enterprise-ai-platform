"""Reranker service: cross-encoder reranking behind a small HTTP API."""
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

model = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global model
    from sentence_transformers import CrossEncoder

    model_name = os.getenv("RERANKER_MODEL_NAME", "BAAI/bge-reranker-base")
    device = os.getenv("RERANKER_DEVICE", "cpu")
    model = CrossEncoder(model_name, device=device, max_length=512)
    yield


app = FastAPI(title="Reranker Service", lifespan=lifespan)


class RerankRequest(BaseModel):
    query: str
    candidates: list[str]


class ScoredCandidate(BaseModel):
    index: int
    score: float


class RerankResponse(BaseModel):
    results: list[ScoredCandidate]
    model: str


@app.get("/health")
def health():
    return {"status": "ok", "model_loaded": model is not None, "service": "reranker-service"}


@app.post("/rerank", response_model=RerankResponse)
def rerank(req: RerankRequest):
    if model is None:
        raise HTTPException(status_code=503, detail="Model not loaded")
    if not req.candidates:
        return RerankResponse(results=[], model=os.getenv("RERANKER_MODEL_NAME", ""))
    pairs = [[req.query, c] for c in req.candidates]
    scores = model.predict(pairs)
    scored = [ScoredCandidate(index=i, score=float(s)) for i, s in enumerate(scores)]
    scored.sort(key=lambda x: x.score, reverse=True)
    return RerankResponse(results=scored, model=os.getenv("RERANKER_MODEL_NAME", ""))
