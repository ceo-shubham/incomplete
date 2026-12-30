import sys
import argparse
import json
from phone_controller import PhoneController
from audio_bridge import AudioBridge
from calling_service import execute_call_campaign, execute_phone_link_call
from database import SessionLocal, CallRecord, CallReply, Client

def cmd_check():
    print("=" * 60)
    print("🔍 ZENSTRO LOCAL VOICE ENGINE — HARDWARE & AI STATUS")
    print("=" * 60)
    
    # Check Phone
    pc = PhoneController()
    info = pc.get_device_info()
    if info["connected"]:
        print(f"📱 Android Phone: CONNECTED (Model: {info['model']}, Serial: {info['serial']})")
    else:
        print("📱 Android Phone: DISCONNECTED (Connect USB cable & enable USB Debugging)")

    # Check Ollama
    import httpx
    from config import OLLAMA_URL, OLLAMA_MODEL
    try:
        r = httpx.get(f"{OLLAMA_URL}/api/tags", timeout=2.0)
        if r.status_code == 200:
            models = [m["name"] for m in r.json().get("models", [])]
            print(f"🧠 Local Ollama: ONLINE (Active Model: {OLLAMA_MODEL}, Available: {models})")
        else:
            print("🧠 Local Ollama: UNREACHABLE")
    except Exception:
        print("🧠 Local Ollama: NOT RUNNING (run 'ollama serve')")

    # Check Audio
    devices = AudioBridge.list_devices()
    print(f"🔊 Audio Devices Detected: {len(devices)}")
    bt_devices = [d for d in devices if any(k in d["name"].lower() for k in ["bluetooth", "hands-free", "cable"])]
    if bt_devices:
        print("🎧 Candidate Voice Bridge Devices (Bluetooth / VB-Cable):")
        for d in bt_devices:
            print(f"   [{d['index']}] {d['name']} (In: {d['max_inputs']}, Out: {d['max_outputs']})")
    else:
        print("ℹ️ Tip: Pair phone over Bluetooth or install VB-Cable to route phone call audio.")
    print("=" * 60)

def cmd_devices():
    devices = AudioBridge.list_devices()
    print("INDEX | IN | OUT | DEVICE NAME")
    print("-" * 50)
    for d in devices:
        print(f"{d['index']:5} | {d['max_inputs']:2} | {d['max_outputs']:3} | {d['name']}")

def cmd_call(number: str, name: str = "Prospect", client_type: str = "new"):
    print(f"\n[CLI] Initiating call to {number} ({name}, type={client_type})...\n")
    res = execute_call_campaign(phone=number, client_name=name, client_type=client_type)
    print("\n[RESULT]:")
    print(json.dumps(res, indent=2))

def cmd_laptop_call(number: str, name: str = "Prospect", client_type: str = "new"):
    print(f"\n[CLI] Initiating LAPTOP PHONE LINK call to {number} ({name}, type={client_type})...\n")
    res = execute_phone_link_call(phone=number, client_name=name, client_type=client_type)
    print("\n[RESULT]:")
    print(json.dumps(res, indent=2))

def cmd_calls():
    db = SessionLocal()
    calls = db.query(CallRecord).order_by(CallRecord.started_at.desc()).limit(20).all()
    print("\n--- RECENT CALL LOGS ---")
    if not calls:
        print("No calls made yet.")
    for c in calls:
        print(f"ID #{c.id} | Phone: {c.phone} | Attempt: {c.attempt_number} | Status: {c.status.upper()} | Duration: {c.duration_seconds}s | Time: {c.started_at}")
    db.close()

def cmd_replies():
    db = SessionLocal()
    replies = db.query(CallReply).order_by(CallReply.created_at.desc()).limit(20).all()
    print("\n--- CAPTURED CLIENT REPLIES ---")
    if not replies:
        print("No client replies captured yet.")
    for r in replies:
        print("=" * 60)
        print(f"📞 Phone: {r.phone} | Interest: {r.interest_level.upper()} | Time: {r.created_at}")
        print(f"📝 Summary: {r.summary}")
        print(f"💬 Full Reply: \"{r.raw_text}\"")
    print("=" * 60)
    db.close()

def main():
    parser = argparse.ArgumentParser(description="Zenstro Local SIM Voice Engine CLI")
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("check", help="Check phone ADB, Ollama, and audio bridge status")
    subparsers.add_parser("devices", help="List all host audio input/output devices")
    subparsers.add_parser("calls", help="List recent call logs and attempts")
    subparsers.add_parser("replies", help="List all client replies and interest levels")

    call_p = subparsers.add_parser("call", help="Dispatch a call via ADB")
    call_p.add_argument("number", help="Phone number with country code, e.g. +918395897002")
    call_p.add_argument("--name", default="Prospect", help="Client name")
    call_p.add_argument("--type", default="new", choices=["new", "existing"], help="Client type ('new' vs 'existing')")

    lcall_p = subparsers.add_parser("laptop-call", help="Dispatch a call directly via Phone Link on Laptop (No ADB required)")
    lcall_p.add_argument("number", help="Phone number with country code, e.g. +918395897002")
    lcall_p.add_argument("--name", default="Prospect", help="Client name")
    lcall_p.add_argument("--type", default="new", choices=["new", "existing"], help="Client type ('new' vs 'existing')")

    args = parser.parse_args()
    if args.command == "check":
        cmd_check()
    elif args.command == "devices":
        cmd_devices()
    elif args.command == "call":
        cmd_call(args.number, name=args.name, client_type=args.type)
    elif args.command == "laptop-call":
        cmd_laptop_call(args.number, name=args.name, client_type=args.type)
    elif args.command == "calls":
        cmd_calls()
    elif args.command == "replies":
        cmd_replies()
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
