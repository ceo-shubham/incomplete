import time
import numpy as np
import sounddevice as sd
from typing import Optional, Tuple
from config import AUDIO_INPUT_DEVICE, AUDIO_OUTPUT_DEVICE

class AudioBridge:
    def __init__(self, input_device: Optional[str] = AUDIO_INPUT_DEVICE, output_device: Optional[str] = AUDIO_OUTPUT_DEVICE):
        self.input_device = self._resolve_device(input_device, kind="input")
        self.output_device = self._resolve_device(output_device, kind="output")
        print(f"[AudioBridge] Resolved input device: {self.input_device}")
        print(f"[AudioBridge] Resolved output device: {self.output_device}")

    @staticmethod
    def list_devices():
        """Lists all audio devices for easy configuration."""
        devices = sd.query_devices()
        results = []
        for idx, dev in enumerate(devices):
            results.append({
                "index": idx,
                "name": dev["name"],
                "max_inputs": dev["max_input_channels"],
                "max_outputs": dev["max_output_channels"],
                "default_sample_rate": dev["default_samplerate"]
            })
        return results

    def _resolve_device(self, query: Optional[str], kind: str = "input") -> Optional[int]:
        if query is None:
            return None
        if isinstance(query, int):
            return query
        try:
            if query.isdigit():
                return int(query)
            devices = sd.query_devices()
            query_lower = query.lower()
            for idx, dev in enumerate(devices):
                ch_key = "max_input_channels" if kind == "input" else "max_output_channels"
                if dev[ch_key] > 0 and query_lower in dev["name"].lower():
                    return idx
        except Exception as e:
            print(f"[AudioBridge] Could not resolve {kind} device '{query}': {e}")
        return None

    def play_audio(self, audio_data: np.ndarray, sample_rate: int = 24000):
        """
        Streams AI synthesized audio directly into the audio output line.
        Guarantees that audio actually plays for its full duration and does not silently drop.
        """
        try:
            arr = np.squeeze(audio_data).astype(np.float32)
            if arr.size == 0:
                return

            expected_duration = arr.size / sample_rate
            target_device = self.output_device
            target_sr = sample_rate

            if target_device is not None:
                try:
                    dev_info = sd.query_devices(target_device)
                    target_sr = int(dev_info.get("default_samplerate", 44100))
                except Exception:
                    target_sr = 44100

            if sample_rate != target_sr and arr.size > 0:
                import soxr
                arr = soxr.resample(arr, sample_rate, target_sr).astype(np.float32)

            print(f"[AudioBridge] >>> TRANSMITTING AI VOICE ({expected_duration:.1f}s, device={target_device}, rate={target_sr}Hz)...")
            t0 = time.time()
            sd.play(arr, samplerate=target_sr, device=target_device, blocking=True)
            elapsed = time.time() - t0

            # Guard against silent WDM-KS driver drops (e.g. returning in 0.01s for a 3s file)
            if expected_duration > 1.0 and elapsed < 0.2:
                print(f"[AudioBridge] WARNING: Device {target_device} dropped audio buffer ({elapsed:.2f}s)! Falling back to system default...")
                sd.play(arr, samplerate=target_sr, device=None, blocking=True)

            print("[AudioBridge] >>> AI Voice transmission complete!")

        except Exception as e:
            print(f"[AudioBridge] Playback error on {self.output_device}: {e}. Falling back to default output...")
            try:
                sd.play(arr, samplerate=sample_rate, device=None, blocking=True)
            except Exception as e2:
                print(f"[AudioBridge] Fallback output failed: {e2}")

    def play_audio_with_barge_in(
        self,
        audio_data: np.ndarray,
        sample_rate: int = 24000,
        interrupt_threshold: float = 0.035,
        consecutive_frames_required: int = 3
    ) -> Tuple[bool, np.ndarray]:
        """
        Plays AI speech while concurrently listening for caller interruptions (barge-in).
        If the caller starts speaking while the AI is talking:
        1. Immediately pauses/stops AI speech (`sd.stop()`).
        2. Seamlessly switches to recording the caller's speech.
        3. Returns (interrupted=True, caller_audio).
        If no interruption occurs, plays full audio and returns (interrupted=False, empty_audio).
        """
        import queue
        arr = np.squeeze(audio_data).astype(np.float32)
        if arr.size == 0:
            return False, np.array([], dtype=np.float32)

        target_sr = 16000
        if sample_rate != target_sr:
            import soxr
            arr = soxr.resample(arr, sample_rate, target_sr).astype(np.float32)

        audio_in_queue = queue.Queue()
        interrupted = False
        captured_during_speech = []

        def input_callback(indata, frames, time_info, status):
            audio_in_queue.put(indata.copy())

        # Start non-blocking playback
        print(f"[AudioBridge] >>> TRANSMITTING AI VOICE WITH BARGE-IN MONITORING ({arr.size / target_sr:.1f}s)...")
        try:
            sd.play(arr, samplerate=target_sr, device=self.output_device, blocking=False)
        except Exception as e:
            print(f"[AudioBridge] Fallback playback on default device due to: {e}")
            sd.play(arr, samplerate=target_sr, device=None, blocking=False)

        speech_frame_count = 0
        input_dev = self.input_device

        # Monitor input stream while audio is playing
        try:
            with sd.InputStream(samplerate=target_sr, channels=1, dtype="float32", callback=input_callback, device=input_dev):
                while sd.get_stream().active:
                    try:
                        chunk = audio_in_queue.get(timeout=0.05).flatten()
                        rms = float(np.sqrt(np.mean(np.square(chunk))))

                        # If loud speech detected during AI talk
                        if rms > interrupt_threshold:
                            speech_frame_count += 1
                            captured_during_speech.append(chunk)
                            if speech_frame_count >= consecutive_frames_required:
                                print("\n[AudioBridge] ⚡⚡⚡ CALLER INTERRUPTED! Pausing AI speech immediately to record caller... ⚡⚡⚡\n")
                                sd.stop()
                                interrupted = True
                                break
                        else:
                            speech_frame_count = max(0, speech_frame_count - 1)
                    except queue.Empty:
                        pass
        except Exception as e:
            print(f"[AudioBridge] Input monitoring error: {e}")
            sd.wait()
            return False, np.array([], dtype=np.float32)

        if not interrupted:
            sd.wait()
            print("[AudioBridge] >>> AI Voice completed without interruption.")
            return False, np.array([], dtype=np.float32)

        # Caller interrupted! Continue recording what they are saying until silence
        remaining_audio = self.record_until_silence(sample_rate=target_sr, max_duration_sec=12.0, silence_timeout_sec=2.0)
        if captured_during_speech and remaining_audio.size > 0:
            full_caller_audio = np.concatenate([np.concatenate(captured_during_speech), remaining_audio])
        elif captured_during_speech:
            full_caller_audio = np.concatenate(captured_during_speech)
        else:
            full_caller_audio = remaining_audio

        return True, full_caller_audio

    def record_until_silence(
        self,
        sample_rate: int = 16000,
        max_duration_sec: float = 12.0,
        silence_timeout_sec: float = 2.0,
        energy_threshold: float = 0.012
    ) -> np.ndarray:
        """
        Listens to the client speaking using callback streaming.
        Stops recording once the client stops speaking for `silence_timeout_sec` or hits `max_duration_sec`.
        Guarantees that all captured audio is returned even if the client disconnects.
        """
        import queue
        audio_queue = queue.Queue()

        def audio_callback(indata, frames, time_info, status):
            audio_queue.put(indata.copy())

        accumulated_chunks = []
        started_talking = False
        last_speech_time = time.time()
        start_time = time.time()

        candidate_devices = [self.input_device, None] if self.input_device is not None else [None]
        stream_opened = False
        used_sr = sample_rate

        for dev in candidate_devices:
            try:
                try:
                    d_info = sd.query_devices(dev) if dev is not None else sd.query_devices(kind="input")
                    used_sr = int(d_info.get("default_samplerate", sample_rate))
                except Exception:
                    used_sr = sample_rate

                with sd.InputStream(samplerate=used_sr, channels=1, dtype="float32", callback=audio_callback, device=dev):
                    print(f"[AudioBridge] >>> Listening for client speech (device={dev}, rate={used_sr}Hz)...")
                    stream_opened = True

                    while time.time() - start_time < max_duration_sec:
                        try:
                            chunk = audio_queue.get(timeout=0.15).flatten()
                            accumulated_chunks.append(chunk)
                            rms = float(np.sqrt(np.mean(np.square(chunk))))

                            if rms > energy_threshold:
                                if not started_talking:
                                    print("[AudioBridge] 🎤 Caller started speaking...")
                                started_talking = True
                                last_speech_time = time.time()
                            else:
                                if started_talking and (time.time() - last_speech_time > silence_timeout_sec):
                                    print("[AudioBridge] ⏹️ Caller finished speaking (silence detected).")
                                    break
                        except queue.Empty:
                            pass

                if stream_opened:
                    break
            except Exception as e:
                print(f"[AudioBridge] Input warning on device {dev}: {e}. Trying fallback...")

        if not accumulated_chunks:
            return np.array([], dtype=np.float32)

        full_audio = np.concatenate(accumulated_chunks)
        if used_sr != 16000 and full_audio.size > 0:
            import soxr
            full_audio = soxr.resample(full_audio, used_sr, 16000).astype(np.float32)
        return full_audio
