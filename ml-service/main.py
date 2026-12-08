from __future__ import annotations
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

load_dotenv()

# Suppress LightGBM verbose stderr during model loading
os.environ.setdefault("LIGHTGBM_VERBOSITY", "-1")

from app.schemas import (
    BatchPredictionRequest,
    BatchPredictionResponse,
    HealthResponse,
    MetricsResponse,
    PredictionRequest,
    PredictionResult,
)
from app.metrics import metrics_collector

logging.basicConfig(level=os.getenv("ML_LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)

ML_MODEL_DIR          = os.getenv("ML_MODEL_DIR",          "./models")
PHARMACY_MODEL_DIR    = os.getenv("PHARMACY_MODEL_DIR",    "./models/pharmacy")
TRAINING_ENABLED      = os.getenv("TRAINING_ENABLED", "false").lower() == "true"

# Model state machine: "not_loaded" | "loading" | "ready"
_model_state: str = "not_loaded"
_model_metadata: dict = {}

# Pharmacy model — loaded opportunistically; predictions fall back to
# engineering predictor (rule-based band) when not available.
_pharmacy_model_state: str = "not_loaded"
_pharmacy_model_metadata: dict = {}


def _load_metadata(model_dir: str = ML_MODEL_DIR) -> dict:
    path = Path(model_dir) / "model_metadata.json"
    if path.exists():
        with open(path) as f:
            return json.load(f)
    return {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _model_state, _model_metadata
    global _pharmacy_model_state, _pharmacy_model_metadata

    import asyncio
    import threading

    def _load_engineering_model():
        global _model_state, _model_metadata
        try:
            logger.info("Background: loading engineering model from %s ...", ML_MODEL_DIR)
            from app.predictor import predictor
            predictor.load_artifacts(ML_MODEL_DIR)
            _model_metadata = _load_metadata(ML_MODEL_DIR)
            _model_state = "ready"
            version = _model_metadata.get("model_version", "unknown")
            metrics_collector.set_model_version(version)
            logger.info("Background: engineering model ready (version=%s)", version)
        except Exception as e:
            logger.warning("Background: engineering model load failed: %s", e)
            _model_state = "not_loaded"

    def _load_pharmacy_model():
        global _pharmacy_model_state, _pharmacy_model_metadata
        try:
            logger.info("Background: loading pharmacy model from %s ...", PHARMACY_MODEL_DIR)
            from app.predictor import pharmacy_predictor
            pharmacy_predictor.load_artifacts(PHARMACY_MODEL_DIR)
            _pharmacy_model_metadata = _load_metadata(PHARMACY_MODEL_DIR)
            _pharmacy_model_state = "ready"
            pversion = _pharmacy_model_metadata.get("model_version", "unknown")
            logger.info("Background: pharmacy model ready (version=%s)", pversion)
        except Exception as e:
            logger.warning("Background: pharmacy model load failed: %s", e)
            _pharmacy_model_state = "not_loaded"

    # Start model loading in background threads — service responds to health
    # checks immediately while models load.  LightGBM text-format models on
    # 4.x are very slow; binary models load in <1s.
    t_eng    = threading.Thread(target=_load_engineering_model, daemon=True, name="eng-model-loader")
    t_pharma = threading.Thread(target=_load_pharmacy_model,    daemon=True, name="pharma-model-loader")
    t_eng.start()
    t_pharma.start()
    logger.info("Service started — models loading in background threads")

    yield

    # On shutdown, wait up to 5 s for loaders to finish cleanly
    t_eng.join(timeout=5)
    t_pharma.join(timeout=5)


app = FastAPI(title="UniScout ML Service", version="1.0.0", lifespan=lifespan)


@app.get("/")
def root():
    return {"service": "UniScout ML Service", "status": "running", "docs": "/docs", "health": "/health"}


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@app.api_route("/health", methods=["GET", "HEAD"], response_model=HealthResponse)
def health():
    return HealthResponse(
        status="ok" if _model_state == "ready" else "degraded",
        model_loaded=_model_state == "ready",
        model_state=_model_state,
        model_version=_model_metadata.get("model_version"),
        training_date=_model_metadata.get("training_date"),
        validation_mae=_model_metadata.get("validation_mae"),
        ready_for_predictions=_model_state == "ready",
        pharmacy_model_loaded=_pharmacy_model_state == "ready",
        pharmacy_model_version=_pharmacy_model_metadata.get("model_version"),
    )


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

@app.get("/metrics", response_model=MetricsResponse)
def get_metrics():
    return metrics_collector.get_metrics()


# ---------------------------------------------------------------------------
# Predict (single)
# ---------------------------------------------------------------------------

@app.post("/api/predict", response_model=PredictionResult)
def predict(
    request: PredictionRequest,
    x_request_id: str | None = Header(default=None),
):
    is_pharma = (request.exam_type or "").lower() in ("pharma", "pharmacy", "bpharma", "dpharma")

    if is_pharma:
        if _pharmacy_model_state != "ready":
            raise HTTPException(
                status_code=503,
                detail="Pharmacy model not loaded. Run train_pharmacy.py first.",
            )
        from app.predictor import pharmacy_predictor
        return pharmacy_predictor.predict(request, request_id=x_request_id)

    if _model_state != "ready":
        raise HTTPException(
            status_code=503,
            detail="Model is currently being retrained. Please retry shortly."
            if _model_state == "loading"
            else "Model artifacts not loaded. Trigger POST /api/train first.",
        )
    from app.predictor import predictor
    return predictor.predict(request, request_id=x_request_id)


# ---------------------------------------------------------------------------
# Predict (batch)
# ---------------------------------------------------------------------------

@app.post("/api/predict-batch", response_model=BatchPredictionResponse)
def predict_batch(
    body: BatchPredictionRequest,
    x_request_id: str | None = Header(default=None),
):
    # Split by exam_type — route pharmacy items to pharmacy_predictor
    # Engineering items (and any unrecognised type) go to the main predictor.
    pharma_flags = [
        (r.exam_type or "").lower() in ("pharma", "pharmacy", "bpharma", "dpharma")
        for r in body.requests
    ]
    has_pharma = any(pharma_flags)
    has_engg   = not all(pharma_flags)

    if has_engg and _model_state != "ready":
        raise HTTPException(
            status_code=503,
            detail="Model is currently being retrained. Please retry shortly."
            if _model_state == "loading"
            else "Model artifacts not loaded. Trigger POST /api/train first.",
        )
    if has_pharma and _pharmacy_model_state != "ready":
        raise HTTPException(
            status_code=503,
            detail="Pharmacy model not loaded. Run train_pharmacy.py first.",
        )

    from app.predictor import predictor, pharmacy_predictor

    # Route each request to the correct predictor, preserve order
    results = [None] * len(body.requests)
    engg_indices   = [i for i, f in enumerate(pharma_flags) if not f]
    pharma_indices = [i for i, f in enumerate(pharma_flags) if f]

    if engg_indices:
        engg_reqs = [body.requests[i] for i in engg_indices]
        engg_results = predictor.predict_batch(engg_reqs, request_id=x_request_id)
        for idx, res in zip(engg_indices, engg_results):
            results[idx] = res

    if pharma_indices:
        pharma_reqs = [body.requests[i] for i in pharma_indices]
        pharma_results = pharmacy_predictor.predict_batch(pharma_reqs, request_id=x_request_id)
        for idx, res in zip(pharma_indices, pharma_results):
            results[idx] = res

    return BatchPredictionResponse(results=results)


# ---------------------------------------------------------------------------
# Train
# ---------------------------------------------------------------------------

@app.post("/api/train", status_code=202)
def train(background_tasks: BackgroundTasks):
    global _model_state
    if not TRAINING_ENABLED:
        raise HTTPException(status_code=403, detail="Training is disabled in production. Run train.py locally.")
    if _model_state == "loading":
        raise HTTPException(status_code=409, detail="Training job already in progress.")

    import datetime
    job_id = f"train_{datetime.datetime.utcnow().strftime('%Y%m%d_%H%M%S')}"
    _model_state = "loading"
    background_tasks.add_task(_run_training, job_id)
    return {"job_id": job_id, "status": "accepted"}


@app.post("/api/train-pharmacy", status_code=202)
def train_pharmacy(background_tasks: BackgroundTasks):
    global _pharmacy_model_state
    if not TRAINING_ENABLED:
        raise HTTPException(status_code=403, detail="Training is disabled in production. Run train_pharmacy.py locally.")
    if _pharmacy_model_state == "loading":
        raise HTTPException(status_code=409, detail="Pharmacy training job already in progress.")

    import datetime
    job_id = f"train_pharma_{datetime.datetime.utcnow().strftime('%Y%m%d_%H%M%S')}"
    _pharmacy_model_state = "loading"
    background_tasks.add_task(_run_pharmacy_training, job_id)
    return {"job_id": job_id, "status": "accepted"}


def _run_training(job_id: str) -> None:
    global _model_state, _model_metadata
    try:
        from app.data_loader import DataLoader
        from app.feature_engineer import FeatureEngineer
        from app.trainer import Trainer

        data_dir = os.getenv("ML_DATA_DIR", "./data")
        loader = DataLoader()
        df = loader.load(data_dir)
        fe = FeatureEngineer()
        df_feat = fe.fit_transform(df)
        trainer = Trainer()
        trainer.train(df_feat, ML_MODEL_DIR)

        from app.predictor import predictor
        predictor.load_artifacts(ML_MODEL_DIR)
        _model_metadata = _load_metadata(ML_MODEL_DIR)
        version = _model_metadata.get("model_version", "unknown")
        metrics_collector.set_model_version(version)
        _model_state = "ready"
        logger.info(f"Training complete: job_id={job_id}, version={version}")
    except Exception as e:
        _model_state = "not_loaded"
        logger.error(f"Training failed: job_id={job_id}, error={e}", exc_info=True)


def _run_pharmacy_training(job_id: str) -> None:
    global _pharmacy_model_state, _pharmacy_model_metadata
    try:
        from app.pharmacy_data_loader import PharmacyDataLoader
        from app.feature_engineer import FeatureEngineer
        from app.trainer import Trainer

        data_dir = os.getenv("PHARMACY_DATA_DIR", "../backend-mhtcet/data")
        loader = PharmacyDataLoader()
        df = loader.load(data_dir)
        fe = FeatureEngineer(scaler_path=f"{PHARMACY_MODEL_DIR}/feature_scaler.pkl")
        df_feat = fe.fit_transform(df)
        trainer = Trainer()
        trainer.train(df_feat, PHARMACY_MODEL_DIR)

        from app.predictor import pharmacy_predictor
        pharmacy_predictor.load_artifacts(PHARMACY_MODEL_DIR)
        _pharmacy_model_metadata = _load_metadata(PHARMACY_MODEL_DIR)
        pversion = _pharmacy_model_metadata.get("model_version", "unknown")
        _pharmacy_model_state = "ready"
        logger.info(f"Pharmacy training complete: job_id={job_id}, version={pversion}")
    except Exception as e:
        _pharmacy_model_state = "not_loaded"
        logger.error(f"Pharmacy training failed: job_id={job_id}, error={e}", exc_info=True)


if __name__ == "__main__":
    import uvicorn
    # Railway injects PORT; fall back to ML_SERVICE_PORT then 8000
    port = int(os.getenv("PORT", os.getenv("ML_SERVICE_PORT", "8000")))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=False)
