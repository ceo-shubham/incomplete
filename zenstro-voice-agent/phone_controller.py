import re
import time
import subprocess
from typing import Optional
from adbutils import adb, AdbDevice
from config import ADB_WIRELESS_HOST

class PhoneController:
    def __init__(self, serial: Optional[str] = None):
        self.serial = serial
        self._device: Optional[AdbDevice] = None

    def get_device(self) -> Optional[AdbDevice]:
        try:
            devices = adb.device_list()
            if not devices and ADB_WIRELESS_HOST:
                try:
                    adb.connect(ADB_WIRELESS_HOST)
                    devices = adb.device_list()
                except Exception as ce:
                    print(f"[PhoneController] Wireless connect attempt error: {ce}")
            if not devices:
                return None
            if self.serial:
                for d in devices:
                    if d.serial == self.serial:
                        self._device = d
                        return d
            self._device = devices[0]
            return self._device
        except Exception as e:
            print(f"[PhoneController] Error getting ADB device: {e}")
            return None

    def is_connected(self) -> bool:
        return self.get_device() is not None

    def get_device_info(self) -> dict:
        dev = self.get_device()
        if not dev:
            return {"connected": False, "serial": None, "model": None}
        try:
            model = dev.prop.get("ro.product.model", "Android Device")
            android_ver = dev.prop.get("ro.build.version.release", "Unknown")
            return {
                "connected": True,
                "serial": dev.serial,
                "model": model,
                "android_version": android_ver
            }
        except Exception:
            return {"connected": True, "serial": dev.serial, "model": "Connected"}

    def dial(self, phone_number: str, sim_slot: int = 0) -> bool:
        """
        Dials a phone number.
        sim_slot: 0 for SIM 1 (Tray 1: +918395897002), 1 for SIM 2 (Tray 2: +919193076066)
        """
        dev = self.get_device()
        if not dev:
            raise RuntimeError("No Android phone detected over ADB. Please connect USB and enable USB Debugging.")
        
        # Clean phone number (keep + and digits)
        cleaned_number = re.sub(r"[^\d+]", "", phone_number)
        print(f"[PhoneController] Dialing {cleaned_number} from SIM {sim_slot + 1} (slot {sim_slot}) on device {dev.serial}...")
        
        # Wake up screen if asleep
        dev.shell("input keyevent KEYCODE_WAKEUP")
        time.sleep(0.5)
        
        # Trigger system direct call intent with SIM slot extras (supports Samsung, Qualcomm, MediaTek)
        cmd = (
            f"am start -a android.intent.action.CALL -d tel:{cleaned_number} "
            f"--ei simSlot {sim_slot} "
            f"--ei com.android.phone.extra.slot {sim_slot} "
            f"--ei subscription {sim_slot}"
        )
        output = dev.shell(cmd)
        print(f"[PhoneController] Dial command output: {output.strip()}")
        return True

    def enable_speakerphone(self) -> bool:
        """Toggles speakerphone on device to ensure loud, clear acoustic coupling."""
        dev = self.get_device()
        if not dev:
            return False
        try:
            print("[PhoneController] Toggling speakerphone...")
            dev.shell("input keyevent 226")
            return True
        except Exception as e:
            print(f"[PhoneController] Could not toggle speakerphone: {e}")
            return False

    def end_call(self) -> bool:
        dev = self.get_device()
        if not dev:
            return False
        print("[PhoneController] Ending call...")
        dev.shell("input keyevent KEYCODE_ENDCALL")
        return True

    def get_call_state(self) -> str:
        """
        Returns one of:
        - "ACTIVE": remote party picked up, call audio connected
        - "DIALING": outgoing call is dialing or ringing
        - "RINGING": incoming call ringing
        - "IDLE": no call in progress
        """
        dev = self.get_device()
        if not dev:
            return "NO_DEVICE"
        
        try:
            telecom_out = dev.shell("dumpsys telecom")
            if "STATE_ACTIVE" in telecom_out:
                return "ACTIVE"
            if "STATE_DIALING" in telecom_out or "STATE_CONNECTING" in telecom_out:
                return "DIALING"
            if "STATE_RINGING" in telecom_out:
                return "RINGING"
            if "STATE_DISCONNECTED" in telecom_out:
                return "IDLE"
        except Exception:
            pass

        try:
            registry_out = dev.shell("dumpsys telephony.registry")
            # mCallState=0 (IDLE), 1 (RINGING), 2 (OFFHOOK)
            match = re.search(r"mCallState=(\d)", registry_out)
            if match:
                state_code = match.group(1)
                if state_code == "2":
                    return "DIALING"  # In standard telephony registry, offhook = dialing/ringing
                elif state_code == "1":
                    return "RINGING"
                elif state_code == "0":
                    return "IDLE"
        except Exception:
            pass

        return "IDLE"

    def wait_until_answered(self, timeout_seconds: int = 40) -> str:
        """
        Monitors call until remote party ACTUALLY answers (STATE_ACTIVE).
        If remote party declines, busy, or no answer, returns without starting pitch.
        """
        print(f"[PhoneController] Waiting for remote party to answer (timeout={timeout_seconds}s)...")
        start = time.time()
        saw_dialing = False
        
        while time.time() - start < timeout_seconds:
            state = self.get_call_state()
            if state == "ACTIVE":
                print("[PhoneController] 📞 Remote party ANSWERED! Call is now ACTIVE.")
                time.sleep(1.5)  # Brief pause for human to say "Hello"
                return "ACTIVE"
            elif state == "DIALING":
                saw_dialing = True
            elif state == "IDLE":
                if saw_dialing:
                    print("[PhoneController] ❌ Remote party declined the call or hung up during ring.")
                    return "BUSY"  # Declined or disconnected before answer
            time.sleep(0.8)
            
        print("[PhoneController] ⏱️ Call timed out without answer.")
        return "NO_ANSWER"
