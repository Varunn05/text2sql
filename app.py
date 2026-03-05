import os
from dotenv import load_dotenv
load_dotenv()
import pandas as pd
import streamlit as st
from langchain_groq import ChatGroq
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
import io
import sqlite3


# Set page config first
st.set_page_config(page_title="Text To SQL", layout="wide", initial_sidebar_state="expanded")


@st.cache_data
def process_uploaded_file(uploaded_file):
    """Process uploaded CSV file and return DataFrame - cached for efficiency"""
    try:
        uploaded_file.seek(0)
        df = pd.read_csv(uploaded_file)
        # Clean column names for SQL compatibility
        df.columns = df.columns.str.replace(' ', '_').str.replace('[^A-Za-z0-9_]', '', regex=True)
        return df, None
    except Exception as e:
        return None, str(e)


def get_database_connection():
    """Get or create session-specific database connection"""
    if 'db_conn' not in st.session_state:
        st.session_state.db_conn = sqlite3.connect(':memory:', check_same_thread=False)
    return st.session_state.db_conn


def get_table_info_from_dataframe(df):
    """Get rich table information from DataFrame for LLM context"""
    try:
        sample_details = []
        for col in df.columns:
            dtype = str(df[col].dtype)
            
            # Numeric columns
            if pd.api.types.is_numeric_dtype(df[col]):
                min_val = df[col].min()
                max_val = df[col].max()
                sample_details.append(f"- {col} ({dtype}): min={min_val}, max={max_val}")
            
            # Categorical/String columns
            elif pd.api.types.is_string_dtype(df[col]) or pd.api.types.is_categorical_dtype(df[col]):
                unique_vals = df[col].dropna().unique()
                if len(unique_vals) <= 5:
                    sample_details.append(f"- {col} ({dtype}): enum values {list(unique_vals)}")
                else:
                    sample_details.append(f"- {col} ({dtype}): {len(unique_vals)} unique values, e.g. {list(unique_vals[:3])}")
            
            # Fallback
            else:
                sample_details.append(f"- {col} ({dtype})")
                
        return {
            'columns': df.columns.tolist(),
            'dtypes': df.dtypes.astype(str).tolist(),
            'row_count': len(df),
            'schema_details': "\n".join(sample_details)
        }
    except Exception:
        return {}


def create_dynamic_sql_prompt(table_info, table_name):
    """Create a dynamic prompt based on table structure"""
    if not table_info:
        return """You are an expert in converting English questions to SQL queries!
                However, no data is currently available.
                Please ask the user to upload a CSV file first."""
    
    columns_str = ", ".join(table_info['columns'])
    
    return f"""You are an expert in converting English questions to SQLite queries!
    The table '{table_name}' has the following structure:
    {table_info.get('schema_details', '')}
    - Total Row count: {table_info['row_count']}
    
    Convert the user's question into a valid SQLite query. Return ONLY the SQL query without markdown blocks (```sql), explanations, or quotes.
    
    Examples:
    - "How many records?" → SELECT COUNT(*) FROM {table_name}
    - "Show first 10 rows" → SELECT * FROM {table_name} LIMIT 10
    - "Count unique values in column X" → SELECT COUNT(DISTINCT X) FROM {table_name}
    - "Average of column Y" → SELECT AVG(Y) FROM {table_name}
    - "Filter where column Z > 100" → SELECT * FROM {table_name} WHERE Z > 100
    - "Group by column A and count" → SELECT A, COUNT(*) FROM {table_name} GROUP BY A
    
    Important: 
    - Use '{table_name}' as the exactly queried table name
    - Return only executable SQLite query strings
    - Use exact column names
    - Do not use semicolon at the end
    
    Convert this question: {{user_query}}
    """


def self_correct_sql_query(bad_query, error_msg, table_info, table_name, model_tier, _api_key):
    """Automatically retry to fix a broken SQL query"""
    fix_prompt = f"""You are an expert SQLite developer. The following query threw an error:
    
    Original Question or Context: Provide an executable SQLite query
    Table '{table_name}' schema:
    {table_info.get('schema_details', '')}
    
    Faulty Query: {bad_query}
    Execution Error: {error_msg}
    
    Fix the query based on the error. Return ONLY the completely corrected SQLite query without markdown blocks or explanations."""
    
    llm = ChatGroq(
        groq_api_key=_api_key,
        model_name="llama-3.1-8b-instant" if model_tier == "Fast" else "llama-3.3-70b-versatile"
    )
    chain = ChatPromptTemplate.from_template(fix_prompt) | llm | StrOutputParser()
    try:
        corrected = chain.invoke({})
        # Strip markdown if model forces it
        if corrected.startswith("```sql"):
            corrected = corrected.replace("```sql", "").replace("```", "")
        return corrected.strip()
    except Exception:
        return bad_query


@st.cache_data
def get_sql_query_from_text(user_query, table_info, table_name, model_tier, _api_key):
    """Generate SQL query from natural language - cached for efficiency"""
    if not table_info:
        return "-- No data available. Please upload a CSV file first."
    
    prompt_template = create_dynamic_sql_prompt(table_info, table_name)
    groq_sys_prompt = ChatPromptTemplate.from_template(prompt_template)
    
    llm = ChatGroq(
        groq_api_key=_api_key,
        model_name="llama-3.1-8b-instant" if model_tier == "Fast" else "llama-3.3-70b-versatile",
        temperature=0.0
    )
    
    chain = groq_sys_prompt | llm | StrOutputParser()
    
    try:
        sql_query = chain.invoke({"user_query": user_query})
        # Strip markdown if model forces it
        if sql_query.startswith("```sql"):
            sql_query = sql_query.replace("```sql", "").replace("```", "")
        return sql_query.strip()
    except Exception as e:
        return f"-- Error generating query: {str(e)}"


def execute_sql_query(query):
    """Execute SQL query safely using the persistent session connection"""
    try:
        # Remove comments and clean query
        query = query.strip()
        if query.startswith('--'):
            return None, "Invalid query"
        
        conn = get_database_connection()
        
        # Execute the query
        cursor = conn.execute(query)
        
        # Get column names
        columns = [description[0] for description in cursor.description] if cursor.description else []
        
        # Fetch results
        results = cursor.fetchall()
        
        # Convert to DataFrame for easier handling
        if results and columns:
            df_result = pd.DataFrame(results, columns=columns)
            return df_result, None
        elif not results and columns:
            # Query executed but no results (like COUNT that returns 0)
            return pd.DataFrame(columns=columns), None
        else:
            # Non-SELECT queries (though we shouldn't have them)
            return "Query executed successfully", None
        
    except Exception as e:
        return None, f"SQL execution error: {str(e)}"


def format_sql_result_for_display(result):
    """Format the SQL result for better display"""
    if result is None:
        return "No result to display"
    
    # Handle different types of results
    if isinstance(result, str):
        return f"Result: **{result}**"
    elif isinstance(result, pd.DataFrame):
        if len(result) == 0:
            return "No data found matching your criteria"
        elif len(result) == 1 and len(result.columns) == 1:
            # Single value result (like COUNT, AVG, etc.)
            value = result.iloc[0, 0]
            return f"Result: **{value}**"
        elif len(result) == 1:
            return f"Found 1 record:\n{result.to_string(index=False)}"
        else:
            return f"Found {len(result)} records"
    else:
        return f"Result: {str(result)}"


@st.cache_data
def generate_natural_response(user_query, result_summary, _api_key):
    """Generate natural language response - cached for efficiency"""
    response_prompt = ChatPromptTemplate.from_template("""
    You are a helpful data analyst. Based on the user's question and SQL query results, provide a clear, conversational answer.
    
    User Question: {user_query}
    Results: {result_summary}
    
    Provide a natural, conversational response that directly answers the question.
    Keep it concise and helpful.
    """)
    
    llm = ChatGroq(
        groq_api_key=_api_key,
        model_name="llama-3.1-8b-instant"
    )
    
    chain = response_prompt | llm | StrOutputParser()
    
    try:
        response = chain.invoke({
            "user_query": user_query,
            "result_summary": result_summary
        })
        return response.strip()
    except Exception:
        return result_summary


def main():
    st.title("Talk to Your Data")
    st.markdown("Upload CSV data and ask questions in natural language")
    
    # Check API key
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        st.error("GROQ_API_KEY environment variable not set!")
        st.stop()
    
    # Initialize session state for in-memory storage
    if 'current_data' not in st.session_state:
        st.session_state.current_data = None
    if 'table_name' not in st.session_state:
        st.session_state.table_name = None
    if 'table_info' not in st.session_state:
        st.session_state.table_info = {}
        
    # Initialize chat history
    if "messages" not in st.session_state:
        st.session_state.messages = []
    
    # Sidebar for data management
    with st.sidebar:
        st.header("Data Management")
        
        # File upload
        uploaded_file = st.file_uploader(
            "Upload CSV file", 
            type=['csv'],
            help="Upload a CSV file to analyze with SQL"
        )
        
        st.divider()
        st.subheader("Model Settings")
        model_tier = st.radio(
            "Select Intelligence Tier:",
            ["Fast (Llama 3.1 8B)", "Advanced (Llama 3.3 70B)"],
            help="Advanced models are better for complex schema joins, but slower."
        )
        # Parse tier string
        model_tier = "Fast" if "Fast" in model_tier else "Advanced"
        
        if uploaded_file is not None:
            # File metadata
            file_name = uploaded_file.name.replace('.csv', '').replace(' ', '_')
            
            # Process file
            df, error = process_uploaded_file(uploaded_file)
            
            if error:
                st.error(f"Error processing file: {error}")
            else:
                st.success(f"File loaded: {df.shape[0]} rows, {df.shape[1]} columns")
                
                # Show preview
                with st.expander("Data Preview"):
                    st.dataframe(df.head())
                
                # Table name input
                table_name = st.text_input("Table name:", value=file_name)
                
                if st.button("Load Data", type="primary"):
                    # Store data in session state
                    st.session_state.current_data = df
                    st.session_state.table_name = table_name
                    st.session_state.table_info = get_table_info_from_dataframe(df)
                    
                    # Store data into session sqlite db
                    conn = get_database_connection()
                    df.to_sql(table_name, conn, index=False, if_exists='replace')
                    
                    st.success(f"Table '{table_name}' loaded successfully!")
                    st.rerun()
        
        # Current data info
        st.subheader("Current Dataset")
        if st.session_state.current_data is not None and st.session_state.table_info:
            info = st.session_state.table_info
            st.success(f"Table: {st.session_state.table_name}")
            st.info(f"Rows: {info['row_count']} | Columns: {len(info['columns'])}")
            
            with st.expander("Column Information"):
                for col, dtype in zip(info['columns'], info['dtypes']):
                    st.write(f"• **{col}** ({dtype})")
            
            if st.button("Clear Data"):
                st.session_state.current_data = None
                st.session_state.table_name = None
                st.session_state.table_info = {}
                if 'db_conn' in st.session_state:
                    st.session_state.db_conn.close()
                    del st.session_state.db_conn
                st.success("Data cleared!")
                st.rerun()
        else:
            st.info("No data loaded. Upload a CSV file to get started.")
            
        # Manual SQL execution
        if st.session_state.current_data is not None:
            st.divider()
            st.subheader("Manual SQL Utility")
            custom_sql = st.text_area("SQL query:", placeholder=f"SELECT * FROM {st.session_state.table_name or 'your_table'} LIMIT 5")
            if st.button("Execute SQL") and custom_sql:
                result, error = execute_sql_query(custom_sql)
                if error:
                    st.error(error)
                else:
                    if isinstance(result, pd.DataFrame):
                        st.dataframe(result, use_container_width=True)
                    else:
                        st.write(result)
    
    # Main interface
    st.subheader("Talk To Your Data")
    
    # Display chat messages from history on app rerun
    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if "sql_query" in message:
                st.code(message["sql_query"], language="sql")
                    
    # Disable chat input if no data is loaded
    chat_disabled = st.session_state.current_data is None
    
    # Accept user input
    if prompt := st.chat_input("Ask a question about your data...", disabled=chat_disabled):
        # Display user message in chat message container
        with st.chat_message("user"):
            st.markdown(prompt)
            
        # Add user message to chat history
        st.session_state.messages.append({"role": "user", "content": prompt})
        
        # Display assistant response in chat message container
        with st.chat_message("assistant"):
            with st.spinner("Analyzing data..."):
                # 1. Generate SQL query
                sql_query = get_sql_query_from_text(
                    prompt, 
                    st.session_state.table_info, 
                    st.session_state.table_name,
                    model_tier,
                    api_key
                )
                
                # 2. Execute SQL query
                result, error = execute_sql_query(sql_query)
                
                # 3. Auto-Correction / Retry loop if the query was faulty
                if error:
                    st.info("Initial query failed. Executing AI Self-Correction loop...")
                    sql_query = self_correct_sql_query(
                        bad_query=sql_query,
                        error_msg=error,
                        table_info=st.session_state.table_info,
                        table_name=st.session_state.table_name,
                        model_tier=model_tier,
                        _api_key=api_key
                    )
                    result, error = execute_sql_query(sql_query)
                
                # 4. Handle Results
                if error:
                    st.error(f"Error: {error}")
                    st.write("**Troubleshooting:**")
                    st.write("- Check if column names match your data")
                    st.write("- Try rephrasing your question")
                    
                    st.session_state.messages.append({
                        "role": "assistant",
                        "content": f"I encountered an error trying to execute this query. The specific error was: {error}",
                        "sql_query": sql_query
                    })
                else:
                    # Format and display natural response
                    result_summary = format_sql_result_for_display(result)
                    natural_response = generate_natural_response(prompt, result_summary, api_key)
                    
                    st.code(sql_query, language="sql")
                    st.markdown(natural_response)
                    
                    # Show detailed results Dataframe/Charts natively if we actually got rows back
                    if isinstance(result, pd.DataFrame) and len(result) > 0:
                        
                        # Auto-Charting Logic
                        if len(result.columns) >= 2:
                            numeric_cols = result.select_dtypes(include=['number']).columns.tolist()
                            categorical_cols = result.select_dtypes(exclude=['number']).columns.tolist()
                            
                            # Case 1: 1 Category and 1+ Numeric (Bar Chart applicable)
                            if len(categorical_cols) == 1 and len(numeric_cols) >= 1:
                                st.write("**Auto-Generated Visualization**")
                                cat_col = categorical_cols[0]
                                chart_data = result.set_index(cat_col)
                                st.bar_chart(chart_data)
                                
                            # Case 2: Only numeric (Line or Scatter applicable)
                            elif len(numeric_cols) >= 2 and len(categorical_cols) == 0:
                                st.write("**Auto-Generated Visualization**")
                                x_col = numeric_cols[0]
                                chart_data = result.set_index(x_col)
                                st.line_chart(chart_data)
                                
                        # Show Table
                        st.dataframe(result, use_container_width=True)
                        
                    # Save assistant response to memory
                    st.session_state.messages.append({
                        "role": "assistant", 
                        "content": natural_response,
                        "sql_query": sql_query
                    })
if __name__ == '__main__':
    main()