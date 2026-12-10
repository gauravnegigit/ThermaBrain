# ThermaBrain

**An AI-assisted cold-chain logistics operations platform for fleet managers and truck drivers.**

[![Python](https://img.shields.io/badge/Python-3.12-blue?logo=python)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/UI-Streamlit-FF4B4B?logo=streamlit)](https://streamlit.io/)
[![LangGraph](https://img.shields.io/badge/Orchestration-LangGraph-1C3C3C)](https://www.langchain.com/langgraph)
[![Pinecone](https://img.shields.io/badge/Vector%20DB-Pinecone-000000)](https://www.pinecone.io/)

**Application:** https://thermabrain.onrender.com  
**Repository:** https://github.com/gauravnegigit/ThermaBrain

ThermaBrain brings operational data and cold-chain procedures into one conversational interface. It combines an LLM-powered tool-calling workflow, SQL Server fleet data, Pinecone-based SOP retrieval, live weather data, and optional voice interaction.

> **Project scope:** This is a prototype built around supplied logistics datasets and configured external services. It is not a live IoT fleet-monitoring system, a dispatch replacement, or a production identity and access-management platform.

## The problem

Cold-chain operations require teams to investigate shipment conditions, identify temperature excursions, consult handling procedures, and communicate clear next steps. ThermaBrain provides role-oriented chat workspaces that can use connected operational data and procedures to support those tasks.

## Features

### Fleet / Logistics Manager workspace
- Conversational interface for fleet telemetry, shipment incidents, route conditions, and compliance questions.
- LangGraph agent that selects tools based on the manager's request.
- SQL tool for querying the fleet view in SQL Server.
- SOP search over indexed policy documents in Pinecone.
- Weather lookup through Open-Meteo for supplied coordinates.
- Expandable tool-call inputs and raw outputs so manager-side agent actions are inspectable.

### Truck Driver workspace
- Simplified, driver-oriented chat interface.
- Requires a vehicle ID before a driver can submit a question.
- Uses a separate LangGraph agent with a restricted tool list: SOP retrieval and weather lookup, rather than the manager's fleet-wide SQL tool.
- Provides concise, action-oriented responses and a safety reminder not to use the app while driving.
- Supports optional voice input and spoken replies through Gnani.

**Implementation note:** A parameterized vehicle-specific SQL function exists in src/agent_tools.py, but it is not currently registered in the driver's LangGraph tool list in src/agent.py. The vehicle ID is included in the driver's prompt; it does not currently trigger a SQL telemetry lookup through that agent. Do not interpret the driver workspace as verified vehicle-specific telemetry access until this wiring is completed.

### SOP retrieval (RAG)
- Loads policy and procedure files from data/policy/.
- Extracts and chunks supported source files.
- Creates embeddings using either Gemini or a local Hugging Face model.
- Stores and retrieves document chunks through Pinecone.
- Returns retrieved SOP context with source-file metadata for the agent to use.

Included reference documents:
- Temperature.pdf
- Cargo.pdf
- Cold_chain_sop.md

### Voice interaction
Optional Gnani integration provides speech-to-text using the configured Prisma model and text-to-speech using the configured Timbre model. The UI includes language selection and a speak-reply toggle. Voice features require a valid Gnani API key and access to the configured service.

### Security and audit workspace
- Separate Security & Audit Logs view.
- Admin credentials are checked before the application queries the audit-log table.
- The application attempts to write agent, tool-call, and response activity to FDE_VIEWS.AgentAuditLog.
- Manager SQL is validated by src/sql_guard.py before execution; the intended access is read-only against FDE_VIEWS.VW_ACTIVE_FLEET.

Audit logging depends on the audit table existing and the configured SQL account having the required permissions. The included SQL setup script does not create that audit table.

## Architecture

~~~text
                         Streamlit UI
               ┌─────────────┼─────────────┐
               │             │             │
          Manager UI     Driver UI     Audit viewer
               │             │             │
          Manager agent  Driver agent   SQL audit query
               │             │
               └────── LangGraph ──────┘
                         │
                 LLM tool-calling loop
                         │
          ┌──────────────┼──────────────┐
          │              │              │
       SQL Server     Pinecone      Open-Meteo
      fleet view     SOP retrieval  weather API
          │              │
          └──────────────┴──────────────┘
                         │
                   LLM response
                         │
                Streamlit conversation

              Optional Gnani STT / TTS
~~~

The manager and driver agents use separate tool lists and role-specific system prompts. The manager agent can call the fleet SQL, weather, and SOP tools. The driver agent currently has access to the weather and SOP tools only.

## Technology stack

| Layer | Technology |
|---|---|
| UI | Streamlit |
| Agent orchestration | LangGraph |
| LLM providers | Google Gemini, DeepSeek, or local Ollama |
| Embeddings | Google Gemini Embeddings or Hugging Face |
| Vector database | Pinecone |
| Operational data | Microsoft SQL Server |
| SQL access | SQLAlchemy, pyodbc, Microsoft ODBC Driver 18 |
| Weather | Open-Meteo API |
| Voice | Gnani STT (Prisma) and TTS (Timbre) |
| Evaluation | DeepEval and custom retrieval metrics |
| Deployment | Docker; Render deployment configuration included |

## Repository structure

~~~text
ThermaBrain/
├── data/
│   ├── goldens/                  # Golden datasets for evaluation
│   ├── policy/                   # SOP and cold-chain reference documents
│   └── raw/                      # Logistics CSV, XLSX, and analysis notebook
├── evals/
│   ├── eval_generator.py         # LLM answer-generation evaluation
│   └── eval_retriever.py         # Pinecone retrieval evaluation
├── scripts/
│   ├── ingest_legacy_data.py     # Loads logistics CSV into SQL Server
│   ├── ingest_sop_pinecone.py    # Parses and indexes SOP documents
│   ├── extract_pinecone_chunks.py
│   └── setup_security.sql        # Fleet view and read-only SQL setup
├── src/
│   ├── agent.py                  # Manager and driver LangGraph agents
│   ├── agent_tools.py            # SQL, weather, and SOP tools
│   ├── sql_guard.py              # SQL validation and row limits
│   ├── stream_ui.py              # Streamlit application
│   ├── prompts/                  # Role-specific system prompts
│   └── voice/                    # Gnani client and voice helpers
├── Dockerfile
├── pyproject.toml
├── requirements.txt
└── README.md
~~~

## Getting started

### Prerequisites
- Python 3.12
- Microsoft SQL Server
- Microsoft ODBC Driver 18 for SQL Server
- Pinecone account and API key
- API key for the selected LLM / embedding provider
- Gnani API access (optional; voice only)
- Ollama installed locally if using the local model option

### 1. Clone the repository

~~~bash
git clone https://github.com/gauravnegigit/ThermaBrain.git
cd ThermaBrain
~~~

### 2. Create and activate a virtual environment

~~~bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate

python -m pip install --upgrade pip
pip install -r requirements.txt
~~~

### 3. Configure environment variables

Create a .env file in the project root. Add credentials only for the services you intend to use.

~~~dotenv
# SQL Server
SQL_SERVER_HOST=localhost
SQL_SERVER_PORT=1433
SQL_AGENT_USER=USR_FDE_RO
SQL_AGENT_PASSWORD=your_read_only_sql_password
SQL_ADMIN_USER=your_sql_admin_username
SQL_ADMIN_PASSWORD=your_sql_admin_password

# Pinecone
PINECONE_API_KEY=your_pinecone_api_key

# Agent model: GEMINI, DEEPSEEK, or OLLAMA
Agent_llm=GEMINI
GOOGLE_API_KEY=your_google_ai_api_key
DEEPSEEK_API_KEY=your_deepseek_api_key

# Embeddings: GEMINI or LOCAL
Embeddings_model=GEMINI
Local_Embedding_Model=BAAI/bge-m3

# Optional Gnani voice integration
GNANI_API_KEY=your_gnani_api_key
GNANI_STT_MODEL=prisma-v3.0
GNANI_TTS_MODEL=timbre-v3.0
GNANI_TTS_VOICE=Shivani
~~~

The current agent implementation selects:
- GEMINI: Google Gemini chat model.
- DEEPSEEK: DeepSeek through the OpenAI-compatible LangChain client.
- OLLAMA or an unrecognized value: local qwen2.5:7b through Ollama.

The embedding setting selects:
- GEMINI: gemini-embedding-001, using the fde-sop-index-gemini Pinecone index.
- LOCAL: BAAI/bge-m3 by default, using the fde-sop-index-local Pinecone index.

Keep the embedding model, output dimensions, and Pinecone index consistent between ingestion and application runtime. The local embedding model may need to download model weights on first run.

### 4. Load the logistics data into SQL Server

The repository includes data/raw/cold_chain_delivery_trips.csv. The ingestion script loads this dataset into the legacy raw table used by the application.

~~~bash
python scripts/ingest_legacy_data.py
~~~

Review scripts/setup_security.sql before executing it in SQL Server. It creates the fleet view and configures a read-only SQL user for the agent.

**Security warning:** Replace any sample credentials in the SQL script before running it. Use strong credentials and ensure the values in .env match your SQL Server configuration.

The audit viewer and audit-write helper expect FDE_VIEWS.AgentAuditLog. Create this table separately and grant the required permissions if you want audit logging to function.

### 5. Index SOP documents in Pinecone

Configure PINECONE_API_KEY and the Google API key if using Gemini embeddings, then run:

~~~bash
python scripts/ingest_sop_pinecone.py
~~~

The ingestion script reads supported files from data/policy/, creates document chunks and embeddings, and upserts them to the configured Pinecone index. It also uses a local hash cache to avoid reprocessing unchanged source files.

### 6. Start the application

~~~bash
streamlit run src/stream_ui.py
~~~

Open the local URL printed by Streamlit and select a workspace from the sidebar:
- Fleet / Logistics Manager
- Truck Driver
- Security & Audit Logs

## Evaluation

The repository includes golden datasets and DeepEval-based scripts for examining retrieval quality and answer generation.

### Retriever evaluation

~~~bash
python evals/eval_retriever.py
~~~

The retriever evaluation reports hit rate at K, precision at K, recall at K, mean reciprocal rank (MRR), and DeepEval contextual relevancy. Contextual precision and recall are also measured when reference answers are available.

~~~bash
python evals/eval_retriever.py --top-k 3 --limit 10
~~~

### Generator evaluation

~~~bash
python evals/eval_generator.py --role manager
python evals/eval_generator.py --role driver
~~~

The generator evaluation measures faithfulness and answer relevancy, and answer correctness when an independently written ideal answer is present.

**Evaluation boundary:** The generator evaluation supplies ideal context directly to the answer generator. It evaluates generation against that context, not the complete end-to-end LangGraph workflow or the quality of live retrieval. DeepEval scores are LLM-as-judge estimates and should be reviewed alongside their reasons and individual test cases.

Evaluation scripts use a Gemini judge by default. Configure GOOGLE_API_KEY or DEEPEVAL_GOOGLE_API_KEY as appropriate.

## Docker

A Dockerfile is included with Python 3.12, the Microsoft SQL Server ODBC Driver 18, and a Streamlit startup command that uses the platform-provided PORT variable.

~~~bash
docker build -t thermabrain .
docker run --env-file .env -p 10000:10000 -e PORT=10000 thermabrain
~~~

The container still requires reachable external SQL Server and Pinecone services, plus credentials for the selected model provider. Do not bake secrets into the image.

## Known limitations and security considerations

- **Dataset-backed telemetry:** The included logistics dataset is static. SQL queries return records loaded into SQL Server; this is not a live vehicle GPS or IoT streaming pipeline.
- **Driver telemetry wiring:** The driver workspace currently asks for a vehicle ID, but the driver agent does not yet register the existing vehicle-specific SQL tool. The ID is prompt context, not verified telemetry access.
- **No driver authentication:** The app does not authenticate a driver or verify that a vehicle belongs to that driver.
- **Workspace selection is not authorization:** Choosing Manager, Driver, or Audit in the UI does not establish production-grade role-based access control. Add server-side authentication and authorization before exposing sensitive operational data.
- **Audit table prerequisite:** Audit logging depends on a separately provisioned FDE_VIEWS.AgentAuditLog table and correct database permissions.
- **Weather-derived corridor label:** The application retrieves current weather from Open-Meteo. Its displayed corridor-risk/congestion label is a simple heuristic based on wind speed, not a live traffic or road-congestion measurement.
- **External dependencies:** SQL Server, Pinecone, model APIs, and Gnani voice services must be reachable and correctly configured.
- **Operational safety:** Generated responses are decision support only. Follow approved company SOPs, dispatch instructions, and emergency procedures.

## Roadmap

- Connect the existing parameterized vehicle telemetry tool to the driver agent.
- Add authenticated users and enforce server-side role and vehicle permissions.
- Provision and harden the audit-log schema and permissions.
- Expand end-to-end tests for tool selection, retrieval grounding, SQL safety, and role-specific behavior.
- Add live telemetry ingestion if a real IoT or fleet data source becomes available.

## License

No license file is currently included. Unless a license is added, standard copyright restrictions apply to reuse and distribution.
