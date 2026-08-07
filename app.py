import os
import uuid
import sqlite3
import streamlit as st
from dotenv import load_dotenv

# LangChain / Gemini imports
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage

# Constants
DB_PATH = "chat_memory.db"
TABLE_SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
"""

# Load environment
load_dotenv()


def initialize_database():
    """Initialize SQLite database and create the chat_messages table if needed."""
    try:
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute(TABLE_SCHEMA)
            conn.commit()
    except Exception as e:
        st.error("Failed to initialize the chat database.")
        st.stop()


def save_message(session_id: str, role: str, content: str):
    """Save a single message to the database."""
    if not content or not content.strip():
        return
    try:
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute(
                "INSERT INTO chat_messages (session_id, role, content) VALUES (?, ?, ?)",
                (session_id, role, content),
            )
            conn.commit()
    except Exception:
        st.error("Failed to save message to the chat database.")


def load_messages(session_id: str):
    """Load all messages for a session in chronological order."""
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cur = conn.execute(
                "SELECT id, role, content, created_at FROM chat_messages WHERE session_id = ? ORDER BY id ASC",
                (session_id,),
            )
            rows = cur.fetchall()
            return rows
    except Exception:
        st.error("Failed to load messages from the chat database.")
        return []


def clear_messages(session_id: str):
    """Delete messages belonging to a single session."""
    try:
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("DELETE FROM chat_messages WHERE session_id = ?", (session_id,))
            conn.commit()
    except Exception:
        st.error("Failed to clear messages for this session.")


def get_message_count(session_id: str) -> int:
    """Return the number of messages stored for a session."""
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cur = conn.execute(
                "SELECT COUNT(*) FROM chat_messages WHERE session_id = ?", (session_id,)
            )
            count = cur.fetchone()[0]
            return int(count)
    except Exception:
        return 0


def build_langchain_messages(db_rows):
    """Convert DB rows into LangChain message objects, adding a system message first."""
    messages = [
        SystemMessage(
            content=(
                "You are a helpful, patient, and beginner-friendly AI assistant. "
                "Explain concepts clearly and provide examples when useful."
            )
        )
    ]
    for _id, role, content, created_at in db_rows:
        if role == "user":
            messages.append(HumanMessage(content=content))
        elif role == "assistant":
            messages.append(AIMessage(content=content))
    return messages


def main():
    st.set_page_config(page_title="Gemini AI Chatbot", page_icon="🤖")

    # Initialize DB
    initialize_database()

    # Validate API key
    google_api_key = os.getenv("GOOGLE_API_KEY")
    if not google_api_key or "your_google_api_key_here" in google_api_key:
        st.title("Gemini AI Chatbot")
        st.error(
            "Missing or placeholder Google API key. Update the .env file with a valid GOOGLE_API_KEY."
        )
        st.stop()

    # Create LLM
    try:
        llm = ChatGoogleGenerativeAI(
            model="gemini-3.5-flash", google_api_key=google_api_key, temperature=0.7
        )
    except Exception:
        st.error("Failed to configure the Gemini LLM. Check your API key and library versions.")
        st.stop()

    # Session ID management
    if "session_id" not in st.session_state:
        st.session_state.session_id = str(uuid.uuid4())

    session_id = st.session_state.session_id

    # Sidebar
    with st.sidebar:
        st.header("Session")
        st.write(session_id)
        st.write(f"Saved messages: {get_message_count(session_id)}")
        if st.button("New Chat"):
            st.session_state.session_id = str(uuid.uuid4())
            st.experimental_rerun()
        if st.button("Clear Current Chat"):
            clear_messages(session_id)
            st.experimental_rerun()

        st.markdown("---")
        st.subheader("Architecture")
        st.write(
            "Streamlit UI → save messages in SQLite → build LangChain messages → Gemini (LLM) → save responses"
        )

    # Main UI
    st.title("Gemini AI Chatbot")
    st.write("A simple demo using Gemini, LangChain, Streamlit, and SQLite for persistent chat memory.")

    # Load and display previous messages
    db_rows = load_messages(session_id)
    for _id, role, content, created_at in db_rows:
        if role == "user":
            st.chat_message("user").write(content)
        else:
            st.chat_message("assistant").write(content)

    # Chat input
    try:
        user_input = st.chat_input(placeholder="Type your message here...")
    except Exception:
        user_input = st.text_input("Message", key="fallback_input")

    if user_input:
        # Display user message immediately
        st.chat_message("user").write(user_input)
        # Save user message
        save_message(session_id, "user", user_input)

        # Re-load full conversation and convert to LangChain messages
        db_rows = load_messages(session_id)
        messages = build_langchain_messages(db_rows)

        # Call Gemini via LangChain
        assistant_text = ""
        try:
            with st.spinner("Gemini is generating a response..."):
                ai_response = llm.invoke(messages)
                # Attempt to extract text safely
                if hasattr(ai_response, "content"):
                    assistant_text = ai_response.content
                elif isinstance(ai_response, (list, tuple)) and len(ai_response) > 0:
                    first = ai_response[0]
                    assistant_text = getattr(first, "content", str(first))
                elif isinstance(ai_response, dict) and "content" in ai_response:
                    assistant_text = ai_response["content"]
                else:
                    assistant_text = str(ai_response)
        except Exception:
            st.error(
                "The Gemini API request failed. Check your API key, internet connection, model name, and API access."
            )
            assistant_text = ""

        if not assistant_text:
            st.chat_message("assistant").write(
                "I'm sorry — I couldn't generate a response. Try again later."
            )
        else:
            # Display assistant response
            st.chat_message("assistant").write(assistant_text)
            # Save assistant response
            save_message(session_id, "assistant", assistant_text)

        # Update sidebar count (Streamlit auto-refreshes the sidebar on rerun)


if __name__ == "__main__":
    main()
