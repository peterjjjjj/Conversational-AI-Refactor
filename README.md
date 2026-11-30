# Personal Voice Chatbot

A chatbot that will use versioned style instructions to speak like its owner,
with ratings and rewrites feeding a future prompt-improvement pipeline.

Step 1 implements configuration and a health endpoint. Step 2 adds conversation
and message storage, schema migrations, and persistence tests.

## Start locally

Use Python 3.12 or newer. Run these commands from the repository root.

Create an isolated Python environment:

```sh
python3 -m venv .venv
source .venv/bin/activate
```

If `.venv` already exists, only activate it. In PyCharm, select the existing
`.venv/bin/python` as the project interpreter instead of creating another one.

Install the project, its dependencies, and the development test tools:

```sh
python -m pip install -e '.[dev]'
```

The `-e` option installs the project in editable mode: Python imports the source
files in this directory, so code edits do not require reinstalling the project.
The `.[dev]` extra also installs pytest. Run this install command again after
pulling changes that add dependencies.

Create or update the database schema:

```sh
python -m alembic upgrade head
```

This creates `data/chatbot.db` by default. Schema changes are applied explicitly
with Alembic; starting the HTTP server does not create or migrate tables.

Start the development server:

```sh
python -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

Open the [interactive API documentation](http://127.0.0.1:8000/docs).
Expand `GET /health`, select **Try it out**, then **Execute**. Or use a second
terminal:

```sh
curl --fail http://127.0.0.1:8000/health
```

Expected response:

```json
{"status":"ok"}
```

Press Ctrl+C in the server terminal to stop it. Run `deactivate` to leave the
virtual environment.

## Configuration

The app starts with defaults; a `.env` file is optional. To customize it (if you
do not already have a `.env` file):

```sh
cp .env.example .env
```

Change `CHATBOT_APP_NAME` in `.env` and restart the server. Python source changes
trigger `--reload`, but configuration changes should be followed by a restart.
The new name appears at the top of `/docs`.

`CHATBOT_DATABASE_PATH` selects the SQLite file. Its default is
`data/chatbot.db` in this repository. Relative paths are resolved against the
repository root, so changing the terminal's working directory does not select
a different database. An absolute path is also supported. Changing the path
selects another file; it does not move existing history. Run `alembic upgrade
head` for a newly selected file.

Settings are read in this order, with the first available value taking priority:

1. Environment variables in the running process.
2. Values in the repository's `.env` file.
3. Defaults declared in `Settings`.

For example, this overrides both `.env` and the default for one server run:

```sh
CHATBOT_APP_NAME="My Chatbot" python -m uvicorn backend.app.main:app
```

Pydantic validates configuration at startup. An empty `CHATBOT_APP_NAME` prevents
the server from starting and produces a validation error. The `.env` file is
ignored by Git; `.env.example` is a shareable template.

## Step 1: read the code in this order

1. **`pyproject.toml`** describes the Python package and its dependencies.
   FastAPI defines the HTTP application; Uvicorn runs it; Pydantic Settings loads
   and validates configuration. SQLAlchemy provides database access, and Alembic
   manages schema changes. The allowed version ranges are not an exact dependency
   lockfile.
2. **`backend/app/config.py`** defines `Settings`. Instantiating it reads the
   configuration sources above. `PROJECT_ROOT` makes `.env` lookup independent
   of the terminal's current directory for this source checkout.
3. **`backend/app/main.py`** creates `settings` and the `app` object. The
   `@app.get` decorator registers the function that handles `GET /health`.
4. **`.env.example` and `.gitignore`** show which configuration can be shared
   and which local files should stay out of version control.

The two `__init__.py` files mark `backend` and `backend.app` as Python packages.

The server command `backend.app.main:app` means "import the `backend.app.main`
module, then use the object named `app`." Uvicorn accepts HTTP connections and
calls FastAPI through ASGI, Python's asynchronous server/application interface.

For a health request, the execution path is:

```text
Browser or curl
    -> Uvicorn receives GET /health
    -> FastAPI matches the registered route
    -> health() returns a Python dictionary
    -> FastAPI serializes it to JSON with HTTP status 200
```

`async def` defines a coroutine that runs on the server's event loop. This
endpoint has no waiting work yet. Future endpoints can use `await` while waiting
for model responses without blocking the event loop.

## Try these changes yourself

- Change the app name in `.env`, restart, and check `/docs`.
- Change the returned status string in `health()`, save, and request it again.
- Visit `/missing` and inspect the HTTP 404 response.

The health endpoint checks only that this application is responding. Database
and model-provider checks belong to later steps, when those integrations exist.

## Step 2: persistence walkthrough

Read these files in order:

1. **`backend/app/models.py`** defines the two tables. `Mapped[...]` describes
   Python attribute types; `mapped_column` describes database columns. `Base`
   collects their schema metadata.
2. **`backend/app/database.py`** creates an engine and a session factory. The
   engine manages connections to one database file. A session represents one
   unit of database work and must not be shared between concurrent tasks.
3. **`backend/migrations/versions/0001_conversations_and_messages.py`** creates
   the actual tables. The model describes the desired schema; the migration is
   the versioned set of operations that creates it.
4. **`backend/migrations/env.py` and `alembic.ini`** connect Alembic to our
   settings and model metadata. Both migrations and application code resolve
   the same configured database path.
5. **`backend/app/repositories/conversations.py`** provides database operations
   without depending on FastAPI or a model provider.
6. **`examples/persistence.py`** demonstrates writing, closing connections,
   and loading saved history. **`tests/test_persistence.py`** exercises failure
   cases and data integrity too.

The tables are:

| Table | Important fields |
| --- | --- |
| `conversations` | UUID, title, timestamps, next message position |
| `messages` | UUID, conversation ID, position, role, content, status, timestamps |

One conversation has many messages. The foreign key prevents messages without a
conversation. Deleting a conversation also deletes its messages. Position is
unique within each conversation and is allocated with a single atomic counter
update. Message order never depends on timestamps, which can be equal.

Roles are `user` and `assistant`. Message statuses are `completed`, `streaming`,
`cancelled`, and `failed`. User messages are always completed. Assistant messages
may start empty with streaming status, receive partial-text snapshots, and then
be finalized. Finalized messages cannot be overwritten through the repository.
This is storage support for later streaming; a live generation manager does not
exist yet. Prompt versions, provider requests, and feedback will get their own
schema changes when we implement those modules.

All timestamps in SQLite are UTC with no timezone offset stored. The HTTP layer
will need to label them as UTC when serializing dates.

### Transactions: who commits?

The repository calls `flush()`, which sends changes to SQLite inside the current
transaction. It does not commit. The caller decides which operations belong
together:

```python
from backend.app.config import Settings
from backend.app.database import create_database_engine, create_session_factory
from backend.app.models import MessageRole
from backend.app.repositories.conversations import ConversationRepository

engine = create_database_engine(Settings().database_path)
sessions = create_session_factory(engine)

try:
    with sessions.begin() as session:
        repository = ConversationRepository(session)
        conversation = repository.create("My first chat")
        repository.add_message(
            conversation.id, role=MessageRole.USER, content="hey 😂"
        )
finally:
    engine.dispose()
```

Successful exit from `sessions.begin()` commits the changes and closes the
session. An exception rolls the transaction back and closes it. A read-only
block can use `with sessions() as session:` instead. Loaded column values remain
readable after commit because the session factory uses `expire_on_commit=False`.

Keep transactions short. Future chat code will commit the incoming message
before waiting for a model, then use separate short transactions to save partial
output. It must not keep a database transaction open throughout generation.

These database functions are synchronous. Future async endpoints must run this
work in an appropriate worker thread, or we can adopt an async database adapter
when needed; directly calling blocking database work on the event loop would
block other requests. SQLite supports one writer at a time and remains our local
prototype database.

### Run the persistence demo

After running the migration, execute:

```sh
python examples/persistence.py
```

Each run adds a clearly labeled sample conversation to the configured database,
disposes the original engine, reconnects, and prints the stored messages. It
uses fixed sample replies and makes no model API requests.

### Run the checks

```sh
python -m pytest -q
python -m alembic check
```

Tests apply real migrations to temporary SQLite files. They check durable
history, exact text preservation, ordering, rollback, foreign keys, cascading
deletion, partial responses, and migration/schema agreement. They never use your
normal `data/chatbot.db`. `alembic check` inspects the configured database for
schema changes that still need migrations.

To evolve the schema later, edit the models and generate a candidate migration:

```sh
python -m alembic revision --autogenerate -m "describe the schema change"
```

Review the generated migration before applying it with `alembic upgrade head`.

## Next module

After reviewing persistence, add the model client. Chat HTTP endpoints and the
frontend will follow; `/health` remains the only application endpoint for now.

References: [FastAPI first steps](https://fastapi.tiangolo.com/tutorial/first-steps/)
and [configuration](https://fastapi.tiangolo.com/advanced/settings/),
[SQLAlchemy sessions](https://docs.sqlalchemy.org/en/20/orm/session_basics.html),
and [Alembic migrations](https://alembic.sqlalchemy.org/en/latest/tutorial.html).
