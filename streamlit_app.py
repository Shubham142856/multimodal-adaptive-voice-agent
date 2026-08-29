import streamlit as st
import requests
import time
import io
import wave
import numpy as np
from typing import Dict, Any, Optional
import base64
from datetime import datetime

try:
    import sounddevice as sd
    AUDIO_RECORDING_AVAILABLE = True
except ImportError:
    AUDIO_RECORDING_AVAILABLE = False

DEFAULT_SERVER_URL = "http://localhost:8000"
AUDIO_SAMPLE_RATE  = 16000
AUDIO_CHANNELS     = 1

# ─────────────────────────────────────────────
#  API LOGIC
# ─────────────────────────────────────────────

def init_session():
    if "server_url" not in st.session_state:
        st.session_state.server_url = DEFAULT_SERVER_URL
    if "chat_history" not in st.session_state:
        st.session_state.chat_history = []
    if "server_status" not in st.session_state:
        st.session_state.server_status = "Unknown"
    if "audio_data" not in st.session_state:
        st.session_state.audio_data = None
    if "last_audio_res" not in st.session_state:
        st.session_state.last_audio_res = None

def check_server(url: str) -> Dict[str, Any]:
    try:
        r = requests.get(f"{url}/", timeout=5)
        h = requests.get(f"{url}/health", timeout=5)
        return {
            "server_running": True,
            "root_info": r.json() if r.status_code == 200 else {},
            "health_info": h.json() if h.status_code == 200 else {"status": "unhealthy"},
        }
    except requests.exceptions.RequestException as e:
        return {"server_running": False, "error": str(e)}

def send_text(url: str, text: str) -> Dict[str, Any]:
    try:
        r = requests.post(f"{url}/chat/text", json={"text": text}, timeout=30)
        if r.status_code == 200:
            return {"success": True, "data": r.json()}
        return {"success": False, "error": f"HTTP {r.status_code}: {r.text}"}
    except Exception as e:
        return {"success": False, "error": str(e)}

def send_audio(url: str, audio: bytes) -> Dict[str, Any]:
    try:
        r = requests.post(f"{url}/chat/audio", files={"audio": ("audio.wav", audio, "audio/wav")}, timeout=60)
        if r.status_code == 200:
            data = r.json()
            if data.get("success"):
                audio_bytes = base64.b64decode(data["audio_response"]) if data.get("audio_response") else b""
                return {
                    "success": True,
                    "audio_data": audio_bytes,
                    "transcript": data.get("transcript", {}),
                    "processing_time_ms": data.get("processing_time_ms", 0)
                }
            return {"success": False, "error": data.get("error", "Unknown error")}
        return {"success": False, "error": f"HTTP {r.status_code}: {r.text}"}
    except Exception as e:
        return {"success": False, "error": str(e)}

def record_audio() -> Optional[bytes]:
    if not AUDIO_RECORDING_AVAILABLE:
        st.error("Install sounddevice to record audio.")
        return None
    try:
        data = sd.rec(int(10 * AUDIO_SAMPLE_RATE), samplerate=AUDIO_SAMPLE_RATE, channels=AUDIO_CHANNELS, dtype=np.float32)
        sd.wait()
        i16 = (data * 32767).astype(np.int16)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(AUDIO_CHANNELS)
            wf.setsampwidth(2)
            wf.setframerate(AUDIO_SAMPLE_RATE)
            wf.writeframes(i16.tobytes())
        return buf.getvalue()
    except Exception as e:
        st.error(f"Recording error: {e}")
        return None

# ─────────────────────────────────────────────
#  PAGES
# ─────────────────────────────────────────────

def page_chat(url: str):
    st.header("💬 Text Chat")
    st.write("Converse with your customer support agent in real-time.")
    
    st.button("Clear Chat", on_click=lambda: st.session_state.update(chat_history=[]))
    st.divider()

    for item in st.session_state.chat_history:
        with st.chat_message("user"):
            st.write(item["user"])
        with st.chat_message("assistant"):
            if item["result"]["success"]:
                st.write(item["result"]["data"].get("response_text", "No response"))
                st.caption(f"Processing time: {item['result']['data'].get('processing_time_ms', 0)}ms")
            else:
                st.error(item["result"]["error"])

    if prompt := st.chat_input("Type your message..."):
        # Display the user's input immediately
        with st.chat_message("user"):
            st.write(prompt)
        
        # Display the agent's response while fetching
        with st.chat_message("assistant"):
            with st.spinner("Agent is typing..."):
                result = send_text(url, prompt)
                if result["success"]:
                    st.write(result["data"].get("response_text", "No response"))
                    st.caption(f"Processing time: {result['data'].get('processing_time_ms', 0)}ms")
                else:
                    st.error(result["error"])
        
        st.session_state.chat_history.append({"user": prompt, "result": result})


def page_audio(url: str):
    st.header("🎙️ Audio Chat")
    st.write("Full voice pipeline — speech-to-text → agent → text-to-speech with transcript.")
    st.divider()
    
    col1, col2 = st.columns(2, gap="large")
    
    with col1:
        st.subheader("Audio Controls")
        
        if AUDIO_RECORDING_AVAILABLE:
            if st.button("⏺ Record 10s Audio", use_container_width=True):
                with st.spinner("🔴 Recording... Speak now!"):
                    st.session_state.audio_data = record_audio()
                if st.session_state.audio_data:
                    st.success("✅ Audio captured successfully!")
                    st.session_state.last_audio_res = None
        else:
            st.warning("sounddevice module not installed. Recording disabled.")
            
        up = st.file_uploader("Upload an Audio File", type=["wav", "mp3", "ogg", "flac"])
        if up:
            st.session_state.audio_data = up.read()
            st.session_state.last_audio_res = None
            
        if st.session_state.audio_data:
            st.audio(st.session_state.audio_data, format="audio/wav")
            
            if st.button("▶ Send to Agent", type="primary", use_container_width=True):
                with st.spinner("Processing audio with AI pipeline..."):
                    res = send_audio(url, st.session_state.audio_data)
                    st.session_state.last_audio_res = res
            
            res = st.session_state.last_audio_res
            if res:
                if res.get("success"):
                    st.success("✅ Agent Response:")
                    st.audio(res["audio_data"], format="audio/mpeg")
                else:
                    st.error(f"⚠ Error: {res.get('error')}")

    with col2:
        st.subheader("Transcript")
        res = st.session_state.last_audio_res
        if res and res.get("success"):
            user_input = res["transcript"].get("user_input", "")
            agent_response = res["transcript"].get("agent_response", "")
            time_ms = res.get("processing_time_ms", 0)
            
            st.info(f"**USER**:\n\n{user_input}")
            st.success(f"**AGENT**:\n\n{agent_response}")
            st.caption(f"Processing Time: {time_ms} ms")
        else:
            st.write("Transcript and timing data will appear here after you process an audio file.")

def page_health(url: str):
    st.header("📡 System Health")
    st.write("Real-time status of every pipeline component.")
    
    if st.button("🔄 Refresh Health", type="primary"):
        with st.spinner("Checking..."):
            st.session_state.server_status = check_server(url)
            
    s = st.session_state.server_status
    if s == "Unknown":
        st.info("Press Refresh to check the status of the FastAPI server.")
    elif isinstance(s, dict) and s.get("server_running"):
        st.success("✅ Server is reachable!")
        st.write("### Health Data:")
        st.json(s.get("health_info", {}))
    else:
        st.error(f"⚠ Server is not reachable at `{url}`.")
        st.write(s.get('error', 'Unknown error'))

def page_docs():
    st.header("📖 Documentation")
    st.write("### Getting Started")
    st.write("1. Start your FastAPI backend server: `python -m src.api.server`")
    st.write("2. Make sure the Server URL in the sidebar matches your FastAPI server.")
    st.write("3. Test with Text Chat first to ensure the LLM connects correctly.")
    st.write("4. Use the Audio Chat for the full AI pipeline.")

# ─────────────────────────────────────────────
#  MAIN ENTRY
# ─────────────────────────────────────────────

def main():
    # Use standard Streamlit light theme styling
    st.set_page_config(page_title="SupportAI", page_icon="💬", layout="wide")
    init_session()
    
    st.sidebar.title("SupportAI Config")
    url = st.sidebar.text_input("Server URL", st.session_state.server_url)
    st.session_state.server_url = url
    
    st.sidebar.divider()
    
    # Native radio button navigation is perfectly reliable!
    page = st.sidebar.radio("Navigation", ["Text Chat", "Audio Chat", "System Health", "Docs"])
    
    if page == "Text Chat":
        page_chat(url)
    elif page == "Audio Chat":
        page_audio(url)
    elif page == "System Health":
        page_health(url)
    elif page == "Docs":
        page_docs()

if __name__ == "__main__":
    main()