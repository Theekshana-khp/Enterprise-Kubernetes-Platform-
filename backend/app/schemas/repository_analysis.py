from pydantic import BaseModel, Field


class BranchSelectionRequest(BaseModel):
    branch_name: str = Field(min_length=1, max_length=255)


class AnalysisStartResponse(BaseModel):
    id: int
    status: str

