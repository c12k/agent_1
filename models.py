from typing import Literal
from pydantic import BaseModel


class QueryResponse(BaseModel):
    type: Literal["Content", "Error", "Final"] = "Content"
    content: str
    thinking: str = "No thinking process captured"
    metadata: dict = {
        "tokens_used": "Unknown",
        "model": "Unknown",
        "response_time": "Unknown",
        "query_text": "Unknown",
    }


class ErrorResponse(QueryResponse):
    type: Literal["Content", "Error"] = "Error" 