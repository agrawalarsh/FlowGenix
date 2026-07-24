---
mode: agent
description: Install all prerequisites and start the FlowGenix backend and frontend
---

You are setting up the **FlowGenix** project on a developer's machine. Follow every step below in order without changing any source code. Use the terminal for all commands.

---

## Step 1 — Verify Prerequisites

Check that Python 3.11+ and Node.js 18+ are installed:

```
python --version
node --version
npm --version
```

If Python is not found, try `python3 --version`. If either tool is missing, tell the user to install it from https://www.python.org/downloads/ or https://nodejs.org/ and stop.

---

## Step 2 — Create Python Virtual Environment

From the **project root** (`FlowGenix/`), create and activate a virtual environment:

**Windows (PowerShell):**
```
python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux:**
```
python3 -m venv .venv
source .venv/bin/activate
```

---

## Step 3 — Install Python Dependencies

With the virtual environment active, install all backend and frontend (Streamlit) dependencies:

```
pip install --upgrade pip
pip install -r requirements.txt
```

---

## Step 4 — Configure Environment Variables

Copy `.env.example` to `.env` in the project root:

**Windows:**
```
copy .env.example .env
```

**macOS / Linux:**
```
cp .env.example .env
```

Then open `.env` and ask the user to fill in their real Azure OpenAI credentials:

- `AZURE_OPENAI_API_KEY`
- `AZURE_OPENAI_ENDPOINT`
- `AZURE_OPENAI_DEPLOYMENT_NAME`

Do **not** modify any other file. The app will work without LLM credentials for graph/parsing features; only the chat feature requires them.

---

## Step 5 — Install Frontend (Node) Dependencies

Navigate to the `web/` folder and install npm packages:

```
cd web
npm install
cd ..
```

---

## Step 6 — Start the Backend

Open a **new terminal** (keep the venv active) and run the FastAPI backend from the project root:

```
uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

Wait until you see `Application startup complete.` in the terminal output before proceeding.

---

## Step 7 — Start the Frontend

Open another **new terminal** and start the Vite dev server:

```
cd web
npm run dev
```

The frontend will be available at **http://localhost:5173** (Vite will print the exact URL).

---

## Done

Both services are now running:

| Service  | URL |
|----------|-----|
| Backend API | http://127.0.0.1:8000 |
| Frontend UI | http://localhost:5173 |

Open http://localhost:5173 in your browser to use FlowGenix.

To stop, press `Ctrl+C` in each terminal.
