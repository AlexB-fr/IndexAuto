On Error Resume Next
Dim strComputer, objWMIService, colProcesses, objProcess, strQuery, port
port = "17999"
strComputer = "."
Set objWMIService = GetObject("winmgmts:" & "{impersonationLevel=impersonate}!\\" & strComputer & "\root\cimv2")
strQuery = "SELECT * FROM Win32_Process WHERE Name = 'python.exe' OR Name = 'pythonw.exe'"
Set colProcesses = objWMIService.ExecQuery(strQuery)
For Each objProcess in colProcesses
    Dim strCmdLine
    strCmdLine = objProcess.CommandLine
    If InStr(strCmdLine, "web_interface_final.py") > 0 Or InStr(strCmdLine, ":" & port) > 0 Then
        objProcess.Terminate()
    End If
Next
