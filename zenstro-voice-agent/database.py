import datetime
from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, ForeignKey, Boolean
from sqlalchemy.orm import declarative_base, sessionmaker, relationship
from config import DATABASE_URL

Base = declarative_base()
engine = create_engine(DATABASE_URL, echo=False)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

class Client(Base):
    __tablename__ = "clients"
    
    id = Column(Integer, primary_key=True, index=True)
    phone = Column(String(32), unique=True, index=True, nullable=False)
    name = Column(String(128), default="Prospect")
    client_type = Column(String(32), default="new")  # "new" or "existing"
    notes = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    
    calls = relationship("CallRecord", back_populates="client")

class CallRecord(Base):
    __tablename__ = "calls"
    
    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=True)
    phone = Column(String(32), index=True, nullable=False)
    attempt_number = Column(Integer, default=1)
    status = Column(String(32), default="pending")  # pending, ringing, in_call, completed, no_answer, busy, failed
    started_at = Column(DateTime, default=datetime.datetime.utcnow)
    ended_at = Column(DateTime, nullable=True)
    duration_seconds = Column(Integer, default=0)
    
    client = relationship("Client", back_populates="calls")
    transcripts = relationship("CallTranscript", back_populates="call")
    reply = relationship("CallReply", uselist=False, back_populates="call")

class CallTranscript(Base):
    __tablename__ = "transcripts"
    
    id = Column(Integer, primary_key=True, index=True)
    call_id = Column(Integer, ForeignKey("calls.id"), nullable=False)
    speaker = Column(String(16), nullable=False)  # "ai" or "client"
    text = Column(Text, nullable=False)
    timestamp = Column(DateTime, default=datetime.datetime.utcnow)
    
    call = relationship("CallRecord", back_populates="transcripts")

class CallReply(Base):
    __tablename__ = "replies"
    
    id = Column(Integer, primary_key=True, index=True)
    call_id = Column(Integer, ForeignKey("calls.id"), nullable=False)
    phone = Column(String(32), index=True, nullable=False)
    raw_text = Column(Text, nullable=False)
    summary = Column(Text, default="")
    interest_level = Column(String(32), default="unknown")  # high, medium, low, not_interested
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    
    call = relationship("CallRecord", back_populates="reply")

def init_db():
    Base.metadata.create_all(bind=engine)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def get_or_create_client(db, phone: str, name: str = "Prospect", client_type: str = "new") -> Client:
    client = db.query(Client).filter(Client.phone == phone).first()
    if not client:
        client = Client(phone=phone, name=name, client_type=client_type)
        db.add(client)
        db.commit()
        db.refresh(client)
    return client

def create_call_record(db, phone: str, client_id: int, attempt_number: int = 1) -> CallRecord:
    call = CallRecord(
        phone=phone,
        client_id=client_id,
        attempt_number=attempt_number,
        status="initiated",
        started_at=datetime.datetime.utcnow()
    )
    db.add(call)
    db.commit()
    db.refresh(call)
    return call

def update_call_status(db, call_id: int, status: str, duration: int = 0):
    call = db.query(CallRecord).filter(CallRecord.id == call_id).first()
    if call:
        call.status = status
        call.ended_at = datetime.datetime.utcnow()
        call.duration_seconds = duration
        db.commit()
        db.refresh(call)
    return call

def log_transcript(db, call_id: int, speaker: str, text: str):
    transcript = CallTranscript(call_id=call_id, speaker=speaker, text=text)
    db.add(transcript)
    db.commit()
    return transcript

def save_client_reply(db, call_id: int, phone: str, raw_text: str, summary: str = "", interest_level: str = "unknown"):
    reply = CallReply(
        call_id=call_id,
        phone=phone,
        raw_text=raw_text,
        summary=summary,
        interest_level=interest_level
    )
    db.add(reply)
    db.commit()
    db.refresh(reply)

    # Also save to plain-text log and JSON file for direct user inspection
    try:
        from config import DATA_DIR
        txt_file = DATA_DIR / "quick_replies.txt"
        json_file = DATA_DIR / "captured_replies.json"
        
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        # Append to human-readable quick summary file
        with open(txt_file, "a", encoding="utf-8") as f:
            f.write(f"\n{'='*65}\n")
            f.write(f"⏰ TIME: {timestamp} | 📞 PHONE: {phone}\n")
            f.write(f"🎯 INTEREST: {interest_level.upper()}\n")
            f.write(f"💡 MAIN POINT / SUMMARY: {summary}\n")
            f.write(f"🗣️ EXACT WORD-TO-WORD REPLY: \"{raw_text}\"\n")
            f.write(f"{'='*65}\n")

        # Update JSON list
        import json
        records = []
        if json_file.exists():
            try:
                with open(json_file, "r", encoding="utf-8") as jf:
                    records = json.load(jf)
            except Exception:
                records = []
        
        records.append({
            "timestamp": timestamp,
            "call_id": call_id,
            "phone": phone,
            "interest_level": interest_level,
            "summary": summary,
            "raw_text": raw_text
        })
        with open(json_file, "w", encoding="utf-8") as jf:
            json.dump(records, jf, indent=2, ensure_ascii=False)
            
        print(f"[Database] Quick reply saved to {txt_file} and {json_file} successfully!")
    except Exception as e:
        print(f"[Database] Error writing to text/json reply files: {e}")

    return reply

def save_full_conversation_log(call_id: int, phone: str, history: list):
    """
    Saves the complete word-by-word dialogue of the call in a separate conversation file.
    """
    try:
        from config import DATA_DIR
        conv_dir = DATA_DIR / "conversations"
        conv_dir.mkdir(parents=True, exist_ok=True)
        
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        clean_phone = phone.replace("+", "").strip()
        filename = conv_dir / f"call_{call_id}_{clean_phone}_{timestamp}.txt"
        
        with open(filename, "w", encoding="utf-8") as f:
            f.write(f"============================================================\n")
            f.write(f"FULL CALL CONVERSATION LOG\n")
            f.write(f"Call ID: {call_id} | Phone: {phone} | Date: {datetime.datetime.now()}\n")
            f.write(f"============================================================\n\n")
            for item in history:
                speaker = "AI (Zenstro)" if item.get("speaker") in ("ai", "assistant") else "USER (Client)"
                text = item.get("text", "")
                f.write(f"[{speaker}]:\n\"{text}\"\n\n")
            f.write(f"============================================================\n")
            f.write(f"END OF CALL\n")
            
        print(f"[Database] Full conversation log saved to {filename}")
        return str(filename)
    except Exception as e:
        print(f"[Database] Error writing full conversation log: {e}")
        return None

def get_failed_attempts(db, phone: str) -> int:
    return db.query(CallRecord).filter(
        CallRecord.phone == phone,
        CallRecord.status.in_(["no_answer", "busy", "failed"])
    ).count()

# Initialize tables immediately
init_db()
