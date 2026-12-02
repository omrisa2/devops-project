import subprocess

from fastapi import FastAPI, HTTPException, Response, status

from app import storage
from app.models import Book, BookIn

app = FastAPI(title="Reading List API")


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/books", status_code=status.HTTP_201_CREATED)
def create_book(data: BookIn, response: Response) -> Book:
    book = storage.add(data)
    response.headers["Location"] = f"/books/{book.id}"
    return book


@app.get("/books")
def list_books() -> list[Book]:
    return storage.list_all()


@app.get("/books/{book_id}")
def read_book(book_id: int) -> Book:
    book = storage.get(book_id)
    if book is None:
        raise HTTPException(status_code=404, detail=f"book {book_id} was not found")
    return book


@app.put("/books/{book_id}")
def replace_book(book_id: int, data: BookIn) -> Book:
    book = storage.replace(book_id, data)
    if book is None:
        raise HTTPException(status_code=404, detail=f"book {book_id} was not found")
    return book


@app.delete("/books/{book_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_book(book_id: int) -> Response:
    if not storage.delete(book_id):
        raise HTTPException(status_code=404, detail=f"book {book_id} was not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# PLANTED FINDING (task 9, never merge): user input goes straight into a shell
# command, so ?host=x;rm -rf / would run a second command (command injection).
@app.get("/debug/ping")
def ping(host: str) -> dict[str, str]:
    result = subprocess.run(
        f"ping -c 1 {host}", check=False, shell=True, capture_output=True, text=True
    )
    return {"output": result.stdout}
