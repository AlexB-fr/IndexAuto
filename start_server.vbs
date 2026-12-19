On Error Resume Next
Dim WshShell, fso, logFile, pythonw, scriptDir, server
Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
server = scriptDir & "\web_interface_final.py"
logFile = scriptDir & "\startup_log.txt"
pythonw = "pythonw"
WshShell.Run """" & pythonw & """ """ & server & """", 0, False
If Err.Number <> 0 Then
  Err.Clear
  WshShell.Run """python"" """ & server & """", 0, False
End If
If Err.Number <> 0 Then
  Dim log
  Set log = fso.CreateTextFile(logFile, True)
  log.WriteLine Now & " - Error " & Err.Number & ": " & Err.Description
  log.WriteLine Now & " - Tried: " & pythonw
  log.Close
End If
