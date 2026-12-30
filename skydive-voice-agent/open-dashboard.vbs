Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "C:\Users\VICTUS\.gemini\antigravity\scratch\skydive-voice-agent"
WshShell.Run """C:\Users\VICTUS\.gemini\antigravity\scratch\freefall\.venv\Scripts\pythonw.exe"" ""C:\Users\VICTUS\.gemini\antigravity\scratch\skydive-voice-agent\skydive_companion.py"" --open-dashboard", 0, False
