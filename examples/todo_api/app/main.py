"""Sample API for exercising EmberForge. It contains two deliberate bugs:

1. GET /todos/{todo_id} returns 500 for a todo that does not exist (should be 404).
2. DELETE /todos/{todo_id} lets any user delete anyone's todo (should be 403).
"""
from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

# Fixed test tokens. Not secrets: they exist only inside this sample app.
TOKENS = {"test-token-alice": "alice", "test-token-bob": "bob"}

ERRORS = {400: {"description": "Body is not valid JSON"},
          401: {"description": "Missing or invalid token"},
          403: {"description": "Not your todo"},
          404: {"description": "Todo not found"}}

app = FastAPI(title="Todo API", version="1.0.0")
bearer = HTTPBearer(auto_error=False)
todos: dict[int, dict] = {}
next_id = 1


class TodoIn(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    done: bool = False


class TodoPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=100)
    done: bool | None = None


class Todo(BaseModel):
    id: int
    title: str
    done: bool
    owner: str


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
    if creds is None or creds.credentials not in TOKENS:
        raise HTTPException(401, "Missing or invalid token")
    return TOKENS[creds.credentials]


def owned(todo_id: int, user: str) -> dict:
    todo = todos.get(todo_id)
    if todo is None:
        raise HTTPException(404, "Todo not found")
    if todo["owner"] != user:
        raise HTTPException(403, "Not your todo")
    return todo


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/todos", response_model=list[Todo], responses=ERRORS)
def list_todos(user: str = Depends(current_user)):
    return [t for t in todos.values() if t["owner"] == user]


@app.post("/todos", response_model=Todo, status_code=201, responses=ERRORS)
def create_todo(body: TodoIn, user: str = Depends(current_user)):
    global next_id
    todo = {"id": next_id, "title": body.title, "done": body.done, "owner": user}
    todos[next_id] = todo
    next_id += 1
    return todo


@app.get("/todos/{todo_id}", response_model=Todo, responses=ERRORS)
def get_todo(todo_id: int, user: str = Depends(current_user)):
    todo = todos[todo_id]  # BUG 1: KeyError -> 500 instead of 404
    if todo["owner"] != user:
        raise HTTPException(403, "Not your todo")
    return todo


@app.patch("/todos/{todo_id}", response_model=Todo, responses=ERRORS)
def update_todo(todo_id: int, body: TodoPatch, user: str = Depends(current_user)):
    todo = owned(todo_id, user)
    todo.update(body.model_dump(exclude_none=True))
    return todo


@app.delete("/todos/{todo_id}", status_code=204, responses=ERRORS)
def delete_todo(todo_id: int, user: str = Depends(current_user)):
    if todo_id not in todos:  # BUG 2: no ownership check
        raise HTTPException(404, "Todo not found")
    del todos[todo_id]
    return Response(status_code=204)
