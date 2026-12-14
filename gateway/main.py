import logging
import os
import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

CATALOG_URL = os.getenv("CATALOG_URL", "http://catalog:8000")
logger = logging.getLogger("uvicorn.error")
app = FastAPI()


class ItemIn(BaseModel):
    name: str = Field(min_length=3, max_length=100)
    quantity: int = Field(ge=0)

class ItemPatch(BaseModel):
    quantity: int = Field(ge=0)


async def forward(method, path, payload=None):
    try:
        timeout = httpx.Timeout(5.0, connect=2.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.request(
                method, CATALOG_URL + path, json=payload
            )
    except httpx.ConnectTimeout:
        logger.warning("catalog: connect timeout on %s %s", method, path)
        raise HTTPException(
            status_code=503,
            detail="Сервис каталога временно недоступен. Повторите запрос позже.",
        )
    except httpx.TimeoutException:
        logger.warning("catalog: timeout on %s %s", method, path)
        raise HTTPException(
            status_code=504,
            detail="Сервис каталога не ответил вовремя. Повторите запрос позже.",
        )
    except httpx.RequestError as error:
        logger.warning("catalog: unavailable on %s %s (%r)", method, path, error)
        raise HTTPException(
            status_code=503,
            detail="Сервис каталога временно недоступен. Повторите запрос позже.",
        )
    if response.status_code >= 500:
        logger.error("catalog: error %s on %s %s", response.status_code, method, path)
        raise HTTPException(
            status_code=502, detail="Сервис каталога вернул ошибку."
        )
    try:
        content = response.json()
    except ValueError:
        logger.error("catalog: not a JSON answer on %s %s", method, path)
        raise HTTPException(
            status_code=502, detail="Сервис каталога вернул некорректный ответ."
        )
    return JSONResponse(status_code=response.status_code, content=content)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/api/status")
async def status():
    result = {"gateway": "ok", "catalog": "ok", "database": "ok"}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=2.0)) as client:
            response = await client.get(CATALOG_URL + "/healthz")
        if response.status_code != 200:
            result["catalog"] = "error"
            result["database"] = "unknown"
    except httpx.RequestError:
        result["catalog"] = "unavailable"
        result["database"] = "unknown"
    if result["catalog"] != "ok":
        return JSONResponse(status_code=503, content=result)
    return result


@app.get("/api/items")
async def items(min_quantity: int | None = Query(default=None, ge=0)):
    path = "/items"
    if min_quantity is not None:
        path = f"/items?min_quantity={min_quantity}"
    return await forward("GET", path)


@app.post("/api/items")
async def add_item(item: ItemIn):
    return await forward("POST", "/items", item.model_dump())


@app.patch("/api/items/{item_id}")
async def update_item(item_id: int, item: ItemPatch):
    return await forward("PATCH", f"/items/{item_id}", item.model_dump())

