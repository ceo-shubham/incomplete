import time
import datetime
from phone_controller import PhoneController
from audio_bridge import AudioBridge
from ai_engine import AIEngine
from database import (
    SessionLocal,
    get_or_create_client,
    create_call_record,
    update_call_status,
    log_transcript,
    save_client_reply,
    save_full_conversation_log,
    get_failed_attempts
)
from notifications import alert_high_interest_reply
import scheduler

phone_ctl = PhoneController()
audio_bridge = AudioBridge()
ai_engine = AIEngine()

def execute_call_campaign(phone: str, client_name: str = "Prospect", client_type: str = "new") -> dict:
    """
    Executes the full automated phone call cycle with real-time barge-in support:
    ADB Dial -> Audio Routing -> Whisper STT -> Ollama Brain -> Kokoro TTS -> SQLite DB -> Retry Scheduler.
    """
    db = SessionLocal()
    start_time = time.time()
    
    try:
        # 1. Verify ADB Phone Connection
        if not phone_ctl.is_connected():
            return {
                "status": "error",
                "message": "Android phone not detected over ADB. Please connect USB cable and enable USB Debugging."
            }

        client = get_or_create_client(db, phone=phone, name=client_name, client_type=client_type)
        attempts = get_failed_attempts(db, phone) + 1
        call_record = create_call_record(db, phone=phone, client_id=client.id, attempt_number=attempts)

        print(f"\n=======================================================")
        print(f"🚀 INITIATING CALL #{attempts} to {client_name} ({phone})")
        print(f"=======================================================")

        # 2. Dial Phone Number via ADB targeting SIM 1
        phone_ctl.dial(phone, sim_slot=0)
        
        # 3. Wait for Pick up / Answer
        call_outcome = phone_ctl.wait_until_answered(timeout_seconds=35)
        print(f"[CallingService] Call outcome: {call_outcome}")

        if call_outcome in ("NO_ANSWER", "BUSY", "TIMEOUT"):
            phone_ctl.end_call()
            duration = int(time.time() - start_time)
            status_val = "no_answer" if call_outcome == "NO_ANSWER" else "busy"
            update_call_status(db, call_record.id, status=status_val, duration=duration)
            
            # Queue 1-hour retry or 3-attempt alert
            scheduler.handle_call_failure(phone, client_name, execute_call_campaign)
            return {
                "status": status_val,
                "attempt": attempts,
                "message": f"Client did not answer or was busy. Outcome: {call_outcome}. Retry logic triggered."
            }

        # 4. Connected / Active Call!
        print("[CallingService] Call connected! Starting AI voice pitch...")
        update_call_status(db, call_record.id, status="in_call")
        time.sleep(0.5)
        phone_ctl.enable_speakerphone()

        # 5. Play Dynamic Intro Pitch with Barge-in Interruption Detection
        intro_text = ai_engine.get_intro_pitch(client_name=client_name, client_type=client_type)
        log_transcript(db, call_record.id, speaker="ai", text=intro_text)
        print(f"\n[AI Speaking]: \"{intro_text}\"\n")
        
        intro_audio = ai_engine.synthesize(intro_text)
        
        # Stream intro with real-time barge-in monitoring
        interrupted, caller_audio = audio_bridge.play_audio_with_barge_in(
            intro_audio,
            sample_rate=24000,
            interrupt_threshold=0.035,
            consecutive_frames_required=3
        )

        if interrupted and caller_audio.size > 0:
            print("[CallingService] Caller interrupted during pitch! Processing what caller said...")
            client_audio = caller_audio
        else:
            # Caller let AI finish pitch; now listen for reply
            print("[CallingService] Pitch finished. Listening for caller response...")
            client_audio = audio_bridge.record_until_silence(sample_rate=16000, max_duration_sec=15.0, silence_timeout_sec=2.2)

        # 6. Transcribe with Whisper
        client_text = ai_engine.transcribe(client_audio, sample_rate=16000)

        history = [{"speaker": "assistant", "text": intro_text}]
        reply_summary = ""
        interest_level = "unknown"

        # Check call state to see if client hung up while speaking
        current_state = phone_ctl.get_call_state()
        call_still_active = (current_state in ("ACTIVE", "OFFHOOK"))

        if client_text:
            print(f"\n=======================================================")
            print(f"🎯 CLIENT REPLIED: \"{client_text}\"")
            print(f"   (Call still connected: {call_still_active})")
            print(f"=======================================================\n")
            
            log_transcript(db, call_record.id, speaker="client", text=client_text)
            history.append({"speaker": "user", "text": client_text})

            # Analyze & Save Structured Reply IMMEDIATELY (guaranteed persistence even if disconnected)
            analysis = ai_engine.analyze_reply(client_text)
            reply_summary = analysis.get("summary", client_text[:100])
            interest_level = analysis.get("interest_level", "medium")

            save_client_reply(
                db,
                call_id=call_record.id,
                phone=phone,
                raw_text=client_text,
                summary=reply_summary,
                interest_level=interest_level
            )

            # 7. Local LLM (Ollama) Generates Natural Wrap-up ONLY if call is still active
            if call_still_active:
                ai_wrapup = ai_engine.generate_response(client_text=client_text, history=history, client_type=client_type)
                log_transcript(db, call_record.id, speaker="ai", text=ai_wrapup)
                print(f"[AI Wrapup]: \"{ai_wrapup}\"")

                wrapup_audio = ai_engine.synthesize(ai_wrapup)
                audio_bridge.play_audio_with_barge_in(wrapup_audio, sample_rate=24000)
            else:
                print("[CallingService] Client disconnected after speaking. Reply safely logged!")

            # 8. Trigger Instant Alert if High/Medium Interest
            if interest_level in ("high", "medium"):
                alert_high_interest_reply(phone, client_name, client_text, reply_summary)
        else:
            print("[CallingService] Caller stayed silent or hung up without speaking.")

        # Save complete word-to-word dialogue in separate conversation file
        conv_file = save_full_conversation_log(call_record.id, phone, history)

        # 9. End Call via ADB
        time.sleep(1)
        phone_ctl.end_call()
        
        total_duration = int(time.time() - start_time)
        update_call_status(db, call_record.id, status="completed", duration=total_duration)

        return {
            "status": "completed",
            "phone": phone,
            "duration_seconds": total_duration,
            "exact_reply": client_text if client_text else "(No speech detected)",
            "main_point": reply_summary,
            "interest_level": interest_level,
            "full_conversation_file": conv_file
        }

    except Exception as e:
        print(f"[CallingService] Unexpected error: {e}")
        phone_ctl.end_call()
        return {"status": "failed", "error": str(e)}
    finally:
        db.close()

def execute_phone_link_call(phone: str, client_name: str = "Client", client_type: str = "new") -> dict:
    """
    Executes an AI call directly through Windows Phone Link without requiring ADB or touching the mobile.
    """
    import os
    db = SessionLocal()
    start_time = time.time()
    try:
        client = get_or_create_client(db, phone=phone, name=client_name, client_type=client_type)
        attempts = get_failed_attempts(db, phone) + 1
        call_record = create_call_record(db, phone=phone, client_id=client.id, attempt_number=attempts)

        print(f"\n=======================================================")
        print(f"🚀 INITIATING LAPTOP PHONE LINK CALL to {client_name} ({phone})")
        print(f"=======================================================")

        # Trigger dial in Windows Phone Link
        os.system(f"start ms-phone:call?number={phone}")
        print("[PhoneLink] Call triggered in Phone Link. Waiting 4 seconds for call pick-up...")
        time.sleep(4)

        # 1. Play Dynamic Intro Pitch with Barge-in
        intro_text = ai_engine.get_intro_pitch(client_name=client_name, client_type=client_type)
        log_transcript(db, call_record.id, speaker="ai", text=intro_text)
        print(f"\n[AI Speaking]: \"{intro_text}\"\n")

        intro_audio = ai_engine.synthesize(intro_text)
        interrupted, caller_audio = audio_bridge.play_audio_with_barge_in(intro_audio, sample_rate=24000)

        if interrupted and caller_audio.size > 0:
            client_audio = caller_audio
        else:
            client_audio = audio_bridge.record_until_silence(sample_rate=16000, max_duration_sec=15.0, silence_timeout_sec=2.2)

        client_text = ai_engine.transcribe(client_audio, sample_rate=16000)
        history = [{"speaker": "assistant", "text": intro_text}]
        reply_summary = ""
        interest_level = "unknown"

        if client_text:
            print(f"\n🎯 CLIENT REPLIED: \"{client_text}\"\n")
            log_transcript(db, call_record.id, speaker="client", text=client_text)
            history.append({"speaker": "user", "text": client_text})

            analysis = ai_engine.analyze_reply(client_text)
            reply_summary = analysis.get("summary", client_text[:100])
            interest_level = analysis.get("interest_level", "medium")

            save_client_reply(db, call_record.id, phone, client_text, reply_summary, interest_level)

            ai_wrapup = ai_engine.generate_response(client_text, history, client_type)
            log_transcript(db, call_record.id, speaker="ai", text=ai_wrapup)
            print(f"[AI Wrapup]: \"{ai_wrapup}\"")

            wrapup_audio = ai_engine.synthesize(ai_wrapup)
            audio_bridge.play_audio_with_barge_in(wrapup_audio, sample_rate=24000)

        conv_file = save_full_conversation_log(call_record.id, phone, history)
        total_duration = int(time.time() - start_time)
        update_call_status(db, call_record.id, status="completed", duration=total_duration)

        return {
            "status": "completed",
            "phone": phone,
            "duration_seconds": total_duration,
            "exact_reply": client_text if client_text else "(No speech detected)",
            "main_point": reply_summary,
            "interest_level": interest_level,
            "full_conversation_file": conv_file
        }
    except Exception as e:
        print(f"[PhoneLink] Error: {e}")
        return {"status": "failed", "error": str(e)}
    finally:
        db.close()
