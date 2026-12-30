Set WshShell = CreateObject("WScript.Shell")
Set FSO = CreateObject("Scripting.FileSystemObject")
arzenDir = FSO.GetParentFolderName(WScript.ScriptFullName)
WshShell.CurrentDirectory = arzenDir

Function IsArzenUp()
    IsArzenUp = False
    On Error Resume Next
    Dim req, status, body
    Set req = CreateObject("WinHttp.WinHttpRequest.5.1")
    req.SetTimeouts 300, 300, 300, 500
    req.Open "GET", "http://127.0.0.1:4200/api/health", False
    req.Send
    If Err.Number = 0 Then
        status = req.Status
        body = req.ResponseText
        If Err.Number = 0 Then
            If status = 200 And InStr(body, "Arzen by ZENSTRO") > 0 Then IsArzenUp = True
        End If
    End If
    Err.Clear
End Function

If Not IsArzenUp() Then
    nodeExe = "C:\Program Files\nodejs\node.exe"
    If Not FSO.FileExists(nodeExe) Then
        WScript.Echo "Node.js not found at " & nodeExe
        WScript.Quit 1
    End If
    logPath = arzenDir & "\data\arzen-boot.log"
    WshShell.Run "cmd.exe /c """"" & nodeExe & """ """ & arzenDir & "\server\index.mjs"" > """ & logPath & """ 2>&1""", 0, False
    For i = 1 To 25
        WScript.Sleep 200
        If IsArzenUp() Then Exit For
    Next
End If

If IsArzenUp() Then
    WshShell.Run "http://127.0.0.1:4200", 1, False
Else
    MsgBox "Arzen failed to start on port 4200. Check " & arzenDir & "\data\arzen-boot.log", 16, "Arzen by ZENSTRO"
End If
