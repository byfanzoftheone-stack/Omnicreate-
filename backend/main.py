from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ValidationError

try:
    from backend.agents.auditor_agent import validate_output
    from backend.agents.input_agent import process_input
    from backend.agents.processor_agent import run_generation
except ImportError:
    from agents.auditor_agent import validate_output
    from agents.input_agent import process_input
    from agents.processor_agent import run_generation

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class GenerateMusicRequest(BaseModel):
    style: str = Field(..., min_length=1, max_length=120)


class GenerateMusicResponse(BaseModel):
    track_id: str = Field(..., min_length=1)
    status: Literal["completed"]
    style: str = Field(..., min_length=1)
    audio_url: str = Field(..., min_length=1)
    cost: float = Field(..., ge=0)
    monetized: bool


@app.post("/api/generate-music", response_model=GenerateMusicResponse)
async def generate_music(payload: GenerateMusicRequest) -> GenerateMusicResponse:
    data, error = process_input(payload.model_dump())
    if error:
        raise HTTPException(status_code=422, detail=error)

    result = run_generation(data)
    valid, audit_error = validate_output(result)
    if not valid:
        raise HTTPException(status_code=500, detail=audit_error)

    try:
        return GenerateMusicResponse.model_validate(result)
    except ValidationError as exc:
        raise HTTPException(
            status_code=500,
            detail="Generation output failed contract validation",
        ) from exc


@app.get("/health")
def health():
    return {"status": "ok"}
