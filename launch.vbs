On Error Resume Next

Dim WshShell, fso, pythonw, logFile, wait, scriptDir, server
Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
server = scriptDir & "\web_interface_final.py"
logFile = scriptDir & "\launch_log.txt"

' pythonw is normally on PATH next to python.exe
pythonw = "pythonw"

' Kill old server via WMI
Dim strComputer, objWMIService, colProcesses, objProcess, strQuery
strComputer = "."
Set objWMIService = GetObject("winmgmts:{impersonationLevel=impersonate}!\\" & strComputer & "\root\cimv2")
strQuery = "SELECT * FROM Win32_Process WHERE Name='python.exe' OR Name='pythonw.exe'"
Set colProcesses = objWMIService.ExecQuery(strQuery)
For Each objProcess in colProcesses
    If InStr(objProcess.CommandLine, "web_interface_final.py") > 0 Then
        objProcess.Terminate()
    End If
Next

WScript.Sleep 2000

' Start server (hidden window, 0 = hide)
WshShell.Run """" & pythonw & """ """ & server & """", 0, False
If Err.Number <> 0 Then
    Err.Clear
    WshShell.Run """python"" """ & server & """", 0, False
End If

' Log the launch
Dim log
Set log = fso.CreateTextFile(logFile, True)
log.WriteLine Now & " - Launch OK: " & pythonw
log.Close

' Wait for server to start
WScript.Sleep 4000

' Open browser
On Error Resume Next
WshShell.Run "http://localhost:17999/"

' Log success
Set log = fso.CreateTextFile(logFile, True)
log.WriteLine Now & " - Browser opened"
log.Close
