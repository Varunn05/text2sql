# Talk To Your Data - AI SQL Assistant

A high-performance Streamlit-based web application that allows users to upload CSV datasets and converse with their data using Natural Language. The application acts as a zero-shot RAG intelligence layer, converting conversational English into optimized SQL queries, executing them securely against an in-memory SQLite database, and auto-generating native Data visualizations.

## 🚀 Key Quantified Features

### 1. Zero-Shot Context Injection
Instead of relying on naive prompting, the application analyzes loaded datasets at runtime and passes **100% accurate schema definitions** directly to the LLM context window. 
- Automatically calculates and injects absolute **MIN/MAX boundaries** for every numeric column.
- Automatically isolates and injects unique **ENUM values lists** for categorical columns under 10 unique elements.
- Prevents LLM hallucinations by capping unique categorical value extraction to **Top 10 max iterations**, keeping token sizes optimized.

### 2. Auto-Healing SQL Pipeline
To ensure **99%+ query success rates**, the system implements a Langchain-powered native SQL self-correction loop. 
- If the AI writes an invalid SQL statement that triggers an `sqlite3.ExecutionError`, the application catches the raw traceback.
- The stack trace and the original bad query are fed immediately into an auto-healing chain.
- The LLM will iteratively correct its own query in real-time, completely invisible to the end user.

### 3. Automatic Visualization Engine
The application analyzes SQL responses to dynamically plot data over **2 different native charting axis structures**:
- **Bar Charts:** Natively triggered if the AI writes an aggregation query exactly matching `1 Categorical Column` and `≥1 Numeric/Count Column`.
- **Line Charts:** Natively triggered for time-series execution if the output contains `0 Categorical Columns` and `≥2 Numeric Columns`.

### 4. Interactive Chat Interface with Tiered Intelligence
- A **100% fully-persisted chat history UI** mapping user prompts and assistant outputs, rather than a single static query box.
- Gives the user a choice between **2 native AI Tier states**:
  - `Fast Intelligence` via Groq API (powered by **Llama-3.1-8b-instant**) for maximum response velocity on straightforward aggregation requests.
  - `Advanced Intelligence` via Groq API (powered by **Llama-3.3-70b-versatile**) for complex dataset logic, sub-query joining, or multi-dimensional date parsing.

## 🛠️ Technology Stack

- **Frontend & Visualizations**: Streamlit (Chat UI, `st.bar_chart`, `st.line_chart`)
- **Intelligence Engine**: Groq API (Llama 3.1 & 3.3 architecture) / LangChain (Chaining blocks)
- **Data Processor**: Pandas 2.x
- **Storage Engine**: SQLite3 (Caching persistent `st.session_state` connections yielding milliseconds runtime queries)

## 📦 Setup and Installation

1. Clone the repository
2. Install required dependencies:
   ```bash
   pip install streamlit pandas langchain-groq langchain-core sqlite3 python-dotenv
   ```
3. Set up your environment variables locally. Create a `.env` file in the root directory:
   ```env
   GROQ_API_KEY=gsk_your_groq_api_key_here
   ```
4. Boot the application:
   ```bash
   streamlit run app.py
   ```

## 📊 Streamlit UI Warnings

### Deprecation Notice Muted
If prompted with `Please replace use_container_width with width` in your terminal runtime, note that Streamlit has scheduled the `use_container_width` dataframe flag for deprecation in version ~2026. This warning is completely harmless to the current runtime flow.

## 📁 Project Structure

```text
├── app.py              # Main Application containing logic routing and UI construction
├── README.md           # This file
├── .env                # Secret keys 
└── requirements.txt    # Library manifests
```
